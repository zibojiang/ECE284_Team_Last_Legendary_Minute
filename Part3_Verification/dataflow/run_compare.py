#!/usr/bin/env python3
"""Measure matched single-array WS, OS in-place, and OS tap-wise RTL cycles."""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
from datetime import datetime, timezone
import importlib.util
import json
from pathlib import Path
import sys
import uuid

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
from Part3_Verification.dataflow import vectors
from Part3_Verification.multicore import run_perf as base
from Part4_FPGA.team import integration_sources as integration

TB = HERE / "tb/dataflow_perf_tb.v"
VARIANTS = ("ws", "os_inplace", "os_tapwise")
PHASES = ("input_load", "weight_load", "weight_prepare", "activation_prepare",
          "execute", "drain", "partial_writeback", "sfu", "relu", "output_readback", "lifecycle")
COMMON_RTL = ["pe/mac.v", "buffers/fifo_sync.v", "buffers/l0.v", "buffers/ofifo.v", "sfu/sfu.v",
              "memory/sram_32b_w2048.v", "memory/sram_128b_w2048.v"]
HELPER = ROOT / "Part4_FPGA/team/alpha/ax7020/baseline/scripts/common.py"


def expected_counts(variant: str, tiles: int) -> dict:
    if variant not in VARIANTS or tiles < 1:
        raise ValueError("Unknown dataflow variant or invalid tile count")
    os = variant != "ws"
    spill = variant != "os_inplace"
    counts = {"tiles": tiles, "input_writes": (144 if os else 36), "weight_writes": 72,
              "xmem_writes": (216 if os else 108), "xmem_reads": (288 if os else 216),
              "l0_pushes": (144 if os else 216), "ififo_pushes": (144 if os else 0),
              "weight_loads": (0 if os else 72), "executes": 144,
              "shifts": ((144 if spill else 16) if os else 0),
              "ofifo_pops": (144 if spill else 16), "pmem_reads": (176 if spill else 32),
              "pmem_writes": (176 if spill else 32), "acc_commands": (144 if spill else 0),
              "relu_commands": 16, "raw_lanes": 128, "relu_lanes": 128}
    return {k: v if k == "tiles" else v * tiles for k, v in counts.items()}


def parse_metrics(text: str, variant: str, tiles: int) -> dict:
    expected = expected_counts(variant, tiles)
    totals, phases = None, {}
    lines = text.splitlines()
    if lines.count("PASS dataflow_perf_tb") != 1 or any(line.startswith("FAIL") for line in lines):
        raise ValueError("Missing unique PASS or testbench failure")
    for line in lines:
        if not line.startswith(("DATAFLOW_RESULT ", "DATAFLOW_PHASE ")):
            continue
        kind, *tokens = line.split()
        pairs = [t.split("=", 1) for t in tokens]
        if any(len(p) != 2 for p in pairs) or len({p[0] for p in pairs}) != len(pairs):
            raise ValueError("Malformed/duplicate counter fields")
        row = {k: v if k in {"variant", "name"} else int(v) for k, v in pairs}
        if any(v < 0 for v in row.values() if isinstance(v, int)):
            raise ValueError("Negative counter")
        if kind == "DATAFLOW_RESULT":
            if totals is not None:
                raise ValueError("Duplicate total row")
            totals = row
        else:
            if set(row) != {"name", "cycles"}:
                raise ValueError("Malformed phase fields")
            if row.get("name") in phases:
                raise ValueError("Duplicate phase")
            phases[row["name"]] = row
    if totals is None or totals.get("variant") != variant or set(phases) != set(PHASES):
        raise ValueError("Missing/mismatched variant, totals or phases")
    if not set(expected).union({"variant", "cycles", "array_busy_cycles", "idle_cycles"}).issubset(totals):
        raise ValueError("Missing total counter field")
    for k, v in expected.items():
        if totals.get(k) != v:
            raise ValueError(f"{variant} {k}: {totals.get(k)} != {v}")
    cycles = totals["cycles"]
    if cycles <= 0 or sum(p["cycles"] for p in phases.values()) != cycles:
        raise ValueError("Phase/total cycle conservation failed")
    for k in ("array_busy_cycles", "idle_cycles"):
        if not 0 <= totals[k] <= cycles:
            raise ValueError(f"Invalid activity count: {k}")
    if cycles < max(totals["xmem_reads"] + totals["xmem_writes"],
                    totals["pmem_reads"] + totals["pmem_writes"]):
        raise ValueError("Memory accesses exceed single-port capacity")
    if totals["xmem_writes"] != totals["input_writes"] + totals["weight_writes"]:
        raise ValueError("Input/weight transfer count mismatch")
    return {"totals": totals, "phases": [phases[name] for name in PHASES]}


