#!/usr/bin/env python3
"""Run course-template RTL regression and optional trained-model Part 4 checks.

Run from any directory. Only the Python standard library, iverilog, and vvp
are required. Generated binaries, logs, JSON results, and optional waveforms
are placed under artifacts/sim/part2 (or part4 with --part4) by default.
The trained export must first be generated in the user's PyTorch environment;
this runner verifies checkpoint provenance and needs only standard Python.

--differential adds the video-frame flow: it builds stimulus and expected
outputs from the course frames, runs the differential and the conventional
method on the same core, and measures accuracy from the hardware outputs.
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
DIFFERENTIAL_CASE = re.compile(r"PASS: differential case=(\S+) method=(\w+) (.*)")
DIFFERENTIAL_SUMMARY = re.compile(r"PASS: differential_tb method=(\w+) cases=(\d+) checked_lanes=(\d+) "
                                  r"mismatches=(\d+) cycles=(\d+) check_cycles=(\d+)")


def differential_counters(log, method, cases):
    """Return the testbench's own per-case counters; reject an incomplete run."""
    summary = DIFFERENTIAL_SUMMARY.search(log)
    if (summary is None or summary[1] != method or int(summary[2]) != len(cases)
            or int(summary[4]) != 0):
        raise RuntimeError(f"Missing complete {method} simulation summary.")
    counters = {}
    for found in DIFFERENTIAL_CASE.finditer(log):
        if found[2] != method:
            raise RuntimeError(f"Case {found[1]} ran method {found[2]}, expected {method}.")
        values = {key: int(value) for key, value in re.findall(r"(\w+)=(\d+)", found[3])}
        values["schedule_cycles"] = values["cycles"] - values["check_cycles"]
        counters[found[1]] = values
    if sorted(counters) != sorted(cases):
        raise RuntimeError(f"Expected {method} results for {sorted(cases)}, found {sorted(counters)}.")
    return counters


