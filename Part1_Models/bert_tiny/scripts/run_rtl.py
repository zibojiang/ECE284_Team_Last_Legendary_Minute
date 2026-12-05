"""Simulate primitive op cases on the unmodified RTL (Icarus Verilog).

    python Part1_Models/bert_tiny/scripts/run_rtl.py --cases Part1_Models/bert_tiny/work/cases \
        --out Part1_Models/bert_tiny/work/sim/real --jobs 20 --summary Part1_Models/bert_tiny/results/rtl_real.json

Every directory below --cases that holds an op.json is one case. For the case
<cases>/<rel> the run writes <out>/<rel>/actual.txt (layout of psum.txt) and
<out>/<rel>/result.json. A case is skipped when its result.json reports a
pass for exactly the current case files, control program, RTL and testbench
(compared by hash), so an interrupted run can be continued; --force simulates
everything again.
The exit code is non-zero when any case fails.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Dict, List

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from nlpmap import hwio  # noqa: E402
from nlpmap import primitive as P  # noqa: E402
from nlpmap import rtlsim  # noqa: E402


def _weight(case_dir: Path) -> int:
    """Rough simulation cost of a case, used to start the long ones first."""
    op = json.loads((case_dir / "op.json").read_text(encoding="utf-8"))
    return int(op["positions"]) * int(op["d_in"]) * int(op["d_out"])


def _work(vvp: str, case_dir: str, out_dir: str, trace: bool, keep: bool) -> Dict[str, Any]:
    try:
        return rtlsim.run_case(vvp, case_dir, out_dir, trace=trace, keep_program=keep)
    except Exception as exc:  # a crash of one case must not stop the others
        return {"name": Path(case_dir).name, "pass": False,
                "reasons": ["%s: %s" % (type(exc).__name__, exc)]}


def _cached(case_dir: Path, out_dir: Path) -> Dict[str, Any]:
    """An earlier passing result, only if it belongs to the current case, program and sources."""
    path = out_dir / "result.json"
    if not path.exists() or not (out_dir / "actual.txt").exists():
        return {}
    try:
        result = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return {}
    if not result.get("pass") or result.get("fingerprint") != rtlsim.expected_fingerprint(case_dir):
        return {}
    case = P.read_case(case_dir)
    actual = hwio.read_int_lines(out_dir / "actual.txt")
    if actual.shape[0] != case.y.size or (actual.reshape(case.y.shape) != case.y).any():
        return {}
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--cases", required=True, help="root directory of the op cases")
    parser.add_argument("--out", required=True, help="root directory of the simulation results")
    parser.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 2) - 4))
    parser.add_argument("--summary", default="", help="JSON file for the run summary")
    parser.add_argument("--force", action="store_true", help="simulate passed cases again")
    parser.add_argument("--trace", action="store_true", help="keep a per-cycle status trace")
    parser.add_argument("--keep-program", action="store_true", help="keep program.hex files")
    args = parser.parse_args()

    cases_root, out_root = Path(args.cases).resolve(), Path(args.out).resolve()
    case_dirs = sorted(P.list_cases(cases_root), key=_weight, reverse=True)
    if not case_dirs:
        print("no op cases below %s" % cases_root)
        return 2
    vvp = rtlsim.compile_testbench(out_root)
    start = time.time()
    rows: Dict[str, Dict[str, Any]] = {}
    todo: List[Path] = []
    for case_dir in case_dirs:
        rel = case_dir.relative_to(cases_root).as_posix()
        cached = {} if args.force else _cached(case_dir, out_root / rel)
        if cached:
            rows[rel] = dict(cached, reused=True)
        else:
            todo.append(case_dir)
    print("%d cases, %d reused, %d to simulate with %d jobs"
          % (len(case_dirs), len(rows), len(todo), args.jobs), flush=True)
    with ProcessPoolExecutor(max_workers=args.jobs) as pool:
        futures = {}
        for case_dir in todo:
            rel = case_dir.relative_to(cases_root).as_posix()
            futures[pool.submit(_work, str(vvp), str(case_dir), str(out_root / rel),
                                args.trace, args.keep_program)] = rel
        for done, future in enumerate(as_completed(futures), 1):
            rel = futures[future]
            rows[rel] = dict(future.result(), reused=False)
            row = rows[rel]
            print("[%d/%d %6.0fs] %-4s %s cycles=%s %s" % (
                done, len(futures), time.time() - start, "PASS" if row["pass"] else "FAIL",
                rel, row.get("cycles"), "; ".join(row.get("reasons", []))), flush=True)
    failed = sorted(rel for rel, row in rows.items() if not row["pass"])
    version = subprocess.run(["iverilog", "-V"], text=True, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT).stdout.splitlines()[0]
    summary = {
        "cases_root": cases_root.relative_to(rtlsim.REPO).as_posix()
        if rtlsim.REPO in cases_root.parents else str(cases_root),
        "simulator": version,
        "rtl": rtlsim.rtl_fingerprint(),
        "testbench": rtlsim.TESTBENCH,
        "cases": len(rows), "passed": len(rows) - len(failed), "failed": failed,
        "total_cycles": sum(int(r.get("cycles") or 0) for r in rows.values()),
        "total_results_compared": sum(int(r.get("results") or 0) for r in rows.values()),
        "total_mismatches": sum(max(0, int(r.get("mismatches") or 0)) for r in rows.values()),
        "wall_seconds": round(time.time() - start, 1),
        "ops": {rel: rows[rel] for rel in sorted(rows)},
    }
    if args.summary:
        path = Path(args.summary)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(summary, indent=1) + "\n", encoding="utf-8")
    print("%d of %d cases pass, %d cycles, %d results compared, %d mismatches, "
          "RTL matches pinned source: %s"
          % (summary["passed"], summary["cases"], summary["total_cycles"],
             summary["total_results_compared"], summary["total_mismatches"],
             summary["rtl"]["source_matches_provenance"]))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
