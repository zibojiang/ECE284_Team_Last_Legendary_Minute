"""Export real sentences as primitive op cases for the RTL simulation.

Run from the repository root:

    python -B Part1_Models/bert_tiny/scripts/export_cases.py --task sst2
    python -B Part1_Models/bert_tiny/scripts/export_cases.py --task ag_news --find_two_tap

Writes Part1_Models/bert_tiny/work/cases/<task>/s<index>/ (22 case directories and
sentence.json per sentence, see nlpmap/export.py) and the small summary
Part1_Models/bert_tiny/results/export_<task>.json. The sentence directories it writes are
removed first, so a second run gives the same tree. Every case is read back
with primitive.read_case, which re-checks psum.txt against the reference.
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

from nlpmap import data as D  # noqa: E402
from nlpmap import export as E  # noqa: E402
from nlpmap import model as M  # noqa: E402

SUMMARY_OP_KEYS = ("name", "kind", "T", "d_in", "d_out", "relu", "useful_macs",
                   "max_abs_const", "bias_taps_max", "bias_taps_total", "max_abs_y")


def summary_row(manifest):
    row = {key: manifest[key] for key in ("index", "selection", "T", "label", "prediction_int",
                                          "prediction_fake", "logits_int", "text",
                                          "total_useful_macs")}
    row["ops"] = [{key: op[key] for key in SUMMARY_OP_KEYS} for op in manifest["ops"]]
    return row


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--task", required=True, choices=sorted(E.EVAL_SPLIT))
    parser.add_argument("--out", default=str(NLP / "work" / "cases"))
    parser.add_argument("--checkpoint", default="", help="default: the final model of the task")
    parser.add_argument("--summary", default="", help="default: results/export_<task>.json")
    parser.add_argument("--find_two_tap", action="store_true",
                        help="also look for a sentence whose L0.h0.attn_scores needs two bias taps")
    args = parser.parse_args(argv)

    checkpoint = args.checkpoint or E.FINAL_CHECKPOINT[args.task]
    model = M.load_checkpoint(REPO / checkpoint, device="cpu")
    task = D.load_task(args.task, max_length=64)
    split = E.EVAL_SPLIT[args.task]
    texts = D.raw_texts(args.task, split)

    picks = E.select_sentences(model, task)
    two_tap = None
    if args.find_two_tap:
        two_tap = E.find_two_tap_sentence(model, task)
        if two_tap["index"] is not None and two_tap["index"] not in [p["index"] for p in picks]:
            picks.append({"index": two_tap["index"],
                          "rule": "lowest index whose %s needs two bias taps" % two_tap["op"]})

    rows = []
    for pick in picks:
        manifest = E.export_sentence(model, task, pick["index"], args.out,
                                     text=texts[pick["index"]], checkpoint=checkpoint,
                                     selection=pick["rule"])
        count = E.verify_sentence(args.out, args.task, pick["index"])
        rows.append(summary_row(manifest))
        print("s%04d  T=%2d  label=%d  int=%d  fake=%d  cases=%d  useful MACs=%d  (%s)"
              % (manifest["index"], manifest["T"], manifest["label"], manifest["prediction_int"],
                 manifest["prediction_fake"], count, manifest["total_useful_macs"], pick["rule"]))

    summary = {"task": args.task, "split": split, "checkpoint": checkpoint,
               "cases_per_sentence": E.N_OPS, "selection_rule": E.select_sentences.__doc__,
               "two_tap_search": two_tap, "sentences": rows}
    target = args.summary or str(NLP / "results" / ("export_%s.json" % args.task))
    E.write_json(target, summary)
    print("wrote", target)
    return 0


if __name__ == "__main__":
    sys.exit(main())