def read_integers(path, elements):
    values = [int(value) for value in path.read_text().split()]
    if len(values) != elements:
        raise RuntimeError(f"{path}: expected {elements} integers, found {len(values)}.")
    return values


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--vcd", action="store_true", help="Record core_tb.vcd for GTKWave.")
    parser.add_argument("--part4", action="store_true", help="Also verify the actual selected Part 1 checkpoint export.")
    parser.add_argument("--differential-timeout", type=int, default=3600, help="Timeout in seconds for each full-frame method (default: 3600).")
    parser.add_argument("--differential", action="store_true",
                        help="Also run differential video-frame processing and its conventional baseline.")
    parser.add_argument("--frames-dir", type=Path, default=ROOT / "differential_input_batch")
    parser.add_argument("--export-dir", type=Path, default=ROOT / "artifacts/vectors/part4_trained_validation_0000")
    parser.add_argument("--checkpoint", type=Path, default=ROOT / "artifacts/runs/qat_w4a4/best.pt")
    args = parser.parse_args()
    if args.differential_timeout <= 0:
        parser.error("--differential-timeout must be positive")
    output = (args.output_dir or ROOT / "artifacts/sim" / ("part4" if args.part4 else "part2")).resolve()
    output.mkdir(parents=True, exist_ok=True)
    for executable in ("iverilog", "vvp"):
        if shutil.which(executable) is None:
            parser.error(f"Required executable not found: {executable}")

    report = {
        "created_at": datetime.now(ZoneInfo("America/Los_Angeles")).isoformat(timespec="seconds"),
        "scope": ("Course-template seven-stage simulation with generated and trained-checkpoint vectors; no FPGA implementation."
                  if args.part4 else "Course-template seven-stage generated-vector regression; no trained-model/FPGA acceptance."),
        "language": "Verilog-2005", "passed": False, "steps": [],
    }

    def run(name, command, pass_marker=None, timeout=120):
        started = time.monotonic()
        completed = subprocess.run(command, cwd=ROOT, text=True, stdout=subprocess.PIPE,
                                   stderr=subprocess.STDOUT, timeout=timeout)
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
        # A run from another branch may have left fixtures of a different
        # layout here; the comparison below must see only this run's files.
        shutil.rmtree(generated, ignore_errors=True)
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

        suites = [
            ("array_8x8", "mac_array_tb", "hardware/tb/unit/mac_array_tb.v", []),
            ("array_3x5", "mac_array_tb", "hardware/tb/unit/mac_array_tb.v",
             ["-Pmac_array_tb.ROWS=3", "-Pmac_array_tb.COLS=5"]),
            ("array_1x1", "mac_array_tb", "hardware/tb/unit/mac_array_tb.v",
             ["-Pmac_array_tb.ROWS=1", "-Pmac_array_tb.COLS=1", "-Pmac_array_tb.COL_W=1"]),
            ("buffers_sfu", "buffers_sfu_tb", "hardware/tb/unit/buffers_sfu_tb.v", []),
            ("differential_control", "differential_control_tb",
             "hardware/tb/unit/differential_control_tb.v", []),
            ("command_core", "command_core_tb", "hardware/tb/command_core_tb.v", []),
            ("core", "core_tb", "hardware/tb/core_tb.v", []),
        ]
        for name, top, testbench, parameters in suites:
            executable = output / (name + ".vvp")
            run("compile_" + name, common + parameters + ["-s", top, "-o", str(executable),
                                                         "-f", "hardware/filelists/core.f", testbench])
            invocation = ["vvp", "-N", str(executable)]
            if top in ("core_tb", "command_core_tb"):
                invocation.append("+VECTOR_DIR=" + str(generated))
            if top == "core_tb":
                invocation.append("+OUTPUT_DIR=" + str(output))
                if args.vcd:
                    invocation.append("+VCD=" + str(output / "core_tb.vcd"))
            marker = "PASS: course core_tb" if top == "core_tb" else (
                "PASS: command_core_tb" if top == "command_core_tb" else "PASS")
            run("simulate_" + name, invocation, pass_marker=marker)

        if args.part4:
            trained_vectors = output / "trained_vectors"
            run("prepare_trained_vectors", [
                sys.executable, "hardware/tb/prepare_trained_vectors.py",
                "--export-dir", str(args.export_dir.resolve()),
                "--checkpoint", str(args.checkpoint.resolve()),
                "--output-dir", str(trained_vectors),
            ])
            invocation = ["vvp", "-N", str(output / "core.vvp"),
                          "+VECTOR_DIR=" + str(trained_vectors),
                          "+OUTPUT_DIR=" + str(output)]
            if args.vcd:
                invocation.append("+VCD=" + str(output / "part4_core_tb.vcd"))
            log = run("simulate_trained_core", invocation, pass_marker="PASS: course core_tb")
            export = json.loads((args.export_dir / "manifest.json").read_text())
            comparisons = {}
            for suffix, golden_name in (("raw", "psum_raw.txt"), ("psum", "psum.txt")):
                actual_path = output / f"trained_validation_0000_actual_{suffix}.txt"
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
                comparisons[suffix] = {
                    "elements": len(golden), "mismatches": mismatch,
                    "maximum_absolute_integer_error": maximum_error,
                    "byte_identical": byte_identical, "text_identical_after_crlf_to_lf": text_identical,
                    "actual_path": str(actual_path), "expected_path": str(golden_path),
                    "actual_sha256": hashlib.sha256(actual_path.read_bytes()).hexdigest(),
                    "expected_sha256": hashlib.sha256(golden_path.read_bytes()).hexdigest(),
                }
                if mismatch or not text_identical:
                    raise RuntimeError(f"Part 4 {golden_name} disagrees with actual SRAM readback.")
            match = re.search(r"PASS: course core_tb cases=(\d+) checked_lanes=(\d+) mismatches=(\d+) cycles=(\d+)", log)
            if match is None or int(match[1]) != 1 or int(match[3]) != 0:
                raise RuntimeError("Missing complete trained-case simulation summary.")
            report["part4"] = {
                "passed": True, "checkpoint": export["checkpoint"],
                "target_layer": export["target_layer"], "sample": export["sample"],
                "convolution": export["convolution"],
                "software_float32_recovery_error": export["verification"]["maximum_absolute_error"],
                "checked_lanes": int(match[2]), "simulation_cycles": int(match[4]),
                "comparison": comparisons,
                "vector_manifest": str(trained_vectors / "manifest.json"),
            }
            print("PASS Part 4: actual raw and ReLU SRAM results exactly match all 128 expected integers each.", flush=True)

        if args.differential:
            from prepare_differential_vectors import CASES, CHANNELS, PIXELS, error_metrics

            work = output / "differential"
            vectors = work / "vectors"
            work.mkdir(parents=True, exist_ok=True)
            run("prepare_differential_vectors", [
                sys.executable, "hardware/tb/prepare_differential_vectors.py",
                "--frames-dir", str(args.frames_dir.resolve()),
                "--export-dir", str(args.export_dir.resolve()),
                "--output-dir", str(vectors),
            ], pass_marker="PASS: nibble shift-and-add")
            manifest = json.loads((vectors / "manifest.json").read_text())
            executable = output / "differential.vvp"
            run("compile_differential", common + ["-s", "differential_tb", "-o", str(executable),
                                                 "-f", "hardware/filelists/core.f",
                                                 "hardware/tb/differential_tb.v"])
            counters = {}
            for method, flags in (("differential", []), ("conventional", ["+CONVENTIONAL"])):
                log = run("simulate_" + method, ["vvp", "-N", str(executable),
                                                "+VECTOR_DIR=" + str(vectors),
                                                "+OUTPUT_DIR=" + str(work)] + flags,
                          pass_marker=f"PASS: differential_tb method={method}", timeout=args.differential_timeout)
                counters[method] = differential_counters(log, method, CASES)
            if args.vcd:
                # One case of one method, down to the corelet's own signals,
                # keeps the waveform to a usable size.
                run("simulate_differential_waveform", [
                    "vvp", "-N", str(executable), "+VECTOR_DIR=" + str(vectors),
                    "+OUTPUT_DIR=" + str(work), "+CASE=provided", "+VCD_DEPTH=3",
                    "+VCD=" + str(work / "differential_tb.vcd"),
                ], pass_marker="PASS: differential_tb method=differential", timeout=args.differential_timeout)

            # Accuracy is measured on what the hardware stored, read back
            # through its public port, not on the Python golden values.
            elements = CHANNELS * PIXELS
            cases = {}
            for case in CASES:
                frames = {}
                for index in range(4):
                    reference_path = vectors / case / f"y{index}_reference.txt"
                    golden_path = vectors / case / ("y0.txt" if index == 0 else f"y{index}_reconstructed.txt")
                    differential_path = work / f"{case}_differential_y{index}_actual.txt"
                    conventional_path = work / f"{case}_conventional_y{index}_actual.txt"
                    reference = read_integers(reference_path, elements)
                    hardware = read_integers(differential_path, elements)
                    if differential_path.read_bytes().replace(b"\r\n", b"\n") != golden_path.read_bytes().replace(b"\r\n", b"\n"):
                        raise RuntimeError(f"{case}: differential Y{index} disagrees with its expected file.")
                    if conventional_path.read_bytes().replace(b"\r\n", b"\n") != reference_path.read_bytes().replace(b"\r\n", b"\n"):
                        raise RuntimeError(f"{case}: conventional Y{index} disagrees with the 8-bit reference.")
                    entry = {
                        "differential_matches_expected_file": True,
                        "file_comparison": "text after CRLF-to-LF normalization",
                        "conventional_matches_8bit_reference": True,
                        "differential_vs_8bit_reference": error_metrics(hardware, reference),
                        "differential_actual_sha256": hashlib.sha256(differential_path.read_bytes()).hexdigest(),
                        "expected_sha256": hashlib.sha256(golden_path.read_bytes()).hexdigest(),
                    }
                    if index:
                        saturation = manifest["cases"][case]["frames"][str(index)]
                        entry["saturated_values"] = saturation["saturated_values"]
                        entry["saturated_fraction"] = saturation["saturated_fraction"]
                    frames[f"Y{index}"] = entry
                differential, conventional = counters["differential"][case], counters["conventional"][case]
                cases[case] = {
                    "hardware_y0_matches_expected_exactly": True,
                    "frames": frames,
                    "accumulator": manifest["cases"][case]["accumulator"],
                    "differential": differential, "conventional": conventional,
                    "pass_reduction": {
                        "passes": [conventional["passes"], differential["passes"]],
                        "schedule_cycles": [conventional["schedule_cycles"], differential["schedule_cycles"]],
                        "cycle_ratio": differential["schedule_cycles"] / conventional["schedule_cycles"],
                        "kernel_loads": [conventional["kernel_loads"], differential["kernel_loads"]],
                        "order": "[conventional, differential]",
                    },
                }
                if differential["kernel_loads"] != 9 or differential["passes"] != 5:
                    raise RuntimeError("Differential method must run five passes on nine weight loads.")
            report["differential"] = {
                "passed": True, "delta_generation": manifest["delta_generation"],
                "frames_dir": str(args.frames_dir), "vector_manifest": str(vectors / "manifest.json"),
                "cases": cases,
            }
            provided = cases["provided"]
            print("PASS differential: hardware Y0 exact; differential Y1..Y3 equal their expected files; "
                  f"{provided['pass_reduction']['passes'][0]} -> {provided['pass_reduction']['passes'][1]} passes, "
                  f"{provided['pass_reduction']['schedule_cycles'][0]} -> "
                  f"{provided['pass_reduction']['schedule_cycles'][1]} schedule cycles.", flush=True)

        template = ROOT / "references/ece284fa25/project/core_tb.v"
        report["course_template"] = {
            "path": str(template.relative_to(ROOT)),
            "sha256": hashlib.sha256(template.read_bytes()).hexdigest() if template.is_file() else None,
            "status": "recorded" if template.is_file() else "unavailable",
            "note": "Reference template provenance only; no template comparison is claimed.",
            "completed_testbench": "hardware/tb/core_tb.v",
            "preserved": ["inst[33:0] bit layout", "registered *_q controls", "manual clock",
                          "36-position padded activation tile", "weight base address 1024",
                          "per-kernel loading/execution/OFIFO loop", "binary files and three headers",
                          "address-file-driven SFU accumulation"],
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
