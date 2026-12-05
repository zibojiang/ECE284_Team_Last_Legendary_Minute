"""FP32 fine-tuning and W4A4 quantization-aware training of BERT-tiny.

Run from the repository root, for example

    python -B Part1_Models/bert_tiny/scripts/train.py --config Part1_Models/bert_tiny/configs/sst2_e1_fp32_relu.json
    python -B Part1_Models/bert_tiny/scripts/train.py --task sst2 --groups all \
        --init Part1_Models/bert_tiny/work/runs/sst2_e1_fp32_relu/best.pt \
        --teacher Part1_Models/bert_tiny/work/runs/sst2_e1_fp32_relu/best.pt --kd_logit 1.0 \
        --epochs 8 --out Part1_Models/bert_tiny/work/runs/my_run

Values of a --config JSON file replace the defaults; command-line options
replace both. The run directory receives config.json, metrics.json (one row
per epoch), train.log, best.pt (best validation accuracy in fake mode),
last.pt and final.json (both forward modes on the full evaluation splits).
"""

import argparse
import json
import os
import sys
from pathlib import Path

os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("HF_DATASETS_OFFLINE", "1")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from nlpmap import train_lib as T  # noqa: E402


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--config", default="", help="JSON file with option values")
    for key, default in T.DEFAULTS.items():
        kind = type(default)
        parser.add_argument("--" + key, type=kind, default=None,
                            help="default: %r" % (default,))
    args = parser.parse_args(argv)
    cfg = dict(T.DEFAULTS)
    if args.config:
        with open(args.config, "r", encoding="utf-8") as handle:
            loaded = json.load(handle)
        unknown = sorted(set(loaded) - set(cfg) - {"comment"})
        if unknown:
            parser.error("unknown keys in %s: %s" % (args.config, unknown))
        loaded.pop("comment", None)
        cfg.update(loaded)
    for key in T.DEFAULTS:
        value = getattr(args, key)
        if value is not None:
            cfg[key] = value
    if not cfg["out"]:
        parser.error("--out (or \"out\" in the config file) is required")
    return cfg


def main(argv=None) -> int:
    cfg = parse_args(argv)
    out = Path(cfg["out"])
    out.mkdir(parents=True, exist_ok=True)
    log_file = open(out / "train.log", "w", encoding="utf-8", newline="\n")

    def log(message: str) -> None:
        print(message, flush=True)
        log_file.write(message + "\n")
        log_file.flush()

    log("run %s" % out.as_posix())
    log("options %s" % json.dumps(cfg, sort_keys=True))
    final = T.train_run(cfg, log)
    for name in ("val", "test"):
        if name in final:
            r = final[name]
            log("final %s (best epoch %d): fake %.4f int %.4f, %d of %d predictions differ"
                % (name, final["best_epoch"], r["acc_fake"], r["acc_int"], r["pred_diff"], r["n"]))
    if final["op_error"]:
        e = final["op_error"]["float32"]
        log("op error (float32, %d sentences): max |scale * y_int - float_ref| = %.3e (target %.0e)"
            % (e["sentences"], e["max_abs_error"], e["target"]))
        if "float64_diagnostic" in final["op_error"]:
            log("op error (float64 diagnostic): %.3e"
                % final["op_error"]["float64_diagnostic"]["max_abs_error"])
    log("wall time %.1f s" % final["wall_seconds"])
    log_file.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
