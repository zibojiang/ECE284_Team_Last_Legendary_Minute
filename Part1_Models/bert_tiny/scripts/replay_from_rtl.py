"""Closed-loop replay: logits and prediction computed from the RTL op results.

Run from the repository root:

    python -B Part1_Models/bert_tiny/scripts/replay_from_rtl.py --task sst2 \
        --cases Part1_Models/bert_tiny/work/cases --sim Part1_Models/bert_tiny/work/sim

For a case directory <cases>/<task>/s<index>/<op> the RTL runner writes
<sim>/<task>/s<index>/<op>/actual.txt in the layout of psum.txt. For every
exported sentence the integer forward is run again with the result of each of
the 22 ops REPLACED by its actual.txt, so the input of every op is computed
from the RTL results of the ops before it (not read from input.txt). The
logits must equal the stored integer-model logits exactly.

The exit code is 0 only if every sentence has 22 replaced ops, identical logits
and an identical prediction, every actual.txt equals psum.txt and every
replayed op input equals the stored input.txt.
"""

import argparse
import os
import sys
from pathlib import Path

os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("HF_DATASETS_OFFLINE", "1")
NLP = Path(__file__).resolve().parents[1]
REPO = NLP.parents[1]
sys.path.insert(0, str(NLP))

from nlpmap import export as E  # noqa: E402
from nlpmap import model as M  # noqa: E402
from nlpmap.paths import checkpoint_path  # noqa: E402


def sentence_passes(report) -> bool:
    return bool(report.get("ok") and report["ops_actual_equal_psum"] == E.N_OPS
                and report["ops_input_equal_stored"] == E.N_OPS)


def run(task: str, cases: str, sim: str, out: str = "", checkpoint: str = "") -> int:
    sentences = E.list_sentences(cases, task)
    if not sentences:
        print("no exported sentences below %s/%s" % (cases, task))
        return 2
    model = None
    reports = []
    for directory in sentences:
        manifest = E.read_json(directory / "sentence.json")
        if model is None:
            model = M.load_checkpoint(checkpoint_path(checkpoint or manifest["checkpoint"]), device="cpu")
        report = E.replay_sentence(model, directory, Path(sim) / task / directory.name)
        report["passed"] = sentence_passes(report)
        reports.append(report)
        if "error" in report:
            print("%s  ERROR %s" % (directory.name, report["error"]))
            continue
        print("%s  T=%2d  replaced=%d  actual==psum %d/22  input==stored %d/22  "
              "max|dlogit|=%r  rtl=%d  int=%d  label=%d  %s"
              % (directory.name, report["T"], report["ops_replaced"],
                 report["ops_actual_equal_psum"], report["ops_input_equal_stored"],
                 report["max_abs_logit_diff"], report["prediction_rtl"],
                 report["prediction_int"], report["label"],
                 "PASS" if report["passed"] else "FAIL"))
    passed = all(r["passed"] for r in reports)
    summary = {
        "task": task, "cases": str(cases), "sim": str(sim),
        "sentences": len(reports),
        "sentences_passed": sum(r["passed"] for r in reports),
        "all_logits_identical": all(r.get("max_abs_logit_diff") == 0.0 for r in reports),
        "all_predictions_identical": all(r.get("prediction_rtl") == r["prediction_int"]
                                         for r in reports),
        "all_ops_replaced": all(r["ops_replaced"] == E.N_OPS for r in reports),
        "passed": passed,
        "reports": reports,
    }
    if out:
        E.write_json(out, summary)
        print("wrote", out)
    print("REPLAY %s: %d/%d sentences" % ("PASS" if passed else "FAIL",
                                          summary["sentences_passed"], len(reports)))
    return 0 if passed else 1


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--task", required=True, choices=sorted(E.EVAL_SPLIT))
    parser.add_argument("--cases", default=str(NLP / "work" / "cases"))
    parser.add_argument("--sim", required=True, help="mirror tree written by the RTL runner")
    parser.add_argument("--out", default="", help="default: results/replay_<task>.json")
    parser.add_argument("--checkpoint", default="", help="default: the one in sentence.json")
    args = parser.parse_args(argv)
    out = args.out or str(NLP / "results" / ("replay_%s.json" % args.task))
    return run(args.task, args.cases, args.sim, out, args.checkpoint)


if __name__ == "__main__":
    sys.exit(main())
