#!/usr/bin/env python3
"""Verify actual compiled WS/OS testbenches reject one-bit golden corruption."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from Part3_Verification.dataflow import run_compare as compare
from Part3_Verification.multicore import run_perf as base


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("summary", type=Path)
    parser.add_argument("--timeout", type=int, default=600)
    args = parser.parse_args()
    summary = json.loads(args.summary.read_text(encoding="utf-8"))
    if not summary.get("ok") or base.sha256(compare.TB) != summary["source"]["testbench_sha256"]:
        parser.error("Requires passing measurement from the current TB")
    work = ROOT / summary["work"]
    target = args.summary.resolve().parent / "checks/failure-detection"
    scratch = work / "failure-detection"
    if target.exists() or scratch.exists():
        parser.error("Refusing to overwrite existing fault-detection evidence")
    target.mkdir(parents=True)
    scratch.mkdir()
    first = summary["fixtures"][0]
    fixture = ROOT / first["directory"]
    channels = first["shape"]["output_channels"]
    base.verify_fixture(fixture, first)

    def probe(variant, stage):
        name = variant + "_" + stage
        testdir = scratch / name
        shutil.copytree(fixture, testdir)
        golden = testdir / (stage + ".hex")
        words = golden.read_text(encoding="ascii").splitlines()
        before = words[0]
        words[0] = f"{int(before,16) ^ 1:064x}"
        golden.write_text("\n".join(words) + "\n", encoding="ascii", newline="\n")
        output = testdir / "output"
        output.mkdir()
        executable = work / f"{'ws' if variant == 'ws' else 'os'}_cout{channels}.vvp"
        command = [summary["simulator"]["vvp"], "-N", str(executable),
                   f"+VECTOR_DIR={testdir.as_posix()}", f"+OUTPUT_DIR={output.as_posix()}",
                   f"+TAPWISE={int(variant == 'os_tapwise')}"]
        run = subprocess.run(command, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             text=True, encoding="utf-8", errors="replace", timeout=args.timeout)
        expected = f"FAIL dataflow_perf_tb: relu={int(stage == 'relu')} tile=0 pixel=0 lane=0"
        (target / (name + ".log")).write_text(json.dumps(command) + "\n" + run.stdout +
                                                f"\nEXIT_CODE: {run.returncode}\n", encoding="utf-8", newline="\n")
        return {"variant": variant, "stage": stage, "before": before, "after": words[0],
                "returncode": run.returncode, "expected_failure": expected,
                "executable_sha256": base.sha256(executable),
                "detected": run.returncode != 0 and expected in run.stdout and "PASS dataflow_perf_tb" not in run.stdout}

    with ThreadPoolExecutor(max_workers=3) as executor:
        futures = [executor.submit(probe, variant, stage) for variant in compare.VARIANTS for stage in ("raw", "relu")]
        probes = [future.result() for future in futures]
    base.verify_fixture(fixture, first)
    result = {"benchmark": base.relative(args.summary), "testbench_sha256": base.sha256(compare.TB),
              "checker_sha256": base.sha256(Path(__file__)), "original_fixture_unchanged": True,
              "probes": probes, "ok": all(p["detected"] for p in probes)}
    base.write_json(target / "summary.json", result)
    for p in probes:
        print(f"FAULT_CHECK {p['variant']} {p['stage']} detected={p['detected']} exit={p['returncode']}")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
