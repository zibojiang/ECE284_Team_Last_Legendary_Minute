#!/usr/bin/env python3
"""Compile and simulate the Part 1 Step 6 +alpha scalable multi-core RTL."""

import argparse
from datetime import datetime
import json
from pathlib import Path
import re
import shutil
import subprocess
import time
from zoneinfo import ZoneInfo


ROOT = Path(__file__).resolve().parents[2]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output-dir", type=Path,
        default=ROOT / "artifacts" / "sim" / "scalable",
    )
    parser.add_argument(
        "--report", type=Path,
        help="Optional second location for the JSON summary.",
    )
    args = parser.parse_args()
    output = args.output_dir.resolve()
    output.mkdir(parents=True, exist_ok=True)
    for executable in ("iverilog", "vvp"):
        if shutil.which(executable) is None:
            parser.error(f"Required executable not found: {executable}")

    report = {
        "created_at": datetime.now(ZoneInfo("America/Los_Angeles")).isoformat(
            timespec="seconds"
        ),
        "scope": (
            "Parameterized scalable_core compile matrix and two-core tiled "
            "layer functional simulation; no FPGA place-and-route."
        ),
        "language": "Verilog-2005",
        "passed": False,
        "steps": [],
    }

    def run(name, command, marker=None):
        started = time.monotonic()
        completed = subprocess.run(
            [str(value) for value in command], cwd=ROOT, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120,
        )
        log = completed.stdout
        (output / f"{name}.log").write_text(log, encoding="utf-8")
        passed = completed.returncode == 0 and "error:" not in log.lower()
        if marker is not None:
            passed = passed and marker in log and "FAIL" not in log
        report["steps"].append({
            "name": name,
            "command": [str(value) for value in command],
            "returncode": completed.returncode,
            "seconds": round(time.monotonic() - started, 3),
            "passed": passed,
            "warnings": len(re.findall(r"warning", log, re.I)),
            "output": log.strip(),
        })
        print(f"{'PASS' if passed else 'FAIL'} {name}")
        if log:
            print(log, end="" if log.endswith("\n") else "\n")
        if not passed:
            raise RuntimeError(f"{name} failed; see {output / (name + '.log')}")
        return log

    try:
        version = subprocess.run(
            ["iverilog", "-V"], cwd=ROOT, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, check=True,
        ).stdout
        report["iverilog_version"] = version.splitlines()[0]
        common = ["iverilog", "-g2005", "-Wall", "-Ihardware/rtl"]
        filelist = ["-f", "hardware/filelists/scalable_core.f"]

        # Compile several sizes to verify that NUM_CORES is not hard-coded.
        for cores in (1, 2, 3, 4):
            run(
                f"compile_{cores}_cores",
                common + [
                    "-s", "scalable_core",
                    f"-Pscalable_core.NUM_CORES={cores}",
                    "-o", output / f"scalable_{cores}.vvp",
                ] + filelist,
            )

        executable = output / "scalable_core_tb.vvp"
        run(
            "compile_functional",
            common + ["-s", "scalable_core_tb", "-o", executable]
            + filelist + ["hardware/tb/scalable_core_tb.v"],
        )
        log = run(
            "simulate_functional", ["vvp", "-N", executable],
            marker="PASS scalable_core_tb",
        )
        match = re.search(
            r"cores=(\d+) tiles=(\d+) commands=(\d+) checks=(\d+) "
            r"A=(-?\d+) B=(-?\d+) tagged_merge=(\d+)", log,
        )
        if match is None:
            raise RuntimeError("Functional summary was not parseable.")
        report["functional"] = {
            "cores": int(match[1]),
            "tiles": int(match[2]),
            "commands": int(match[3]),
            "checks": int(match[4]),
            "tile_a_lane_value": int(match[5]),
            "tile_b_lane_value": int(match[6]),
            "tagged_responses": int(match[7]),
            "output_lanes_per_tile": 8,
            "mismatches": 0,
        }
        report["passed"] = True
    except (RuntimeError, subprocess.SubprocessError, OSError) as error:
        report["error"] = str(error)
        print(f"FAIL: {error}")
    finally:
        result_text = json.dumps(report, indent=2) + "\n"
        result_path = output / "results.json"
        result_path.write_text(result_text, encoding="utf-8")
        if args.report is not None:
            report_path = args.report.resolve()
            report_path.parent.mkdir(parents=True, exist_ok=True)
            report_path.write_text(result_text, encoding="utf-8")
        print(f"Results: {result_path}")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