def stage_sources(work: Path) -> tuple[dict, dict]:
    spec = importlib.util.spec_from_file_location("dataflow_sram_helpers", HELPER)
    helper = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helper)
    sources, records = {}, {}
    for key, design, extra in (
            ("ws", "team_baseline", ["pe/mac_tile.v", "array/mac_array.v"]),
            ("os", "output_stationary", ["pe/os_mac_tile.v", "array/os_mac_array.v", "buffers/ififo.v"])):
        paths = ["hardware/rtl/" + p for p in COMMON_RTL + extra + ["corelet.v", "core.v"]]
        tree = work / key / "source"
        tree.mkdir(parents=True)
        imported = integration.copy_design_sources(design, paths, tree)
        patched, patches = helper.patch_srams(work / key / "rtl_fix", root=tree)
        compiled = [patched.get(p, tree / p) for p in paths]
        sources[key] = compiled
        records[key] = {"imported": imported, "sram_port_fixes": patches,
                        "compiled_sha256": {base.relative(p): base.sha256(p) for p in compiled}}
    shared = {}
    for name in COMMON_RTL:
        name = "hardware/rtl/" + name
        a = records["ws"]["imported"]["sha256"][name]
        b = records["os"]["imported"]["sha256"][name]
        if a != b:
            raise ValueError(f"Shared arithmetic/memory/buffer source differs: {name}")
        shared[name] = a
    frozen = work / "dataflow_perf_tb.v"
    frozen.write_bytes(TB.read_bytes())
    records.update({"common_module_sha256": shared, "testbench_sha256": base.sha256(frozen),
                    "staged_testbench": base.relative(frozen),
                    "helper_sha256": {base.relative(p): base.sha256(p) for p in
                        (Path(__file__), Path(vectors.__file__), Path(base.__file__), HELPER,
                         ROOT / "Part4_FPGA/team/integration_sources.py")}})
    return sources, records


def write_csv(path: Path, runs: list) -> None:
    fields = ["output_channels", "seed", "variant", "cycles", "speedup_vs_ws", "cycle_reduction_vs_ws",
              "executes", "xmem_reads", "xmem_writes", "pmem_reads", "pmem_writes",
              "array_busy_cycles", "raw_mismatches", "relu_mismatches"] + [p + "_cycles" for p in PHASES]
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        for run in runs:
            row = {**run["metrics"]["totals"], **run["derived"], "output_channels": run["output_channels"],
                   "seed": run["seed"], **{p["name"] + "_cycles": p["cycles"] for p in run["metrics"]["phases"]},
                   **{k + "_mismatches": v["mismatches"] for k, v in run["correctness"].items()}}
            writer.writerow({k: row[k] for k in fields})


