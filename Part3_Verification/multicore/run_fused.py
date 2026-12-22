#!/usr/bin/env python3
"""Measure the fused per-core schedule on the archived benchmark's exact fixtures.

One harness, tb/fused_perf_tb.v, drives either per-core sequencer through the
unchanged autonomous_multicore wrapper and the unchanged arithmetic core:

  fused   Part2_RTL/designs/multicore/fused/rtl/tile_sequencer.v
  staged  Part2_RTL/designs/multicore/autonomous/rtl/tile_sequencer.v

A staged wave-barrier run must reproduce every archived autonomous counter and
readback byte, which ties this harness to the previous measurement before any
new number is trusted. Cycle-level RTL simulation only: no frequency, power or
board claim.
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
TOP = "fused_perf_tb"
TB = HERE / "tb/fused_perf_tb.v"
DESIGNS = ROOT / "Part2_RTL/designs/multicore"
WRAPPER = DESIGNS / "autonomous/rtl/autonomous_multicore.v"
DEFAULT_LEGACY = HERE / "results/benchmark-20261205/summary.json"
DEFAULT_STAGED = HERE / "results/autonomous-20261205/summary.json"
PES_PER_CORE = 64
HOST_POLICIES = {"barrier": 0, "stream": 1}
OP_COUNTS = {"alloc_commands": 1, "write_commands": 108, "start_commands": 1,
             "read_commands": 16, "release_commands": 1}
PHASES = ("phase_other", "phase_weight", "phase_activation", "phase_execute",
          "phase_store", "phase_sfu")
# Per-tile facts of each controller. They are data independent, so a run whose
# per-core counters differ means the RTL schedule changed and must be re-pinned
# deliberately. The fused controller reports its whole overlapped operand stream
# as phase_execute and the few writeback-only clocks after it as phase_store.
SEQUENCERS = {
    "fused": {"path": DESIGNS / "fused/rtl/tile_sequencer.v", "positions_per_tap": 16,
              "busy_cycles_per_tile": 428, "issue_cycles_per_tile": 428,
              "phase_cycles_per_tile": dict(zip(PHASES, (0, 0, 0, 218, 16, 194)))},
    "staged": {"path": DESIGNS / "autonomous/rtl/tile_sequencer.v", "positions_per_tap": 36,
               "busy_cycles_per_tile": 2150, "issue_cycles_per_tile": 1880,
               "phase_cycles_per_tile": dict(zip(PHASES, (0, 351, 648, 459, 324, 368)))},
}
SCHEDULES = {
    "barrier": "load/start cores in order, overlap autonomous execution with loading other cores, "
               "collect outputs and release after all cores in a wave complete",
    "stream": "load the next tile whenever a core is unowned, otherwise read and release the oldest "
              "tile as soon as its own core is done; same transactions, no wave barrier",
}
TOTAL_FIELDS = frozenset("""cores tiles waves cycles host_transactions alloc_commands write_commands
    input_writes weight_writes start_commands read_commands release_commands idle_cycles
    host_backpressure_cycles host_gap_cycles wait_done_cycles responses raw_lanes relu_lanes
    local_commands execute_commands busy_core_cycles array_busy_core_cycles allocated_core_cycles
    any_local_issue_cycles multi_local_issue_cycles all_local_issue_cycles peak_local_issue host_gap
    protocol_checks overlapping_host_read_with_local_pmem_reads early_read_commands host_policy
    positions_per_tap issue_cycles_per_tile xmem_reads l0_pushes weight_loads ofifo_pops pmem_writes
    pmem_reads sfu_adds sfu_clears sfu_relus""".split())
CORE_FIELDS = frozenset(["core", "busy_cycles", "array_busy_cycles", "allocated_cycles",
                         "local_commands", "execute_commands", *PHASES])


def workload_per_tile(positions: int) -> dict:
    """Micro-operations one tile needs; fixed by the arithmetic, not by the schedule."""
    return {"execute_commands": 9 * positions, "ofifo_pops": 9 * positions,
            "xmem_reads": 9 * (8 + positions), "l0_pushes": 9 * (8 + positions),
            "weight_loads": 72, "pmem_writes": 9 * positions + 32, "pmem_reads": 160,
            "sfu_adds": 144, "sfu_clears": 16, "sfu_relus": 16}


def stage_sources(work: Path, sequencer: str) -> tuple[list[Path], dict]:
    spec = importlib.util.spec_from_file_location("fused_board_helpers", base.BOARD_HELPER)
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
    rtl = [SEQUENCERS[sequencer]["path"], WRAPPER]
    originals = {}
    for path in [*rtl, TB]:
        target = personal / path.name
        target.write_bytes(path.read_bytes())
        originals[base.relative(path)] = base.sha256(path)
        if path in rtl:
            compiled.append(target)
    return compiled, {"imported_design": provenance, "sram_port_fixes": fixes,
                      "original_wrapper_used": False,
                      "personal_source_sha256": originals,
                      "compile_order": [base.relative(p) for p in compiled],
                      "compiled_rtl_sha256": {base.relative(p): base.sha256(p) for p in compiled},
                      "staged_testbench": base.relative(personal / TB.name),
                      "runner_sha256": base.sha256(Path(__file__)),
                      "fixture_and_checker_sha256": base.sha256(Path(base.__file__)),
                      "helper_sha256": {base.relative(p): base.sha256(p) for p in
                          [base.BOARD_HELPER, base.BOARD_HELPER.parents[2] / "baseline/scripts/common.py",
                           ROOT / "Part4_FPGA/team/integration_sources.py"]}}


def check_unchanged_sources(source: dict, sequencer: str, legacy: dict, staged: dict) -> dict:
    """The comparison is only fair if everything except the sequencer is the same RTL."""
    for name, value in source["imported_design"]["sha256"].items():
        if legacy["source"]["imported_design"]["sha256"].get(name) != value:
            raise ValueError(f"Arithmetic core changed relative to the legacy baseline: {name}")
        if staged["source"]["imported_design"]["sha256"].get(name) != value:
            raise ValueError(f"Arithmetic core changed relative to the staged reference: {name}")
    for name, record in source["sram_port_fixes"].items():
        if staged["source"]["sram_port_fixes"].get(name, {}).get("patched_sha256") != record["patched_sha256"]:
            raise ValueError(f"Patched SRAM differs from the staged reference: {name}")
    same = [WRAPPER] + ([SEQUENCERS["staged"]["path"]] if sequencer == "staged" else [])
    for path in same:
        name = base.relative(path)
        if staged["source"]["personal_source_sha256"].get(name) != source["personal_source_sha256"][name]:
            raise ValueError(f"{name} differs from the staged reference measurement")
    return {"arithmetic_core_files": len(source["imported_design"]["sha256"]),
            "patched_srams": len(source["sram_port_fixes"]),
            "identical_to_staged_reference": [base.relative(p) for p in same]}


def parse_metrics(text: str, cores: int, tiles: int, sequencer: str, policy: str = "barrier",
                  host_gap: int = 0, protocol_check: bool = False) -> dict:
    spec = SEQUENCERS[sequencer]
    lines = text.splitlines()
    totals, rows = None, {}
    for line in lines:
        if not line.startswith(("FUSED_PERF_RESULT ", "FUSED_PERF_CORE ")):
            continue
        kind, *tokens = line.split()
        pairs = [token.split("=", 1) for token in tokens]
        if any(len(pair) != 2 for pair in pairs) or len({p[0] for p in pairs}) != len(pairs):
            raise ValueError(f"Malformed counter row: {line}")
        data = {key: int(value) for key, value in pairs}
        if any(value < 0 for value in data.values()):
            raise ValueError("Negative counter")
        if kind == "FUSED_PERF_RESULT":
            if totals is not None:
                raise ValueError("Duplicate result record")
            if set(data) != TOTAL_FIELDS:
                raise ValueError("Unexpected or missing total counters")
            totals = data
        else:
            if set(data) != CORE_FIELDS:
                raise ValueError("Unexpected or missing per-core counters")
            if data["core"] in rows:
                raise ValueError("Duplicate core record")
            rows[data["core"]] = data
    if lines.count(f"PASS {TOP}") != 1 or totals is None:
        raise ValueError("Missing unique testbench PASS/result")
    if any(line.startswith(f"FAIL {TOP}") for line in lines):
        raise ValueError("Testbench reported failure")
    share, waves = tiles // cores, tiles // cores
    expected = {"cores": cores, "tiles": tiles, "waves": waves,
                "host_transactions": tiles * 127, "responses": tiles * 16,
                "input_writes": tiles * 36, "weight_writes": tiles * 72,
                "raw_lanes": tiles * 128, "relu_lanes": tiles * 128,
                "host_policy": HOST_POLICIES[policy], "host_gap": host_gap,
                "host_gap_cycles": tiles * 127 * host_gap,
                "positions_per_tap": spec["positions_per_tap"],
                "issue_cycles_per_tile": spec["issue_cycles_per_tile"],
                "local_commands": tiles * spec["issue_cycles_per_tile"],
                "busy_core_cycles": tiles * spec["busy_cycles_per_tile"],
                **{key: tiles * value for key, value in OP_COUNTS.items()},
                **{key: tiles * value for key, value in workload_per_tile(spec["positions_per_tap"]).items()}}
    for key, value in expected.items():
        if totals[key] != value:
            raise ValueError(f"{key}: {totals[key]} != {value}")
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
        if (row["local_commands"] != share * spec["issue_cycles_per_tile"] or
                row["execute_commands"] != share * 9 * spec["positions_per_tap"]):
            raise ValueError("Unequal full-tile work per core")
        if row["busy_cycles"] != share * spec["busy_cycles_per_tile"]:
            raise ValueError("Controller busy clocks differ from the pinned schedule")
        if any(row[phase] != share * clocks for phase, clocks in spec["phase_cycles_per_tile"].items()):
            raise ValueError("Controller phase clocks differ from the pinned schedule")
        if sum(row[phase] for phase in PHASES) != row["busy_cycles"]:
            raise ValueError("Controller phase clocks do not sum to busy clocks")
        if not 0 <= row["array_busy_cycles"] <= row["busy_cycles"] <= row["allocated_cycles"] <= totals["cycles"]:
            raise ValueError("Invalid per-core activity bounds")
        if not row["execute_commands"] <= row["local_commands"] <= row["busy_cycles"]:
            raise ValueError("Local issue clocks exceed autonomous controller busy clocks")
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
    # A slowed host can legitimately finish one short tile before it has loaded
    # the next, so concurrency is demanded of performance runs only.
    if cores > 1 and not host_gap and not protocol_check and not totals["multi_local_issue_cycles"]:
        raise ValueError("No independently concurrent core instructions observed")
    for name in ("host_backpressure_cycles", "host_gap_cycles", "wait_done_cycles"):
        if totals[name] > totals["idle_cycles"]:
            raise ValueError(f"{name} exceeds idle cycles")
    early, overlap = totals["early_read_commands"], totals["overlapping_host_read_with_local_pmem_reads"]
    if early > totals["read_commands"] or overlap > totals["read_commands"]:
        raise ValueError("Early/overlapping reads exceed all host reads")
    if protocol_check:
        if policy != "barrier" or not totals["protocol_checks"]:
            raise ValueError("Requested protocol rejection tests did not execute")
        if cores > 1 and (early != waves * 16 or overlap < waves):
            raise ValueError("Concurrent host/internal PMEM read validation did not execute")
        if cores == 1 and (early or overlap):
            raise ValueError("A single core cannot read ahead of itself")
    else:
        if totals["protocol_checks"]:
            raise ValueError("Protocol probes ran in a run that did not request them")
        if (policy == "barrier" or cores == 1) and (early or overlap):
            raise ValueError("Host reads preceded a barrier that must hold them")
    return {"totals": totals, "per_core": [rows[i] for i in range(cores)]}


def harness_equivalence(metrics: dict, correctness: dict, archived: dict) -> dict:
    """Every counter and readback byte of the archived harness must be reproduced."""
    compared, different = 0, []
    pairs = [("totals", metrics["totals"], archived["metrics"]["totals"])]
    pairs += [(f"core{index}", new, old) for index, (new, old) in
              enumerate(zip(metrics["per_core"], archived["metrics"]["per_core"]))]
    if len(metrics["per_core"]) != len(archived["metrics"]["per_core"]):
        different.append("per-core record count")
    for scope, new, old in pairs:
        for key, value in old.items():
            compared += 1
            if new.get(key) != value:
                different.append(f"{scope}.{key}: {new.get(key)} != {value}")
    for stage in ("raw", "relu"):
        for key in ("readback_sha256", "expected_sha256", "reordered_sha256"):
            compared += 1
            if correctness[stage][key] != archived["correctness"][stage][key]:
                different.append(f"{stage}.{key}")
    if different:
        raise ValueError("Harness does not reproduce the archived staged measurement: " + "; ".join(different[:6]))
    return {"archived_run": archived["directory"], "items_compared": compared, "identical": True}


def write_csv(path: Path, runs: list[dict]) -> None:
    fields = ["output_channels", "seed", "cores", "cycles", "speedup", "parallel_efficiency",
              "vs_legacy_single_core", "vs_legacy_same_cores", "vs_staged_single_core", "vs_staged_same_cores",
              "host_transactions", "host_port_fraction", "controller_busy_fraction", "dense_mac_utilization",
              "busy_core_cycles", "local_commands", "execute_commands", "peak_local_issue",
              "multi_local_issue_cycles", "idle_cycles", "wait_done_cycles", "host_backpressure_cycles",
              "early_read_commands", "raw_mismatches", "relu_mismatches"]
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        for run in runs:
            combined = {**run["metrics"]["totals"], **run["derived"],
                        "output_channels": run["output_channels"], "seed": run["seed"],
                        "raw_mismatches": run["correctness"]["raw"]["mismatches"],
                        "relu_mismatches": run["correctness"]["relu"]["mismatches"]}
            writer.writerow({name: combined.get(name) for name in fields})


def load_reference(path: Path, performance_only: bool) -> tuple[dict, dict]:
    summary = json.loads(path.read_text(encoding="utf-8"))
    if not summary.get("ok"):
        raise ValueError(f"{path} is not a complete passing measurement")
    if performance_only and (summary.get("mode") != "performance" or summary["requested"].get("host_gap") or
                             summary["requested"].get("protocol_check")):
        raise ValueError(f"{path} is not a performance-mode measurement")
    return summary, {(r["output_channels"], r["seed"], r["metrics"]["totals"]["cores"]): r for r in summary["runs"]}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--sequencer", choices=sorted(SEQUENCERS), default="fused")
    parser.add_argument("--host-policy", choices=sorted(HOST_POLICIES), default="barrier")
    parser.add_argument("--output-channels", type=base.int_list, default=[32, 64])
    parser.add_argument("--seeds", type=base.int_list, default=[7, 23, 284])
    parser.add_argument("--cores", type=base.int_list, default=[1, 2, 4])
    parser.add_argument("--host-gap", type=int, default=0)
    parser.add_argument("--protocol-check", action="store_true")
    parser.add_argument("--legacy-baseline", type=Path, default=DEFAULT_LEGACY,
                        help="passing run_perf.py summary: the original direct-command design")
    parser.add_argument("--staged-reference", type=Path, default=DEFAULT_STAGED,
                        help="passing run_autonomous.py performance summary: the staged sequencer")
    parser.add_argument("--iverilog-bin")
    parser.add_argument("--timeout", type=int, default=180)
    parser.add_argument("--tag", default=datetime.now(timezone.utc).strftime("fused-%Y%m%dT%H%M%SZ-") + uuid.uuid4().hex[:6])
    parser.add_argument("--work-root", type=Path, default=ROOT / "Part3_Verification/work/multicore_fused")
    parser.add_argument("--evidence-root", type=Path, default=HERE / "results")
    args = parser.parse_args(argv)
    if set(args.output_channels) - {32, 64} or set(args.cores) - {1, 2, 4} or 1 not in args.cores:
        parser.error("Use Cout=32,64 and core counts from 1,2,4 including the one-core run")
    if not 0 <= args.host_gap <= 16 or args.timeout <= 0 or not re.fullmatch(r"[A-Za-z0-9_.-]+", args.tag) or args.tag in {".", ".."}:
        parser.error("Invalid gap, timeout, or tag")
    if args.protocol_check and args.host_policy != "barrier":
        parser.error("--protocol-check scenarios are defined for the wave barrier only")
    args.cores.sort()
    performance = not (args.host_gap or args.protocol_check)
    spec = SEQUENCERS[args.sequencer]
    try:
        legacy, legacy_runs = load_reference(args.legacy_baseline, False)
        staged, staged_runs = load_reference(args.staged_reference, True)
    except (OSError, ValueError, KeyError) as error:
        parser.error(f"Unusable comparison measurement: {error}")
    for channels in args.output_channels:
        for seed in args.seeds:
            for cores in args.cores:
                if (channels, seed, cores) not in legacy_runs or (channels, seed, cores) not in staged_runs:
                    parser.error("Requested case is absent from a comparison measurement")
    work, evidence = (args.work_root / args.tag).resolve(), (args.evidence_root / args.tag).resolve()
    if work.exists() or evidence.exists() or work == evidence or work.is_relative_to(evidence) or evidence.is_relative_to(work):
        parser.error("Work/evidence must be separate, new directories")
    work.mkdir(parents=True)
    evidence.mkdir(parents=True)
    summary = {"schema_version": 1, "created_utc": datetime.now(timezone.utc).isoformat(),
               "variant": f"{args.sequencer} per-core hardware sequencers; one shared host transaction port",
               "sequencer": args.sequencer, "host_policy": args.host_policy,
               "mode": "performance" if performance else "validation",
               "measurement": "RTL cycles only; frequency and physical power not measured",
               "timing_scope": "first allocation through all input/weight transfers, local execution, final ReLU reads, releases and reset drain; initial reset excluded",
               "raw_observation": "registered diagnostic event at the required local raw-read/ReLU consume edge; no host output bandwidth credit",
               "input_policy": "each tile freshly loads 36 inputs and 72 weights inside the timer; all nine taps stored in existing private XMEM",
               "schedule": SCHEDULES[args.host_policy],
               "pinned_per_tile": {"busy_cycles": spec["busy_cycles_per_tile"],
                                   "issue_cycles": spec["issue_cycles_per_tile"],
                                   "phase_cycles": spec["phase_cycles_per_tile"],
                                   "micro_operations": workload_per_tile(spec["positions_per_tap"]),
                                   "host_transactions": 127},
               "geometry": base.SHAPE,
               "testbench": {"path": base.relative(TB), "top": TOP},
               "comparison": {"legacy": {"path": base.relative(args.legacy_baseline), "sha256": base.sha256(args.legacy_baseline),
                                         "meaning": "original direct-command design; every micro-instruction through the host port"},
                              "staged": {"path": base.relative(args.staged_reference), "sha256": base.sha256(args.staged_reference),
                                         "meaning": "staged per-core sequencer, wave barrier, as archived"},
                              "reported": performance},
               "requested": {"sequencer": args.sequencer, "host_policy": args.host_policy,
                              "output_channels": args.output_channels, "seeds": args.seeds, "cores": args.cores,
                              "host_gap": args.host_gap, "protocol_check": args.protocol_check},
               "work": base.relative(work), "evidence": base.relative(evidence),
               "fixtures": [], "runs": [], "cycles": {}, "errors": [], "ok": False}
    try:
        iverilog, vvp = base.find_tool("iverilog", args.iverilog_bin), base.find_tool("vvp", args.iverilog_bin)
        version = base.run_command([iverilog, "-V"], evidence / "logs/iverilog_version.log", cwd=ROOT, timeout=args.timeout)
        summary["simulator"] = {"iverilog": str(iverilog), "vvp": str(vvp), "version": version.splitlines()[0]}
        compiled, summary["source"] = stage_sources(work, args.sequencer)
        summary["source"]["unchanged"] = check_unchanged_sources(summary["source"], args.sequencer, legacy, staged)
        reproduce = performance and args.sequencer == "staged" and args.host_policy == "barrier"
        for channels in args.output_channels:
            tiles = channels // 8
            executables = {}
            for cores in args.cores:
                executable = work / f"cout{channels}_c{cores}.vvp"
                messages = base.run_command(
                    [iverilog, "-g2012", "-Wall", "-s", TOP, f"-P{TOP}.NUM_CORES={cores}", f"-P{TOP}.TILES={tiles}",
                     f"-P{TOP}.POSITIONS_PER_TAP={spec['positions_per_tap']}",
                     f"-P{TOP}.ISSUE_CYCLES_PER_TILE={spec['issue_cycles_per_tile']}",
                     "-o", executable, *compiled, work / "personal" / TB.name],
                    evidence / f"logs/compile_cout{channels}_c{cores}.log", cwd=ROOT, timeout=args.timeout)
                if messages.strip():
                    raise ValueError(f"Compilation is not warning-free for cout{channels}_c{cores}")
                executables[cores] = executable
            for seed in args.seeds:
                fixture_dir = evidence / "fixtures" / f"cout{channels}_seed{seed}"
                fixture = base.generate_fixture(fixture_dir, channels, seed)
                summary["fixtures"].append({"directory": base.relative(fixture_dir), **fixture})
                one_core_cycles = None
                for cores in args.cores:
                    old, reference = legacy_runs[channels, seed, cores], staged_runs[channels, seed, cores]
                    if fixture["fixture_sha256"] != old["fixture_sha256"] or fixture["fixture_sha256"] != reference["fixture_sha256"]:
                        raise ValueError("New fixture differs from a comparison measurement")
                    base.verify_fixture(fixture_dir, fixture)
                    output = evidence / "runs" / f"cout{channels}_seed{seed}_c{cores}"
                    output.mkdir(parents=True)
                    text = base.run_command([vvp, "-N", executables[cores], f"+VECTOR_DIR={fixture_dir.as_posix()}",
                                             f"+OUTPUT_DIR={output.as_posix()}", f"+HOST_GAP={args.host_gap}",
                                             f"+PROTOCOL_CHECK={int(args.protocol_check)}",
                                             f"+HOST_POLICY={HOST_POLICIES[args.host_policy]}"],
                                            output / "simulation.log", cwd=ROOT, timeout=args.timeout)
                    metrics = parse_metrics(text, cores, tiles, args.sequencer, args.host_policy,
                                            args.host_gap, args.protocol_check)
                    base.verify_fixture(fixture_dir, fixture)
                    correctness = {stage: base.check_readback(output / f"{stage}_readback.txt", fixture_dir / f"{stage}.hex", tiles)
                                   for stage in ("raw", "relu")}
                    totals, cycles = metrics["totals"], metrics["totals"]["cycles"]
                    if cores == 1:
                        one_core_cycles = cycles
                    derived = {"speedup": one_core_cycles / cycles, "parallel_efficiency": one_core_cycles / cycles / cores,
                               "host_port_fraction": totals["host_transactions"] / cycles,
                               "controller_busy_fraction": totals["busy_core_cycles"] / (cores * cycles),
                               "local_issue_clocks_per_cycle": totals["local_commands"] / cycles,
                               "dense_conv_macs_per_cycle": fixture["dense_convolution_macs"] / cycles,
                               "dense_mac_utilization": fixture["dense_convolution_macs"] / (cores * PES_PER_CORE * cycles),
                               "issued_array_macs": totals["execute_commands"] * PES_PER_CORE}
                    if performance:
                        # Validation runs count deliberate gaps and probe edges,
                        # so they are never compared with performance archives.
                        derived.update({
                            "vs_legacy_single_core": legacy_runs[channels, seed, 1]["metrics"]["totals"]["cycles"] / cycles,
                            "vs_legacy_same_cores": old["metrics"]["totals"]["cycles"] / cycles,
                            "vs_staged_single_core": staged_runs[channels, seed, 1]["metrics"]["totals"]["cycles"] / cycles,
                            "vs_staged_same_cores": reference["metrics"]["totals"]["cycles"] / cycles})
                    result = {"output_channels": channels, "seed": seed, "fixture_sha256": fixture["fixture_sha256"],
                              "directory": base.relative(output), "metrics": metrics, "derived": derived,
                              "correctness": correctness, "ok": True}
                    if reproduce:
                        result["harness_equivalence"] = harness_equivalence(metrics, correctness, reference)
                    # The schedule is data independent: a seed may not change it.
                    previous = summary["cycles"].setdefault(f"cout{channels}", {}).setdefault(f"c{cores}", cycles)
                    if previous != cycles:
                        raise ValueError(f"Cycle count depends on the data: {previous} != {cycles}")
                    summary["runs"].append(result)
                    base.write_json(output / "metrics.json", result)
                    print(f"FUSED_OK sequencer={args.sequencer} policy={args.host_policy} cout={channels} seed={seed} "
                          f"cores={cores} cycles={cycles} scaling={derived['speedup']:.4f} mismatches=0", flush=True)
                    base.write_json(evidence / "summary.json", summary)
        summary["ok"] = len(summary["runs"]) == len(args.output_channels) * len(args.seeds) * len(args.cores)
    except (Exception, SystemExit) as error:
        summary["errors"].append(f"{type(error).__name__}: {error}")
        print(f"FUSED_ERROR {summary['errors'][-1]}", file=sys.stderr, flush=True)
    finally:
        base.write_json(evidence / "summary.json", summary)
        write_csv(evidence / "summary.csv", summary["runs"])
    print(f"FUSED_{'PASS' if summary['ok'] else 'FAIL'} runs={len(summary['runs'])} evidence={base.relative(evidence)}", flush=True)
    return 0 if summary["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
