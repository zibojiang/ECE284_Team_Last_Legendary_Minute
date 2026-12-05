"""Re-evaluate a checkpoint in fake mode and in integer mode.

Run from the repository root:

    python -B Part1_Models/bert_tiny/scripts/evaluate.py --checkpoint Part1_Models/bert_tiny/work/runs/<run>/best.pt

Reports, for every labelled evaluation split of the task, the accuracy of both
forward modes and the number of sentences on which their predictions differ;
the learned step sizes; and, per op, the maximum of |scale * y_int - float_ref|
over single unpadded sentences on the CPU (with a float64 diagnostic if the
1e-5 target is missed in float32). Every captured op is also checked against
nlpmap.primitive (code ranges and y_int).
"""

import argparse
import json
import os
import sys
import time
from pathlib import Path

os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("HF_DATASETS_OFFLINE", "1")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import torch  # noqa: E402

from nlpmap import data as D  # noqa: E402
from nlpmap import model as M  # noqa: E402
from nlpmap import train_lib as T  # noqa: E402


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--checkpoint", required=True)
    parser.add_argument("--task", default="", help="default: the task stored in the checkpoint")
    parser.add_argument("--max_length", type=int, default=0,
                        help="default: the value stored in the checkpoint")
    parser.add_argument("--op_error_sentences", type=int, default=100,
                        help="validation sentences of the op-by-op check (0 = all)")
    parser.add_argument("--batch_size", type=int, default=256)
    parser.add_argument("--device", default="cuda")
    parser.add_argument("--out", default="", help="optional JSON file for the result")
    args = parser.parse_args(argv)

    started = time.time()
    meta = M.checkpoint_meta(args.checkpoint)["meta"]
    task_name = args.task or meta.get("task", "sst2")
    max_length = args.max_length or int(meta.get("max_length", D.DEFAULT_MAX_LENGTH))
    device = torch.device(args.device if torch.cuda.is_available() else "cpu")
    task = D.load_task(task_name, max_length)
    model = M.load_checkpoint(args.checkpoint, device)
    sentences = args.op_error_sentences or len(task.val)
    result = T.full_evaluation(model, task, device, sentences, args.batch_size)
    result["checkpoint"] = Path(args.checkpoint).as_posix()
    result["model"] = model.cfg.to_dict()
    result["max_length"] = max_length
    result["wall_seconds"] = time.time() - started

    for name in ("val", "test"):
        if name in result:
            r = result[name]
            print("%s: fake %.4f (%d/%d)  int %.4f (%d/%d)  predictions that differ: %d"
                  % (name, r["acc_fake"], r["correct_fake"], r["n"], r["acc_int"],
                     r["correct_int"], r["n"], r["pred_diff"]))
    for key, report in result["op_error"].items():
        print("op error %s: %d sentences, %d primitive cases checked, max %.3e (target %.0e)"
              % (key, report["sentences"], report["primitive_cases_checked"],
                 report["max_abs_error"], report["target"]))
        for name, value in report["per_op_max_abs_error"].items():
            print("    %-22s %.3e" % (name, value))
    if args.out:
        T.write_json(args.out, result)
        print("wrote %s" % args.out)
    else:
        print(json.dumps({"step_sizes": result["step_sizes"]}, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