def simulate(variant, channels, seed, fixture_dir, fixture, executable, vvp, evidence, timeout):
    base.verify_fixture(fixture_dir, fixture)
    output = evidence / "runs" / f"cout{channels}_seed{seed}_{variant}"
    output.mkdir(parents=True)
    text = base.run_command([vvp, "-N", executable, f"+VECTOR_DIR={fixture_dir.as_posix()}",
                             f"+OUTPUT_DIR={output.as_posix()}", f"+TAPWISE={int(variant == 'os_tapwise')}"],
                            output / "simulation.log", cwd=ROOT, timeout=timeout)
    metrics = parse_metrics(text, variant, channels // 8)
    base.verify_fixture(fixture_dir, fixture)
    correctness = {k: base.check_readback(output / f"{k}_readback.txt", fixture_dir / f"{k}.hex", channels // 8)
                   for k in ("raw", "relu")}
    return {"variant": variant, "output_channels": channels, "seed": seed,
            "fixture_sha256": fixture["fixture_sha256"],
            "canonical_fixture_sha256": fixture["canonical_fixture_sha256"],
            "directory": base.relative(output), "metrics": metrics, "correctness": correctness, "ok": True}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-channels", type=base.int_list, default=[32, 64])
    parser.add_argument("--seeds", type=base.int_list, default=[7, 23, 284])
    parser.add_argument("--tag", default="dataflow-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ-") + uuid.uuid4().hex[:6])
    parser.add_argument("--iverilog-bin")
    parser.add_argument("--timeout", type=int, default=600)
    parser.add_argument("--jobs", type=int, choices=(1, 2, 3), default=3,
                        help="Independent simulator processes; does not change measured RTL clocks")
    parser.add_argument("--work-root", type=Path, default=ROOT / "Part3_Verification/work/dataflow")
    parser.add_argument("--evidence-root", type=Path, default=HERE / "results")
    args = parser.parse_args(argv)
    if args.timeout <= 0:
        parser.error("--timeout must be positive")
    if any(c not in {8, 32, 64} for c in args.output_channels):
        parser.error("Supported Cout values: 8 (smoke), 32, 64")
    if Path(args.tag).name != args.tag or args.tag in {"", ".", ".."}:
        parser.error("--tag must be a simple directory name")
    work, evidence = (args.work_root / args.tag).resolve(), (args.evidence_root / args.tag).resolve()
    if work.exists() or evidence.exists() or work.is_relative_to(evidence) or evidence.is_relative_to(work):
        parser.error("Use separate new work/evidence directories; do not overwrite measurements")
    work.mkdir(parents=True)
    evidence.mkdir(parents=True)
    summary = {"schema_version": 1, "created_utc": datetime.now(timezone.utc).isoformat(),
               "measurement": "Single 8x8 array core-interface RTL cycles; no physical frequency or power measurement",
               "requested": {"output_channels": args.output_channels, "seeds": args.seeds, "variants": list(VARIANTS)},
               "geometry": {**base.SHAPE, "arrays": 1, "rows": 8, "columns": 8, "fifo_depth": 16,
                            "activation_bits": 4, "weight_bits": 4, "psum_bits": 32},
               "timing_scope": "first XMEM input write through final PMEM ReLU readback and trailing drain; initial reset excluded",
               "mapping": "WS gathers 16 valid output pixels per tap; OS uses two eight-pixel tiles; all variants issue 144 dense MAC vectors per output-channel tile",
               "packing_scope": "Layouts are prepared before simulation; all layout-expanded XMEM writes are counted; CPU packing and PS/DDR/DMA time excluded",
               "input_policy": "Every eight-output-channel tile reloads all inputs and weights; no inter-tile residency advantage",
               "scheduling": "Common streaming read/push fills, separate execute phases; OS in-place retains psums across taps; WS/OS tap-wise use SFU reduction",
               "area_scope": "Same 64 PEs and FIFO depth, not equal total buffer area; OS includes an additional IFIFO",
               "work": base.relative(work), "evidence": base.relative(evidence),
               "fixtures": [], "runs": [], "errors": [], "ok": False}
    try:
        iverilog, vvp = base.find_tool("iverilog", args.iverilog_bin), base.find_tool("vvp", args.iverilog_bin)
        version = base.run_command([iverilog, "-V"], evidence / "logs/iverilog_version.log", cwd=ROOT, timeout=args.timeout)
        summary["simulator"] = {"iverilog": str(iverilog), "vvp": str(vvp), "version": version.splitlines()[0]}
        sources, summary["source"] = stage_sources(work)
        for channels in args.output_channels:
            tiles = channels // 8
            executables = {}
            for mode in ("ws", "os"):
                executable = work / f"{mode}_cout{channels}.vvp"
                command = [iverilog, "-g2012", "-Wall", "-s", "dataflow_perf_tb",
                           f"-Pdataflow_perf_tb.TILES={tiles}", "-Pdataflow_perf_tb.FIFO_DEPTH=16"]
                if mode == "os":
                    command.append("-DDATAFLOW_OS")
                command += ["-o", executable, *sources[mode], work / TB.name]
                base.run_command(command, evidence / f"logs/compile_{mode}_cout{channels}.log", cwd=ROOT, timeout=args.timeout)
                executables[mode] = executable
            for seed in args.seeds:
                fixture_dir = evidence / "fixtures" / f"cout{channels}_seed{seed}"
                fixture = vectors.generate(fixture_dir, channels, seed)
                summary["fixtures"].append({"directory": base.relative(fixture_dir), **fixture})
                with ThreadPoolExecutor(max_workers=args.jobs) as executor:
                    futures = [executor.submit(simulate, variant, channels, seed, fixture_dir, fixture,
                                               executables["ws" if variant == "ws" else "os"],
                                               vvp, evidence, args.timeout) for variant in VARIANTS]
                    ws_cycles = None
                    for future in futures:
                        result = future.result()
                        variant = result["variant"]
                        cycles = result["metrics"]["totals"]["cycles"]
                        if variant == "ws":
                            ws_cycles = cycles
                        result["derived"] = {"speedup_vs_ws": ws_cycles / cycles,
                                             "cycle_reduction_vs_ws": 1 - cycles / ws_cycles,
                                             "dense_macs_per_cycle": fixture["dense_convolution_macs"] / cycles}
                        summary["runs"].append(result)
                        base.write_json(ROOT / result["directory"] / "metrics.json", result)
                        base.write_json(evidence / "summary.json", summary)
                        print(f"DATAFLOW_OK cout={channels} seed={seed} variant={variant} cycles={cycles} speedup={ws_cycles/cycles:.4f} mismatches=0", flush=True)
        summary["ok"] = len(summary["runs"]) == len(args.output_channels) * len(args.seeds) * 3
    except (Exception, SystemExit) as error:
        summary["errors"].append(f"{type(error).__name__}: {error}")
        print("DATAFLOW_ERROR " + summary["errors"][-1], file=sys.stderr, flush=True)
    finally:
        base.write_json(evidence / "summary.json", summary)
        write_csv(evidence / "summary.csv", summary["runs"])
    print(f"DATAFLOW_{'PASS' if summary['ok'] else 'FAIL'} runs={len(summary['runs'])} evidence={base.relative(evidence)}", flush=True)
    return 0 if summary["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
