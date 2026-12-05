#!/usr/bin/env python3
"""Run course-template RTL regression and optional trained-model Part 4 checks.

Run from any directory. Only the Python standard library, iverilog, and vvp
are required. Generated binaries, logs, JSON results, and optional waveforms
are placed under artifacts/sim/part2 (or part4 with --part4) by default.
The trained export must first be generated in the user's PyTorch environment;
this runner verifies checkpoint provenance and needs only standard Python.

The primary core is output stationary. Its testbench runs twice per vector
set: in place (the PEs accumulate all nine kernel positions) and tap wise (the
PEs are unloaded per kernel position and the SFU accumulates).
"""

import argparse
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
from zoneinfo import ZoneInfo


ROOT = Path(__file__).resolve().parents[2]
# Schedule name, extra vvp arguments, and suffix of step and waveform names.
SCHEDULES = (("in_place", [], ""), ("tap_wise", ["+TAPWISE"], "_tap_wise"))
SUMMARY = re.compile(r"PASS: course core_tb schedule=(\w+) cases=(\d+) checked_lanes=(\d+) "
                     r"mismatches=(\d+) cycles=(\d+) check_cycles=(\d+)")
CASE = re.compile(r"PASS: course case=(\S+) schedule=(\w+) checked_lanes=(\d+) mismatches=0 "
                  r"final_outputs=128 cycles=(\d+) check_cycles=(\d+) tokens=(\d+) shifts=(\d+) "
                  r"xmem_writes=(\d+) xmem_reads=(\d+) pmem_writes=(\d+)")


