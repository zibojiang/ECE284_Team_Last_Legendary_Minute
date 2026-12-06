#!/usr/bin/env python3
"""Confirm that compiled benchmark RTL rejects one-bit raw/ReLU golden faults.

Requires the disposable work directory retained by a successful run_perf.py run.
Only new copies of fixtures are mutated; original measurement evidence is checked
before and after each probe. No design RTL is modified.
"""

import argparse
import json
from pathlib import Path
import shutil
import subprocess

import run_perf as perf


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("summary", type=Path)
    parser.add_argument("--tag", default="failure-detection")
    parser.add_argument("--timeout", type=int, default=180)
    args = parser.parse_args()
    summary = json.loads(args.summary.read_text(encoding="utf-8"))
    if not summary.get("ok"):
        parser.error("Requires a successful benchmark summary")
    if perf.sha256(perf.TB) != summary["source"]["testbench_sha256"]:
        parser.error("Testbench has changed since the measured run; rerun the benchmark first")
    if not args.tag or Path(args.tag).name != args.tag or args.tag in {".", ".."}:
        parser.error("--tag must be a simple directory name")
    first = summary["fixtures"][0]
    fixture = perf.ROOT / first["directory"]
    channels = first["shape"]["output_channels"]
    work = perf.ROOT / summary["work"]
    executable = work / f"cout{channels}_c1.vvp"
    if not executable.is_file():
        parser.error("Compiled work files are missing; rerun the benchmark first")
    evidence = args.summary.resolve().parent / "checks" / args.tag
    scratch = work / args.tag
    if evidence.exists() or scratch.exists():
        parser.error("Probe output already exists; choose another --tag")
    evidence.mkdir(parents=True)
    scratch.mkdir()
    report = {"benchmark": perf.relative(args.summary),
              "testbench_sha256": summary["source"]["testbench_sha256"],
              "executable_sha256": perf.sha256(executable), "probes": [], "ok": False}
    for relu_flag, stage in enumerate(("raw", "relu")):
        perf.verify_fixture(fixture, first)
        vectors = scratch / stage / "vectors"
        shutil.copytree(fixture, vectors)
        output = scratch / stage / "output"
        output.mkdir()
        target = vectors / f"{stage}.hex"
        words = target.read_text(encoding="ascii").splitlines()
        before = words[0]
        words[0] = f"{int(before, 16) ^ 1:064x}"
        target.write_text("\n".join(words) + "\n", encoding="ascii", newline="\n")
        command = [summary["simulator"]["vvp"], "-N", str(executable),
                   f"+VECTOR_DIR={vectors.as_posix()}", f"+OUTPUT_DIR={output.as_posix()}"]
        result = subprocess.run(command, cwd=perf.ROOT, text=True, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, timeout=args.timeout)
        (evidence / f"{stage}.log").write_text(json.dumps(command) + "\n" + result.stdout +
                                               f"\nEXIT_CODE: {result.returncode}\n", encoding="utf-8")
        expected = f"FAIL multicore_perf_tb: relu={relu_flag} tile=0 pixel=0 lane=0"
        passed = result.returncode != 0 and expected in result.stdout and "PASS multicore_perf_tb" not in result.stdout
        report["probes"].append({"stage": stage, "fault": "golden first word, lane 0, bit 0",
                                  "before": before, "after": words[0], "returncode": result.returncode,
                                  "expected_failure": expected, "detected": passed})
        perf.verify_fixture(fixture, first)
        print(f"{'PASS' if passed else 'FAIL'} {stage} golden corruption detection", flush=True)
    report["ok"] = all(probe["detected"] for probe in report["probes"])
    perf.write_json(evidence / "summary.json", report)
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
