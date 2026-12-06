#!/usr/bin/env python3
"""Measure per-core RTL sequencers with the original benchmark's exact fixtures.

The host has one transaction port. Core-private controllers, not the testbench,
generate concurrent microinstructions. Scaling uses the optimized one-core run;
comparison with the archived direct-command design is reported separately.
"""

from __future__ import annotations

import argparse
import csv
from datetime import datetime, timezone
import importlib.util
import json
from pathlib import Path
import re
import sys
import uuid

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import run_perf as base

ROOT = base.ROOT
TB = HERE / "tb/autonomous_perf_tb.v"
RTL_DIR = ROOT / "Part2_RTL/designs/multicore/autonomous/rtl"
RTL = [RTL_DIR / "tile_sequencer.v", RTL_DIR / "autonomous_multicore.v"]
DEFAULT_BASELINE = HERE / "results/benchmark-20261205/summary.json"
OP_COUNTS = {"alloc_commands": 1, "write_commands": 108, "start_commands": 1,
             "read_commands": 16, "release_commands": 1}


def stage_sources(work: Path) -> tuple[list[Path], dict]:
    spec = importlib.util.spec_from_file_location("autonomous_board_helpers", base.BOARD_HELPER)
    helper = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helper)
    paths = [p for p in helper.CORE_RTL if p != helper.SCALABLE]
    source = work / "src"
    source.mkdir()
    provenance = helper.base.integration.copy_design_sources("multicore", paths, source)
    patched, fixes = helper.patch_srams(work / "rtl_fix", source)
    compiled = [patched.get(path, source / path) for path in paths]
    # Freeze personal RTL and testbench too, so a running simulation cannot
    # silently switch to an edited implementation halfway through the matrix.
    personal = work / "personal"
    personal.mkdir()
    originals = {}
    for path in [*RTL, TB]:
        target = personal / path.name
        target.write_bytes(path.read_bytes())
        originals[base.relative(path)] = base.sha256(path)
        if path in RTL:
            compiled.append(target)
    return compiled, {"imported_design": provenance, "sram_port_fixes": fixes,
                      "original_wrapper_used": False,
                      "personal_source_sha256": originals,
                      "compiled_rtl_sha256": {base.relative(p): base.sha256(p) for p in compiled},
                      "staged_testbench": base.relative(personal / TB.name),
                      "runner_sha256": base.sha256(Path(__file__)),
                      "fixture_and_checker_sha256": base.sha256(Path(base.__file__)),
                      "helper_sha256": {base.relative(p): base.sha256(p) for p in
                          [base.BOARD_HELPER, base.BOARD_HELPER.parents[2] / "baseline/scripts/common.py",
                           ROOT / "Part4_FPGA/team/integration_sources.py"]}}