def summarize(log, schedule, cases):
    """Extract the testbench's own totals; reject an incomplete or failed run."""
    match = SUMMARY.search(log)
    if match is None or match[1] != schedule or int(match[2]) != cases or int(match[4]) != 0:
        raise RuntimeError(f"Missing complete {schedule} simulation summary for {cases} case(s).")
    per_case = {}
    for found in CASE.finditer(log):
        if found[2] != schedule:
            raise RuntimeError(f"Case {found[1]} ran schedule {found[2]}, expected {schedule}.")
        cycles, check_cycles = int(found[4]), int(found[5])
        per_case[found[1]] = {
            "checked_lanes": int(found[3]), "cycles": cycles, "check_cycles": check_cycles,
            "schedule_cycles": cycles - check_cycles, "tokens": int(found[6]),
            "psum_shifts": int(found[7]), "xmem_writes": int(found[8]),
            "xmem_reads": int(found[9]), "pmem_writes": int(found[10]),
        }
    if len(per_case) != cases:
        raise RuntimeError(f"Expected {cases} passing case line(s) for {schedule}, found {len(per_case)}.")
    return {"cases": cases, "checked_lanes": int(match[3]), "mismatches": int(match[4]),
            "cycles": int(match[5]), "check_cycles": int(match[6]), "per_case": per_case}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--vcd", action="store_true", help="Record core_tb waveforms for GTKWave.")
    parser.add_argument("--part4", action="store_true", help="Also verify the actual selected Part 1 checkpoint export.")
    parser.add_argument("--export-dir", type=Path, default=ROOT / "artifacts/vectors/part4_trained_validation_0000")
    parser.add_argument("--checkpoint", type=Path, default=ROOT / "artifacts/runs/qat_w4a4/best.pt")
    args = parser.parse_args()
    output = (args.output_dir or ROOT / "artifacts/sim" / ("part4" if args.part4 else "part2")).resolve()
    output.mkdir(parents=True, exist_ok=True)
    for executable in ("iverilog", "vvp"):
        if shutil.which(executable) is None:
            parser.error(f"Required executable not found: {executable}")

    report = {
        "created_at": datetime.now(ZoneInfo("America/Los_Angeles")).isoformat(timespec="seconds"),
        "scope": ("Output-stationary course-template simulation with generated and trained-checkpoint vectors; no FPGA implementation."
                  if args.part4 else "Output-stationary course-template generated-vector regression; no trained-model/FPGA acceptance."),
        "dataflow": "output stationary",
        "language": "Verilog-2005", "passed": False, "steps": [],
    }

    def run(name, command, pass_marker=None):
        started = time.monotonic()
        completed = subprocess.run(command, cwd=ROOT, text=True, stdout=subprocess.PIPE,
                                   stderr=subprocess.STDOUT, timeout=120)
        log = completed.stdout
        (output / (name + ".log")).write_text(log, encoding="utf-8")
        passed = completed.returncode == 0 and "FAIL" not in log
        if pass_marker is not None:
            passed = passed and pass_marker in log
        entry = {
            "name": name, "command": [str(value) for value in command],
            "returncode": completed.returncode,
            "seconds": round(time.monotonic() - started, 3),
            "passed": passed, "warnings": len(re.findall(r"warning", log, re.I)),
            "output": log.strip(),
        }
        report["steps"].append(entry)
        print(f"{'PASS' if passed else 'FAIL'} {name}", flush=True)
        if pass_marker is not None or not passed:
            print(log, end="" if log.endswith("\n") else "\n", flush=True)
        if not passed:
            raise RuntimeError(f"{name} failed; see {output / (name + '.log')}")
        return log

    try:
        version = subprocess.run(["iverilog", "-V"], text=True, stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT, check=True).stdout
        report["iverilog_version"] = version.splitlines()[0]
        generated = output / "generated_vectors"
        run("generate_vectors", [sys.executable, "hardware/tb/generate_vectors.py",
                                 "--output-dir", str(generated)])
        expected = ROOT / "hardware/tb/vectors"
        generated_files = {path.relative_to(generated) for path in generated.rglob("*") if path.is_file()}
        stored_files = {path.relative_to(expected) for path in expected.rglob("*") if path.is_file()}
        if generated_files != stored_files or any(
            (generated / path).read_bytes().replace(b"\r\n", b"\n") != (expected / path).read_bytes().replace(b"\r\n", b"\n")
            for path in generated_files
        ):
            raise RuntimeError("Generated vectors differ from committed fixtures; regenerate and review them.")
        report["vector_reproducibility"] = {"passed": True, "files": len(generated_files)}

        common = ["iverilog", "-g2005", "-Wall", "-I", "hardware/rtl"]
        # This source list excludes BOTH behavioral SRAM modules and core.v.
        # Successful elaboration confirms the intended FPGA hierarchy boundary.
        run("compile_corelet", common + ["-s", "corelet", "-o", str(output / "corelet.vvp"),
                                        "-f", "hardware/filelists/corelet.f"])

        # The weight-stationary array remains for the supplemental command core.
        suites = [
            ("os_array_8x8", "os_mac_array_tb", "hardware/tb/unit/os_mac_array_tb.v", []),
            ("os_array_3x5", "os_mac_array_tb", "hardware/tb/unit/os_mac_array_tb.v",
             ["-Pos_mac_array_tb.ROWS=3", "-Pos_mac_array_tb.COLS=5"]),
            ("os_array_1x1", "os_mac_array_tb", "hardware/tb/unit/os_mac_array_tb.v",
             ["-Pos_mac_array_tb.ROWS=1", "-Pos_mac_array_tb.COLS=1"]),
            ("array_8x8", "mac_array_tb", "hardware/tb/unit/mac_array_tb.v", []),
            ("array_3x5", "mac_array_tb", "hardware/tb/unit/mac_array_tb.v",
             ["-Pmac_array_tb.ROWS=3", "-Pmac_array_tb.COLS=5"]),
            ("array_1x1", "mac_array_tb", "hardware/tb/unit/mac_array_tb.v",
             ["-Pmac_array_tb.ROWS=1", "-Pmac_array_tb.COLS=1", "-Pmac_array_tb.COL_W=1"]),
            ("buffers_sfu", "buffers_sfu_tb", "hardware/tb/unit/buffers_sfu_tb.v", []),
            ("core_control", "core_control_tb", "hardware/tb/unit/core_control_tb.v", []),
            ("command_core", "command_core_tb", "hardware/tb/command_core_tb.v", []),
        ]
        for name, top, testbench, parameters in suites:
            executable = output / (name + ".vvp")
            run("compile_" + name, common + parameters + ["-s", top, "-o", str(executable),
                                                         "-f", "hardware/filelists/core.f", testbench])
            invocation = ["vvp", "-N", str(executable)]
            if top == "command_core_tb":
                invocation.append("+VECTOR_DIR=" + str(generated))
            marker = "PASS: command_core_tb" if top == "command_core_tb" else "PASS"
            run("simulate_" + name, invocation, pass_marker=marker)

        core_executable = output / "core.vvp"
        run("compile_core", common + ["-s", "core_tb", "-o", str(core_executable),
                                     "-f", "hardware/filelists/core.f", "hardware/tb/core_tb.v"])
        report["generated_cases"] = {}
        for schedule, flags, suffix in SCHEDULES:
            invocation = ["vvp", "-N", str(core_executable), "+VECTOR_DIR=" + str(generated),
                          "+OUTPUT_DIR=" + str(output)] + flags
            if args.vcd:
                invocation.append("+VCD=" + str(output / f"core_tb{suffix}.vcd"))
            log = run("simulate_core" + suffix, invocation,
                      pass_marker=f"PASS: course core_tb schedule={schedule}")
            report["generated_cases"][schedule] = summarize(log, schedule, cases=7)

        if args.part4:
            trained_vectors = output / "trained_vectors"
            run("prepare_trained_vectors", [
                sys.executable, "hardware/tb/prepare_trained_vectors.py",
                "--export-dir", str(args.export_dir.resolve()),
                "--checkpoint", str(args.checkpoint.resolve()),
                "--output-dir", str(trained_vectors),
            ])
            export = json.loads((args.export_dir / "manifest.json").read_text())
            schedules = {}
            for schedule, flags, suffix in SCHEDULES:
                invocation = ["vvp", "-N", str(core_executable),
                              "+VECTOR_DIR=" + str(trained_vectors),
                              "+OUTPUT_DIR=" + str(output)] + flags
                if args.vcd:
                    invocation.append("+VCD=" + str(output / f"part4_core_tb{suffix}.vcd"))
                log = run("simulate_trained_core" + suffix, invocation,
                          pass_marker=f"PASS: course core_tb schedule={schedule}")
                comparisons = {}
                for kind, golden_name in (("raw", "psum_raw.txt"), ("psum", "psum.txt")):
                    actual_path = output / f"trained_validation_0000_{schedule}_actual_{kind}.txt"
                    golden_path = args.export_dir / golden_name
                    actual = [int(value) for value in actual_path.read_text().split()]
                    golden = [int(value) for value in golden_path.read_text().split()]
                    if len(actual) != 128 or len(golden) != 128:
                        raise RuntimeError("Expected exactly 128 scalar outputs from the selected 8x4x4 layer.")
                    mismatch = sum(a != b for a, b in zip(actual, golden))
                    maximum_error = max(abs(a-b) for a, b in zip(actual, golden))
                    byte_identical = actual_path.read_bytes() == golden_path.read_bytes()
                    text_identical = (actual_path.read_bytes().replace(b"\r\n", b"\n") ==
                                      golden_path.read_bytes().replace(b"\r\n", b"\n"))
                    comparisons[kind] = {
                        "elements": len(golden), "mismatches": mismatch,
                        "maximum_absolute_integer_error": maximum_error,
                        "byte_identical": byte_identical, "text_identical_after_crlf_to_lf": text_identical,
                        "actual_path": str(actual_path), "expected_path": str(golden_path),
                        "actual_sha256": hashlib.sha256(actual_path.read_bytes()).hexdigest(),
                        "expected_sha256": hashlib.sha256(golden_path.read_bytes()).hexdigest(),
                    }
                    if mismatch or not text_identical:
                        raise RuntimeError(f"Part 4 {golden_name} disagrees with actual SRAM readback ({schedule}).")
                schedules[schedule] = dict(summarize(log, schedule, cases=1), comparison=comparisons)
            report["part4"] = {
                "passed": True, "checkpoint": export["checkpoint"],
                "target_layer": export["target_layer"], "sample": export["sample"],
                "convolution": export["convolution"],
                "software_float32_recovery_error": export["verification"]["maximum_absolute_error"],
                "schedules": schedules,
                "vector_manifest": str(trained_vectors / "manifest.json"),
            }
            print("PASS Part 4: actual raw and ReLU SRAM results of both schedules exactly match all 128 expected integers each.", flush=True)

        template = ROOT / "references/ece284fa25/project/core_tb.v"
        report["course_template"] = {
            "path": str(template.relative_to(ROOT)),
            "sha256": hashlib.sha256(template.read_bytes()).hexdigest() if template.is_file() else None,
            "status": "recorded" if template.is_file() else "unavailable",
            "note": "Reference template provenance only; no template comparison is claimed.",
            "completed_testbench": "hardware/tb/core_tb.v",
            "preserved": ["inst[33:0] bit layout", "registered *_q controls", "manual clock",
                          "weight base address 1024", "per-kernel loading/execution loop",
                          "binary files and three headers", "address-file-driven SFU accumulation"],
            "adapted_to_output_stationary": [
                "IFIFO bits [5:4] carry weights; load bit [0] is reserved",
                "activation words are per pixel tile and token instead of a padded-tile scan",
                "all nine kernel positions stay in XMEM and are re-read for each pixel tile",
                "psum_shift sideband unloads the array into OFIFO",
                "in-place and tap-wise schedules"],
            "extensions": ["32-bit psum", "SFU/writeback sidebands", "SRAM readback",
                           "stage-6 and stage-7 writeback", "strict assertions and result capture"],
        }

        source_paths = sorted(path for folder in ("hardware/rtl", "hardware/tb", "hardware/filelists")
                              for path in (ROOT / folder).rglob("*")
                              if path.is_file() and "__pycache__" not in path.parts)
        report["source_sha256"] = {str(path.relative_to(ROOT)): hashlib.sha256(path.read_bytes()).hexdigest()
                                   for path in source_paths}
        report["passed"] = True
    except (RuntimeError, subprocess.SubprocessError, OSError) as error:
        report["error"] = str(error)
        print(f"FAIL: {error}", file=sys.stderr)
    finally:
        report_path = output / "results.json"
        report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(f"Results: {report_path}", flush=True)
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
