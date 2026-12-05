"""Compare the functional model of the core with the RTL, word by word.

    python Part1_Models/bert_tiny/scripts/crosscheck_model_rtl.py --cases Part1_Models/bert_tiny/work/cases \
        --sim Part1_Models/bert_tiny/work/sim/real --jobs 24

For every op case that scripts/run_rtl.py simulated, the control program is
built again, executed on nlpmap/coremodel.py, and the words the model captures
are compared with the words the RTL simulation wrote to capture.hex. The model
may only be used for wider coverage if this comparison has no mismatch.
Output: Part1_Models/bert_tiny/results/model_vs_rtl.json
"""

from __future__ import annotations

import argparse
import json
import sys
from multiprocessing import Pool
from pathlib import Path
from typing import Any, Dict

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np  # noqa: E402

from nlpmap import coremodel as C  # noqa: E402
from nlpmap import hwio  # noqa: E402
from nlpmap import primitive as P  # noqa: E402
from nlpmap import rtlsim  # noqa: E402
from nlpmap import schedule as S  # noqa: E402


def _one(job: Any) -> Dict[str, Any]:
    rel, case_dir, sim_dir = job
    row: Dict[str, Any] = {"op": rel, "words": 0, "word_mismatches": -1, "note": ""}
    capture = Path(sim_dir) / "capture.hex"
    result = Path(sim_dir) / "result.json"
    if not capture.exists() or not result.exists():
        row["note"] = "no RTL result"
        return row
    stored = json.loads(result.read_text(encoding="utf-8"))
    case = P.read_case(case_dir)
    program = S.build_program(case.x, case.w, case.c, case.relu)
    if stored.get("fingerprint", {}).get("program") != rtlsim.program_digest(program):
        row["note"] = "the RTL result belongs to a different program"
        return row
    rtl_words, bad = hwio.read_capture_file(capture)
    model_words = C.run_program(program)
    row["words"] = int(model_words.shape[0])
    if bad or rtl_words.shape != model_words.shape:
        row["note"] = "capture file is incomplete or contains X"
        return row
    row["word_mismatches"] = int((rtl_words != model_words).any(axis=1).sum())
    return row


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--cases", required=True)
    parser.add_argument("--sim", required=True)
    parser.add_argument("--jobs", type=int, default=8)
    parser.add_argument("--out", default=str(rtlsim.REPO / "Part1_Models/bert_tiny/results/model_vs_rtl.json"))
    args = parser.parse_args()
    cases_root, sim_root = Path(args.cases).resolve(), Path(args.sim).resolve()
    jobs = []
    for case_dir in P.list_cases(cases_root):
        rel = case_dir.relative_to(cases_root).as_posix()
        jobs.append((rel, str(case_dir), str(sim_root / rel)))
    with Pool(args.jobs) as pool:
        rows = pool.map(_one, jobs, chunksize=1)
    compared = [r for r in rows if r["word_mismatches"] >= 0]
    out = {
        "ops": len(rows), "ops_compared": len(compared),
        "words_compared": int(sum(r["words"] for r in compared)),
        "values_compared": int(sum(r["words"] for r in compared)) * P.LANES,
        "ops_with_mismatch": int(sum(r["word_mismatches"] > 0 for r in compared)),
        "word_mismatches": int(sum(r["word_mismatches"] for r in compared)),
        "not_compared": [{"op": r["op"], "note": r["note"]} for r in rows if r["word_mismatches"] < 0],
    }
    Path(args.out).write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(out, indent=1))
    ok = out["ops_compared"] == out["ops"] and out["word_mismatches"] == 0
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
