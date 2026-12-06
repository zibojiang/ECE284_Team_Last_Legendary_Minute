#!/usr/bin/env python3
"""Compare 1/2/4-core RTL on identical complete W4A4 convolution workloads.

The numerical oracle is scalar Python convolution; it imports no RTL model,
training code, or historical vector generator. The maintained multicore sources
are verified against their provenance manifest, then the existing board fixes
are applied to disposable copies. This is cycle-level RTL simulation, not an
FPGA measurement or a comparison against CPU/GPU inference.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import random
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
import uuid


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
TB = HERE / "tb/multicore_perf_tb.v"
BOARD_HELPER = ROOT / "Part4_FPGA/team/alpha/ax7020/multicore/scripts/mc_common.py"
SHAPE = {"input_channels": 8, "height": 4, "width": 4, "kernel": 3,
         "padding": 1, "stride": 1, "output_channels_per_tile": 8}
PHASES = ("lifecycle", "input_load", "weight_load", "weight_prepare",
          "activation_prepare", "execute", "partial_writeback", "sfu", "output_readback")
COUNTS_PER_TILE = {"commands": 2004, "responses": 176, "execute_commands": 324,
                   "l0_push_commands": 396, "weight_load_commands": 72,
                   "ofifo_pop_commands": 324, "raw_lanes": 128, "relu_lanes": 128}


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def relative(path: Path) -> str:
    return os.path.relpath(path.resolve(), ROOT).replace("\\", "/")


def write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")


def pack(values: list[int], width: int) -> int:
    mask = (1 << width) - 1
    return sum((value & mask) << (lane * width) for lane, value in enumerate(values))


def direct_convolution(activation: list, weight: list) -> list:
    """Return signed [output_channel][y][x], without using packed/gather data."""
    output = []
    for output_kernel in weight:
        plane = []
        for y in range(4):
            row = []
            for x in range(4):
                total = 0
                for channel in range(8):
                    for ky in range(3):
                        for kx in range(3):
                            iy, ix = y + ky - 1, x + kx - 1
                            if 0 <= iy < 4 and 0 <= ix < 4:
                                total += activation[channel][iy][ix] * output_kernel[channel][ky][kx]
                if not -(1 << 31) <= total < (1 << 31):
                    raise ValueError("Convolution exceeds the signed 32-bit accumulator")
                row.append(total)
            plane.append(row)
        output.append(plane)
    return output


def generate_fixture(directory: Path, output_channels: int, seed: int) -> dict:
    """Create one fixture shared by every core count; all eight lanes are active."""
    if output_channels <= 0 or output_channels % 8:
        raise ValueError("Output channels must be a positive multiple of eight")
    directory.mkdir(parents=True, exist_ok=False)
    rng = random.Random(seed)
    activation = [[[rng.randrange(16) for _ in range(4)] for _ in range(4)] for _ in range(8)]
    weight = [[[[rng.randrange(-7, 8) for _ in range(3)] for _ in range(3)]
               for _ in range(8)] for _ in range(output_channels)]
    golden = direct_convolution(activation, weight)
    padded = [[activation[c][py - 1][px - 1] if 1 <= py <= 4 and 1 <= px <= 4 else 0
               for c in range(8)] for py in range(6) for px in range(6)]
    input_words = [pack(lanes, 4) for lanes in padded]
    weight_words, raw_words, relu_words = [], [], []
    tiles = output_channels // 8
    for tile in range(tiles):
        for ky in range(3):
            for kx in range(3):
                for oc in range(tile * 8, tile * 8 + 8):
                    weight_words.append(pack([weight[oc][ic][ky][kx] for ic in range(8)], 4))
        for pixel in range(16):
            y, x = divmod(pixel, 4)
            lanes = [golden[oc][y][x] for oc in range(tile * 8, tile * 8 + 8)]
            raw_words.append(pack(lanes, 32))
            relu_words.append(pack([max(0, value) for value in lanes], 32))
    gather = [(ky * 3 + kx) * 36 + (y + ky) * 6 + x + kx
              for y in range(4) for x in range(4) for ky in range(3) for kx in range(3)]
    # Independently check that the packed fixture's address/weight convention
    # reconstructs the spatial oracle. This checks the formatter, not RTL.
    for tile in range(tiles):
        for pixel in range(16):
            gathered = [0] * 8
            for tap in range(9):
                address = gather[pixel * 9 + tap]
                lanes = padded[address % 36]
                for lane in range(8):
                    word = weight_words[(tile * 9 + tap) * 8 + lane]
                    decoded = [(word >> (ic * 4)) & 15 for ic in range(8)]
                    decoded = [value - 16 if value & 8 else value for value in decoded]
                    gathered[lane] += sum(a * w for a, w in zip(lanes, decoded))
            if pack(gathered, 32) != raw_words[tile * 16 + pixel]:
                raise ValueError("Packed input/weight/gather layout disagrees with scalar convolution")
    files = {}
    for name, words, bits in (("input.hex", input_words, 32), ("weight.hex", weight_words, 32),
                              ("acc_addr.hex", gather, 11), ("raw.hex", raw_words, 256),
                              ("relu.hex", relu_words, 256)):
        path = directory / name
        path.write_text("".join(f"{word:0{(bits + 3) // 4}x}\n" for word in words), encoding="ascii", newline="\n")
        files[name] = {"words": len(words), "width_bits": bits, "sha256": sha256(path)}
    write_json(directory / "tensors.json", {"activation_nchw_without_batch": activation,
                                            "weight_oihw": weight, "raw_chw": golden})
    files["tensors.json"] = {"sha256": sha256(directory / "tensors.json")}
    fingerprint = hashlib.sha256(json.dumps(files, sort_keys=True).encode("ascii")).hexdigest()
    metadata = {"seed": seed, "shape": {**SHAPE, "output_channels": output_channels},
                "tiles": tiles, "tag_by_tile": list(range(1, tiles + 1)),
                "fixture_sha256": fingerprint, "files": files,
                "format": "hex; lane zero is least significant; psums are signed 32-bit",
                "activation_range": [0, 15], "weight_range": [-7, 7],
                "oracle": "direct scalar integer convolution independent of the RTL schedule",
                "formatter_gather_crosscheck": True,
                "dense_convolution_macs": output_channels * 8 * 16 * 9,
                "nonpadding_convolution_macs": output_channels * 8 * 100,
                "issued_array_macs": tiles * 9 * 36 * 64}
    write_json(directory / "fixture.json", metadata)
    return metadata


def check_readback(path: Path, golden_path: Path, tiles: int) -> dict:
    """Reject missing/duplicate/unknown tags, X values and all numerical mismatches."""
    expected = [int(line, 16) for line in golden_path.read_text(encoding="ascii").splitlines()]
    if len(expected) != tiles * 16:
        raise ValueError(f"Wrong golden length in {golden_path}")
    actual = {}
    for line_number, line in enumerate(path.read_text(encoding="ascii").splitlines(), 1):
        fields = line.split()
        if len(fields) != 3 or not re.fullmatch(r"[0-9a-fA-F]{64}", fields[2]):
            raise ValueError(f"Malformed/unknown readback word at {path}:{line_number}")
        tag, pixel = int(fields[0]), int(fields[1])
        if not 1 <= tag <= tiles or not 0 <= pixel < 16 or (tag, pixel) in actual:
            raise ValueError(f"Unexpected or duplicate tag/pixel {(tag, pixel)} at {path}:{line_number}")
        actual[tag, pixel] = int(fields[2], 16)
    if len(actual) != tiles * 16:
        raise ValueError(f"Incomplete readback in {path}: {len(actual)} != {tiles * 16}")
    mismatches = 0
    maximum_error = 0
    first_mismatch = None
    ordered = []
    for tile in range(tiles):
        for pixel in range(16):
            word = actual[tile + 1, pixel]
            ordered.append(word)
            want = expected[tile * 16 + pixel]
            for lane in range(8):
                got_lane, want_lane = (word >> (lane * 32)) & 0xffffffff, (want >> (lane * 32)) & 0xffffffff
                got_lane -= (1 << 32) if got_lane & (1 << 31) else 0
                want_lane -= (1 << 32) if want_lane & (1 << 31) else 0
                if got_lane != want_lane:
                    mismatches += 1
                    maximum_error = max(maximum_error, abs(got_lane - want_lane))
                    if first_mismatch is None:
                        first_mismatch = {"tag": tile + 1, "pixel": pixel, "lane": lane,
                                          "actual": got_lane, "expected": want_lane}
    if mismatches:
        raise ValueError(f"{path}: {mismatches} incorrect lanes; first={first_mismatch}")
    canonical = "".join(f"{word:064x}\n" for word in ordered).encode("ascii")
    return {"lanes": tiles * 16 * 8, "mismatches": mismatches,
            "maximum_absolute_integer_error": maximum_error,
            "readback_sha256": sha256(path), "expected_sha256": sha256(golden_path),
            "reordered_sha256": hashlib.sha256(canonical).hexdigest(),
            "byte_identical_after_tag_reordering": canonical == golden_path.read_bytes()}


def verify_fixture(directory: Path, fixture: dict) -> None:
    for name, record in fixture["files"].items():
        if sha256(directory / name) != record["sha256"]:
            raise ValueError(f"Fixture changed after generation: {directory / name}")


def parse_metrics(text: str, cores: int, tiles: int) -> dict:
    result, core_rows, phases = None, {}, {}
    for line in text.splitlines():
        if not line.startswith(("MC_PERF_RESULT ", "MC_PERF_CORE ", "MC_PERF_PHASE ")):
            continue
        kind, *tokens = line.split()
        pairs = [token.split("=", 1) for token in tokens]
        if any(len(pair) != 2 for pair in pairs) or len({pair[0] for pair in pairs}) != len(pairs):
            raise ValueError(f"Malformed counter line: {line}")
        row = {key: value if key == "name" else int(value) for key, value in pairs}
        if kind == "MC_PERF_RESULT":
            if result is not None:
                raise ValueError("Duplicate MC_PERF_RESULT")
            result = row
        elif kind == "MC_PERF_CORE":
            index = row["core"]
            if index in core_rows:
                raise ValueError(f"Duplicate core counter {index}")
            core_rows[index] = row
        else:
            name = row["name"]
            if name in phases:
                raise ValueError(f"Duplicate phase counter {name}")
            phases[name] = row
    if result is None or text.splitlines().count("PASS multicore_perf_tb") != 1:
        raise ValueError("Missing result or unique testbench PASS marker")
    if any(line.startswith("FAIL multicore_perf_tb") for line in text.splitlines()):
        raise ValueError("Testbench reported a failure")
    if any(value < 0 for value in result.values()) or result.get("cycles", 0) <= 0:
        raise ValueError("Invalid total counter value")
    expected = {"cores": cores, "tiles": tiles, "waves": (tiles + cores - 1) // cores,
                "alloc_commands": tiles, "release_commands": tiles,
                **{key: value * tiles for key, value in COUNTS_PER_TILE.items()}}
    for key, want in expected.items():
        if result.get(key) != want:
            raise ValueError(f"Counter {key}: {result.get(key)} != expected {want}")
    if set(core_rows) != set(range(cores)) or set(phases) != set(PHASES):
        raise ValueError("Missing or unexpected per-core/phase counters")
    for row in phases.values():
        if any(value < 0 for key, value in row.items() if key != "name"):
            raise ValueError("Negative phase counter")
        if not 0 <= row["commands"] <= row["cycles"]:
            raise ValueError("Phase command count exceeds its cycle count")
        if row["array_busy_core_cycles"] > cores * row["cycles"]:
            raise ValueError("Phase busy count exceeds available core cycles")
    for key in ("cycles", "commands", "array_busy_core_cycles"):
        if sum(row[key] for row in phases.values()) != result[key]:
            raise ValueError(f"Phase {key} counters do not sum to total")
    for key, total_key in (("busy_cycles", "array_busy_core_cycles"),
                           ("allocated_cycles", "allocated_core_cycles"),
                           ("execute_commands", "execute_commands")):
        if sum(row[key] for row in core_rows.values()) != result[total_key]:
            raise ValueError(f"Per-core {key} counters do not sum to total")
    if result["cycles"] != sum(result[key] for key in ("commands", "alloc_commands", "release_commands", "idle_cycles")):
        raise ValueError("Command/lifecycle/idle accounting does not equal total cycles")
    if not (0 <= result["multi_array_busy_cycles"] <= result["any_array_busy_cycles"] <= result["cycles"]):
        raise ValueError("Invalid concurrent array-busy counters")
    if cores == 1 and result["multi_array_busy_cycles"]:
        raise ValueError("Single-core run claims overlapping cores")
    if result["busy_idle_cycles"] > result["idle_cycles"]:
        raise ValueError("Busy idle cycles exceed idle cycles")
    if cores == 1:
        if result["all_array_busy_cycles"] != result["any_array_busy_cycles"]:
            raise ValueError("Single-core all/any busy counters disagree")
    elif result["all_array_busy_cycles"] > result["multi_array_busy_cycles"]:
        raise ValueError("All-core busy cycles exceed multicore busy cycles")
    for row in core_rows.values():
        if any(value < 0 for value in row.values()):
            raise ValueError("Negative per-core counter")
        if not 0 <= row["busy_cycles"] <= row["allocated_cycles"] <= result["cycles"]:
            raise ValueError("Per-core busy/allocated counters exceed their measurement window")
        if row["execute_commands"] != tiles // cores * COUNTS_PER_TILE["execute_commands"]:
            raise ValueError("Execute commands are not balanced across full output tiles")
    return {"totals": result, "per_core": [core_rows[i] for i in range(cores)],
            "phases": [phases[name] for name in PHASES]}


def run_command(command: list, log: Path, *, cwd: Path, timeout: int) -> str:
    command = [str(item) for item in command]
    log.parent.mkdir(parents=True, exist_ok=True)
    try:
        process = subprocess.run(command, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                 text=True, encoding="utf-8", errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired as error:
        output = error.stdout or b""
        if isinstance(output, bytes):
            output = output.decode("utf-8", "replace")
        log.write_text(json.dumps(command) + "\n" + output + "\nTIMEOUT\n", encoding="utf-8")
        raise RuntimeError(f"Command timed out; see {relative(log)}") from error
    log.write_text(json.dumps(command) + "\n" + process.stdout + f"\nEXIT_CODE: {process.returncode}\n",
                   encoding="utf-8")
    if process.returncode:
        raise RuntimeError(f"Command exited {process.returncode}; see {relative(log)}")
    return process.stdout


def find_tool(name: str, directory: str | None) -> Path:
    suffix = ".exe" if os.name == "nt" else ""
    if directory:
        candidate = Path(directory) / (name + suffix)
    elif shutil.which(name):
        candidate = Path(shutil.which(name))
    else:
        candidate = Path("F:/iverilog/bin") / (name + suffix)
    if not candidate.is_file():
        raise FileNotFoundError(f"Cannot locate {name}; use --iverilog-bin")
    return candidate.resolve()


def stage_sources(work: Path) -> tuple[list[Path], dict]:
    spec = importlib.util.spec_from_file_location("multicore_perf_board_common", BOARD_HELPER)
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot load {BOARD_HELPER}")
    helper = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helper)
    source = work / "src"
    source.mkdir()
    provenance = helper.base.integration.copy_design_sources("multicore", helper.CORE_RTL, source)
    rtl, patches = helper.board_rtl(work / "rtl_fix", source)
    helper_files = [BOARD_HELPER, BOARD_HELPER.parents[2] / "baseline/scripts/common.py",
                    ROOT / "Part4_FPGA/team/integration_sources.py",
                    ROOT / "Part2_RTL/designs/multicore/provenance.json"]
    return rtl, {"imported_design": provenance, "board_fixes": patches,
                 "compiled_rtl_sha256": {relative(path): sha256(path) for path in rtl},
                 "helper_sha256": {relative(path): sha256(path) for path in helper_files},
                 "testbench_sha256": sha256(TB), "runner_sha256": sha256(Path(__file__))}


def int_list(value: str) -> list[int]:
    try:
        values = [int(part) for part in value.split(",")]
    except ValueError as error:
        raise argparse.ArgumentTypeError("Use comma-separated integers") from error
    if not values or len(set(values)) != len(values):
        raise argparse.ArgumentTypeError("List must be nonempty and contain no duplicates")
    return values


def write_csv(path: Path, runs: list[dict]) -> None:
    fields = ["output_channels", "seed", "cores", "tiles", "waves", "cycles", "speedup",
              "parallel_efficiency", "commands", "responses", "execute_commands", "idle_cycles",
              "array_busy_core_cycles", "any_array_busy_cycles", "multi_array_busy_cycles",
              "array_busy_fraction", "command_issue_fraction", "dense_conv_macs_per_cycle", "nonpadding_macs_per_cycle",
              "raw_mismatches", "relu_mismatches", "fixture_sha256"]
    fields += [f"{phase}_cycles" for phase in PHASES]
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        for run in runs:
            totals, derived = run["metrics"]["totals"], run["derived"]
            row = {key: totals.get(key, derived.get(key)) for key in fields}
            row.update({"output_channels": run["output_channels"], "seed": run["seed"],
                        "fixture_sha256": run["fixture_sha256"],
                        "raw_mismatches": run["correctness"]["raw"]["mismatches"],
                        "relu_mismatches": run["correctness"]["relu"]["mismatches"]})
            row.update({f"{phase['name']}_cycles": phase["cycles"] for phase in run["metrics"]["phases"]})
            writer.writerow(row)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-channels", "--cout", type=int_list, default=[32, 64])
    parser.add_argument("--seeds", type=int_list, default=[7, 23, 284])
    parser.add_argument("--cores", type=int_list, default=[1, 2, 4])
    parser.add_argument("--iverilog-bin")
    parser.add_argument("--timeout", type=int, default=180)
    parser.add_argument("--tag", default=datetime.now(timezone.utc).strftime("run-%Y%m%dT%H%M%SZ-") + uuid.uuid4().hex[:6])
    parser.add_argument("--work-root", type=Path, default=ROOT / "Part3_Verification/work/multicore_performance")
    parser.add_argument("--evidence-root", type=Path, default=HERE / "results")
    parser.add_argument("--output-dir", "--out", type=Path, help="Exact evidence directory; must not exist")
    args = parser.parse_args(argv)
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", args.tag) or args.tag in {".", ".."}:
        parser.error("--tag must be a simple directory name")
    if set(args.output_channels) - {32, 64}:
        parser.error("The benchmark supports output channels 32 and 64 (complete 1/2/4-core waves)")
    if set(args.cores) - {1, 2, 4} or 1 not in args.cores:
        parser.error("Core counts must be a subset of 1,2,4 and include the one-core baseline")
    if args.timeout <= 0:
        parser.error("--timeout must be positive")
    args.cores.sort()
    work = (args.work_root / args.tag).resolve()
    evidence = (args.output_dir or args.evidence_root / args.tag).resolve()
    if work.exists() or evidence.exists():
        parser.error("Work/evidence directory already exists; choose a new --tag or output directory")
    if work == evidence or work.is_relative_to(evidence) or evidence.is_relative_to(work):
        parser.error("Work and evidence directories must not contain one another")
    work.mkdir(parents=True)
    evidence.mkdir(parents=True)
    summary = {"schema_version": 1, "created_utc": datetime.now(timezone.utc).isoformat(),
               "measurement": "cycle-level RTL simulation; no board, CPU, or GPU speedup claim",
               "clock_period_ns_in_testbench": 10,
               "timing_scope": "after initial global reset, through all allocations, fresh input and weight loads, compute, partial writeback, SFU accumulation/ReLU, required raw reads, final ReLU output readback, final releases and registered-reset drain",
               "readback_policy": "raw read is required by the existing ReLU datapath; final ReLU read is the output transfer; no per-tap diagnostic readback",
               "input_policy": "reload all 36 padded activation words for every logical tile; no cross-wave cache credit",
               "busy_definition": "pre-edge array_busy cycles include loading and drain; this is not PE/MAC utilization",
               "python": sys.version, "work": relative(work), "evidence": relative(evidence),
               "requested": {"output_channels": args.output_channels, "seeds": args.seeds, "cores": args.cores},
               "fixtures": [], "runs": [], "errors": [], "ok": False}
    try:
        iverilog, vvp = find_tool("iverilog", args.iverilog_bin), find_tool("vvp", args.iverilog_bin)
        version = run_command([iverilog, "-V"], evidence / "logs/iverilog_version.log", cwd=ROOT, timeout=args.timeout)
        summary["simulator"] = {"iverilog": str(iverilog), "vvp": str(vvp), "version": version.splitlines()[0]}
        rtl, summary["source"] = stage_sources(work)
        for channels in args.output_channels:
            tiles = channels // 8
            executables = {}
            for cores in args.cores:
                executable = work / f"cout{channels}_c{cores}.vvp"
                run_command([iverilog, "-g2012", "-Wall", "-s", "multicore_perf_tb",
                             f"-Pmulticore_perf_tb.NUM_CORES={cores}", f"-Pmulticore_perf_tb.TILES={tiles}",
                             "-o", executable, *rtl, TB], evidence / f"logs/compile_cout{channels}_c{cores}.log",
                            cwd=ROOT, timeout=args.timeout)
                executables[cores] = executable
            for seed in args.seeds:
                name = f"cout{channels}_seed{seed}"
                fixture_dir = evidence / "fixtures" / name
                fixture = generate_fixture(fixture_dir, channels, seed)
                summary["fixtures"].append({"directory": relative(fixture_dir), **fixture})
                baseline_cycles = None
                for cores in args.cores:
                    verify_fixture(fixture_dir, fixture)
                    output = evidence / "runs" / f"{name}_c{cores}"
                    output.mkdir(parents=True)
                    text = run_command([vvp, "-N", executables[cores],
                                        f"+VECTOR_DIR={fixture_dir.as_posix()}", f"+OUTPUT_DIR={output.as_posix()}"],
                                       output / "simulation.log", cwd=ROOT, timeout=args.timeout)
                    metrics = parse_metrics(text, cores, tiles)
                    verify_fixture(fixture_dir, fixture)
                    correctness = {stage: check_readback(output / f"{stage}_readback.txt", fixture_dir / f"{stage}.hex", tiles)
                                   for stage in ("raw", "relu")}
                    totals = metrics["totals"]
                    cycles = totals["cycles"]
                    if cores == 1:
                        baseline_cycles = cycles
                    speedup = baseline_cycles / cycles
                    derived = {"speedup": speedup, "parallel_efficiency": speedup / cores,
                               "array_busy_fraction": totals["array_busy_core_cycles"] / (cores * cycles),
                               "command_issue_fraction": totals["commands"] / cycles,
                               "dense_conv_macs_per_cycle": fixture["dense_convolution_macs"] / cycles,
                               "nonpadding_macs_per_cycle": fixture["nonpadding_convolution_macs"] / cycles,
                               "issued_array_macs_per_cycle": fixture["issued_array_macs"] / cycles}
                    result = {"output_channels": channels, "seed": seed, "fixture_sha256": fixture["fixture_sha256"],
                              "directory": relative(output), "metrics": metrics, "derived": derived,
                              "correctness": correctness, "ok": True}
                    summary["runs"].append(result)
                    write_json(output / "metrics.json", result)
                    print(f"MC_PERF_OK cout={channels} seed={seed} cores={cores} cycles={cycles} speedup={speedup:.4f} mismatches=0", flush=True)
                    write_json(evidence / "summary.json", summary)
        summary["ok"] = len(summary["runs"]) == len(args.output_channels) * len(args.seeds) * len(args.cores)
    except (Exception, SystemExit) as error:
        summary["errors"].append(f"{type(error).__name__}: {error}")
        print(f"MC_PERF_ERROR {summary['errors'][-1]}", file=sys.stderr, flush=True)
    finally:
        write_json(evidence / "summary.json", summary)
        write_csv(evidence / "summary.csv", summary["runs"])
    print(f"MC_PERF_{'PASS' if summary['ok'] else 'FAIL'} runs={len(summary['runs'])} evidence={relative(evidence)}", flush=True)
    return 0 if summary["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