def parse_metrics(text: str, cores: int, tiles: int) -> dict:
    totals, rows = None, {}
    for line in text.splitlines():
        if not line.startswith(("AUTON_PERF_RESULT ", "AUTON_PERF_CORE ")):
            continue
        kind, *tokens = line.split()
        pairs = [token.split("=", 1) for token in tokens]
        if any(len(pair) != 2 for pair in pairs) or len({p[0] for p in pairs}) != len(pairs):
            raise ValueError(f"Malformed counter row: {line}")
        data = {key: int(value) for key, value in pairs}
        if any(value < 0 for value in data.values()):
            raise ValueError("Negative counter")
        if kind == "AUTON_PERF_RESULT":
            if totals is not None:
                raise ValueError("Duplicate result record")
            totals = data
        else:
            if data["core"] in rows:
                raise ValueError("Duplicate core record")
            rows[data["core"]] = data
    if text.splitlines().count("PASS autonomous_perf_tb") != 1 or totals is None:
        raise ValueError("Missing unique testbench PASS/result")
    if any(line.startswith("FAIL autonomous_perf_tb") for line in text.splitlines()):
        raise ValueError("Testbench reported failure")
    expected = {"cores": cores, "tiles": tiles, "waves": tiles // cores,
                "host_transactions": tiles * 127, "responses": tiles * 16,
                "input_writes": tiles * 36, "weight_writes": tiles * 72,
                "raw_lanes": tiles * 128, "relu_lanes": tiles * 128,
                "local_commands": tiles * 1880, "execute_commands": tiles * 324,
                **{key: tiles * value for key, value in OP_COUNTS.items()}}
    for key, value in expected.items():
        if totals.get(key) != value:
            raise ValueError(f"{key}: {totals.get(key)} != {value}")
    if totals["cycles"] <= 0 or totals["cycles"] != totals["host_transactions"] + totals["idle_cycles"]:
        raise ValueError("Host/idle/total cycle conservation failed")
    if sum(totals[key] for key in OP_COUNTS) != totals["host_transactions"]:
        raise ValueError("Host operation counts disagree")
    if set(rows) != set(range(cores)):
        raise ValueError("Missing or extra per-core counters")
    for name, total_name in (("local_commands", "local_commands"), ("execute_commands", "execute_commands"),
                              ("busy_cycles", "busy_core_cycles"), ("array_busy_cycles", "array_busy_core_cycles"),
                              ("allocated_cycles", "allocated_core_cycles")):
        if sum(row[name] for row in rows.values()) != totals[total_name]:
            raise ValueError(f"Per-core {name} sum mismatch")
    for row in rows.values():
        if row["local_commands"] != tiles // cores * 1880 or row["execute_commands"] != tiles // cores * 324:
            raise ValueError("Unequal full-tile work per core")
        if not 0 <= row["array_busy_cycles"] <= row["busy_cycles"] <= row["allocated_cycles"] <= totals["cycles"]:
            raise ValueError("Invalid per-core activity bounds")
        if not row["execute_commands"] <= row["local_commands"] <= row["busy_cycles"]:
            raise ValueError("Local instructions exceed autonomous controller busy cycles")
    if not 0 <= totals["multi_local_issue_cycles"] <= totals["any_local_issue_cycles"] <= totals["cycles"]:
        raise ValueError("Invalid local instruction concurrency")
    if not 1 <= totals["peak_local_issue"] <= cores:
        raise ValueError("Local issue width exceeds actual core count")
    if cores == 1 and (totals["multi_local_issue_cycles"] or totals["peak_local_issue"] != 1):
        raise ValueError("A single core claims parallel issue")
    if cores == 1 and totals["all_local_issue_cycles"] != totals["any_local_issue_cycles"]:
        raise ValueError("Single-core all/any instruction counts disagree")
    if cores > 1 and totals["all_local_issue_cycles"] > totals["multi_local_issue_cycles"]:
        raise ValueError("All-core instruction cycles exceed multicore instruction cycles")
    if cores > 1 and not totals["multi_local_issue_cycles"]:
        raise ValueError("No independently concurrent core instructions observed")
    for name in ("host_backpressure_cycles", "host_gap_cycles", "wait_done_cycles"):
        if totals[name] > totals["idle_cycles"]:
            raise ValueError(f"{name} exceeds idle cycles")
    return {"totals": totals, "per_core": [rows[i] for i in range(cores)]}


def write_csv(path: Path, runs: list[dict]) -> None:
    fields = ["output_channels", "seed", "cores", "cycles", "speedup", "parallel_efficiency",
              "vs_legacy_same_cores", "vs_legacy_single_core", "host_transactions", "host_port_fraction",
              "local_commands", "execute_commands", "peak_local_issue", "multi_local_issue_cycles",
              "idle_cycles", "wait_done_cycles", "raw_mismatches", "relu_mismatches"]
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        for run in runs:
            combined = {**run["metrics"]["totals"], **run["derived"],
                        "output_channels": run["output_channels"], "seed": run["seed"],
                        "raw_mismatches": run["correctness"]["raw"]["mismatches"],
                        "relu_mismatches": run["correctness"]["relu"]["mismatches"]}
            writer.writerow({name: combined.get(name) for name in fields})


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-channels", type=base.int_list, default=[32, 64])
    parser.add_argument("--seeds", type=base.int_list, default=[7, 23, 284])
    parser.add_argument("--cores", type=base.int_list, default=[1, 2, 4])
    parser.add_argument("--host-gap", type=int, default=0)
    parser.add_argument("--protocol-check", action="store_true")
    parser.add_argument("--baseline", type=Path, default=DEFAULT_BASELINE)
    parser.add_argument("--iverilog-bin")
    parser.add_argument("--timeout", type=int, default=180)
    parser.add_argument("--tag", default=datetime.now(timezone.utc).strftime("autonomous-%Y%m%dT%H%M%SZ-") + uuid.uuid4().hex[:6])
    parser.add_argument("--work-root", type=Path, default=ROOT / "Part3_Verification/work/multicore_autonomous")
    parser.add_argument("--evidence-root", type=Path, default=HERE / "results")
    args = parser.parse_args(argv)
    if set(args.output_channels) - {32, 64} or set(args.cores) - {1, 2, 4} or 1 not in args.cores:
        parser.error("Use Cout=32,64 and core counts from 1,2,4 including the one-core baseline")
    if not 0 <= args.host_gap <= 16 or args.timeout <= 0 or not re.fullmatch(r"[A-Za-z0-9_.-]+", args.tag) or args.tag in {".", ".."}:
        parser.error("Invalid gap, timeout, or tag")
    args.cores.sort()
    legacy = json.loads(args.baseline.read_text(encoding="utf-8"))
    if not legacy.get("ok"):
        parser.error("The comparison baseline must be a complete passing measurement")
    legacy_runs = {(r["output_channels"], r["seed"], r["metrics"]["totals"]["cores"]): r for r in legacy["runs"]}
    for channels in args.output_channels:
        for seed in args.seeds:
            for cores in args.cores:
                if (channels, seed, cores) not in legacy_runs:
                    parser.error("Requested case is absent from the baseline; first measure that case with run_perf.py")
    work, evidence = (args.work_root / args.tag).resolve(), (args.evidence_root / args.tag).resolve()
    if work.exists() or evidence.exists() or work == evidence or work.is_relative_to(evidence) or evidence.is_relative_to(work):
        parser.error("Work/evidence must be separate, new directories")
    work.mkdir(parents=True)
    evidence.mkdir(parents=True)
    summary = {"schema_version": 1, "created_utc": datetime.now(timezone.utc).isoformat(),
               "variant": "per-core hardware sequencers; one shared host transaction port",
               "mode": "validation" if args.host_gap or args.protocol_check else "performance",
               "measurement": "RTL cycles only; frequency and physical power not measured",
               "timing_scope": "first allocation through all input/weight transfers, local execution, final ReLU reads, releases and reset drain; initial reset excluded",
               "raw_observation": "registered diagnostic event at the required local raw-read/ReLU consume edge; no host output bandwidth credit",
               "input_policy": "each tile freshly loads 36 inputs and 72 weights inside the timer; all nine taps stored in existing private XMEM",
               "schedule": "load/start cores in order, overlap autonomous execution with loading other cores, collect outputs and release after all cores in a wave complete",
               "geometry": base.SHAPE,
               "comparison": {"path": base.relative(args.baseline), "sha256": base.sha256(args.baseline)},
               "requested": {"output_channels": args.output_channels, "seeds": args.seeds,
                              "cores": args.cores, "host_gap": args.host_gap, "protocol_check": args.protocol_check},
               "work": base.relative(work), "evidence": base.relative(evidence),
               "fixtures": [], "runs": [], "errors": [], "ok": False}
    try:
        iverilog, vvp = base.find_tool("iverilog", args.iverilog_bin), base.find_tool("vvp", args.iverilog_bin)
        version = base.run_command([iverilog, "-V"], evidence / "logs/iverilog_version.log", cwd=ROOT, timeout=args.timeout)
        summary["simulator"] = {"iverilog": str(iverilog), "vvp": str(vvp), "version": version.splitlines()[0]}
        compiled, summary["source"] = stage_sources(work)
        for name, value in summary["source"]["imported_design"]["sha256"].items():
            if legacy["source"]["imported_design"]["sha256"].get(name) != value:
                raise ValueError(f"Arithmetic core changed relative to the comparison baseline: {name}")
        for channels in args.output_channels:
            tiles = channels // 8
            executables = {}
            for cores in args.cores:
                executable = work / f"cout{channels}_c{cores}.vvp"
                base.run_command([iverilog, "-g2012", "-Wall", "-s", "autonomous_perf_tb",
                                  f"-Pautonomous_perf_tb.NUM_CORES={cores}", f"-Pautonomous_perf_tb.TILES={tiles}",
                                  "-o", executable, *compiled, work / "personal" / TB.name],
                                 evidence / f"logs/compile_cout{channels}_c{cores}.log", cwd=ROOT, timeout=args.timeout)
                executables[cores] = executable
            for seed in args.seeds:
                fixture_dir = evidence / "fixtures" / f"cout{channels}_seed{seed}"
                fixture = base.generate_fixture(fixture_dir, channels, seed)
                summary["fixtures"].append({"directory": base.relative(fixture_dir), **fixture})
                one_core_cycles = None
                for cores in args.cores:
                    old = legacy_runs[channels, seed, cores]
                    if fixture["fixture_sha256"] != old["fixture_sha256"]:
                        raise ValueError("New fixture differs from the before-optimization measurement")
                    base.verify_fixture(fixture_dir, fixture)
                    output = evidence / "runs" / f"cout{channels}_seed{seed}_c{cores}"
                    output.mkdir(parents=True)
                    text = base.run_command([vvp, "-N", executables[cores], f"+VECTOR_DIR={fixture_dir.as_posix()}",
                                             f"+OUTPUT_DIR={output.as_posix()}", f"+HOST_GAP={args.host_gap}",
                                             f"+PROTOCOL_CHECK={int(args.protocol_check)}"],
                                            output / "simulation.log", cwd=ROOT, timeout=args.timeout)
                    metrics = parse_metrics(text, cores, tiles)
                    if args.protocol_check and metrics["totals"].get("protocol_checks", 0) == 0:
                        raise ValueError("Requested protocol rejection tests did not execute")
                    if metrics["totals"].get("host_gap") != args.host_gap or metrics["totals"].get("host_gap_cycles") != tiles * 127 * args.host_gap:
                        raise ValueError("Requested host gaps were not exercised")
                    if args.protocol_check and cores > 1 and metrics["totals"].get("overlapping_host_read_with_local_pmem_reads", 0) <= 0:
                        raise ValueError("Concurrent host/internal PMEM read validation did not execute")
                    base.verify_fixture(fixture_dir, fixture)
                    correctness = {stage: base.check_readback(output / f"{stage}_readback.txt", fixture_dir / f"{stage}.hex", tiles)
                                   for stage in ("raw", "relu")}
                    totals, cycles = metrics["totals"], metrics["totals"]["cycles"]
                    if cores == 1:
                        one_core_cycles = cycles
                    derived = {"speedup": one_core_cycles / cycles, "parallel_efficiency": one_core_cycles / cycles / cores,
                               "vs_legacy_same_cores": old["metrics"]["totals"]["cycles"] / cycles,
                               "vs_legacy_single_core": legacy_runs[channels, seed, 1]["metrics"]["totals"]["cycles"] / cycles,
                               "host_port_fraction": totals["host_transactions"] / cycles,
                               "local_commands_per_cycle": totals["local_commands"] / cycles}
                    result = {"output_channels": channels, "seed": seed, "fixture_sha256": fixture["fixture_sha256"],
                              "directory": base.relative(output), "metrics": metrics, "derived": derived,
                              "correctness": correctness, "ok": True}
                    summary["runs"].append(result)
                    base.write_json(output / "metrics.json", result)
                    print(f"AUTON_OK cout={channels} seed={seed} cores={cores} cycles={cycles} scaling={derived['speedup']:.4f} mismatches=0", flush=True)
                    base.write_json(evidence / "summary.json", summary)
        summary["ok"] = len(summary["runs"]) == len(args.output_channels) * len(args.seeds) * len(args.cores)
    except (Exception, SystemExit) as error:
        summary["errors"].append(f"{type(error).__name__}: {error}")
        print(f"AUTON_ERROR {summary['errors'][-1]}", file=sys.stderr, flush=True)
    finally:
        base.write_json(evidence / "summary.json", summary)
        write_csv(evidence / "summary.csv", summary["runs"])
    print(f"AUTON_{'PASS' if summary['ok'] else 'FAIL'} runs={len(summary['runs'])} evidence={base.relative(evidence)}", flush=True)
    return 0 if summary["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
