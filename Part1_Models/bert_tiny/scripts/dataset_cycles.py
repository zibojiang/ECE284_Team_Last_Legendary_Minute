"""Exact program length of every sentence of an evaluation set.

    python Part1_Models/bert_tiny/scripts/dataset_cycles.py --task sst2 --jobs 4 --model_sentences 40

For each sentence the 22 primitive calls are captured from the integer model
and the length of their control programs is computed with
schedule.count_cycles (which equals the length of the generated program, see
tests/test_schedule.py) using the real bias-tap counts of that sentence.
With --model_sentences N, a seeded random subset of N sentences is also
executed on the functional model of the core (nlpmap/coremodel.py) and every
result is compared with the integer reference.
Output: Part1_Models/bert_tiny/results/dataset_cycles_<task>.json
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from multiprocessing import Pool
from pathlib import Path
from typing import Any, Dict, List

os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("HF_DATASETS_OFFLINE", "1")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np  # noqa: E402

REPO = Path(__file__).resolve().parents[3]
FINAL = {"sst2": ("Part1_Models/bert_tiny/results/sst2_final.json", "val"),
         "ag_news": ("Part1_Models/bert_tiny/results/ag_news_final.json", "test")}
_STATE: Dict[str, Any] = {}


def _init(task_name: str, checkpoint: str, split_name: str) -> None:
    import torch
    from nlpmap import data as D, model as M
    torch.set_num_threads(1)
    _STATE["model"] = M.load_checkpoint(checkpoint, device="cpu")
    _STATE["split"] = getattr(D.load_task(task_name, max_length=64), split_name)


def _one(job: Any) -> Dict[str, Any]:
    from nlpmap import coremodel as C, hwio, primitive as P, schedule as S
    index, run_model = job
    ids = _STATE["split"].sentence(index)
    _, records = _STATE["model"].capture(ids)
    row: Dict[str, Any] = {"index": index, "tokens": int(ids.shape[1]), "ops": {}}
    for r in records:
        x, w, c = r["x_codes"], r["w_codes"], r["const"]
        taps = hwio.bias_tap_counts(c)
        op = {"cycles": S.count_cycles(x.shape[0], x.shape[1], w.shape[0], taps, r["relu"]),
              "kind": r["kind"], "max_taps": max(taps),
              "useful_macs": P.mac_count(x.shape[0], x.shape[1], w.shape[0]),
              "array_macs": x.shape[0] * P.pad_to_lanes(x.shape[1]) * P.pad_to_lanes(w.shape[0])}
        if run_model:
            y = C.run_call(x, w, c, r["relu"])
            op["values"] = int(y.size)
            op["mismatches"] = int((y != r["y_int"]).sum())
        row["ops"][r["name"]] = op
    return row


def main() -> int:
    from nlpmap import part5
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--task", required=True, choices=sorted(FINAL))
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--limit", type=int, default=0, help="only the first N sentences")
    parser.add_argument("--model_sentences", type=int, default=0)
    parser.add_argument("--seed", type=int, default=20261202)
    parser.add_argument("--out", default="")
    args = parser.parse_args()

    final_path, split_name = FINAL[args.task]
    checkpoint = json.loads((REPO / final_path).read_text(encoding="utf-8"))["final_model"]["checkpoint"]
    from nlpmap.paths import checkpoint_path
    checkpoint = str(checkpoint_path(checkpoint))
    _init(args.task, checkpoint, split_name)
    n = len(_STATE["split"].lengths)
    n = min(n, args.limit) if args.limit else n
    chosen = set(np.random.default_rng(args.seed).choice(
        n, size=min(args.model_sentences, n), replace=False).tolist())
    jobs = [(i, i in chosen) for i in range(n)]
    start = time.time()
    with Pool(args.jobs, initializer=_init, initargs=(args.task, checkpoint, split_name)) as pool:
        rows = pool.map(_one, jobs, chunksize=8)
    cycles = np.array([sum(op["cycles"] for op in r["ops"].values()) for r in rows])
    tokens = np.array([r["tokens"] for r in rows])
    array_macs = np.array([sum(op["array_macs"] for op in r["ops"].values()) for r in rows])
    useful = np.array([sum(op["useful_macs"] for op in r["ops"].values()) for r in rows])
    kinds: Dict[str, float] = {}
    names: Dict[str, float] = {}
    for r in rows:
        for name, op in r["ops"].items():
            group = "head" if name in ("pooler", "classifier") else (
                name.split(".")[-1] if op["kind"] == "linear" else op["kind"])
            kinds[group] = kinds.get(group, 0.0) + op["cycles"] / len(rows)
            names[name] = names.get(name, 0.0) + op["cycles"] / len(rows)
    by_length = {}
    for t in sorted(set(tokens.tolist())):
        sel = cycles[tokens == t]
        by_length[str(t)] = {"sentences": int(sel.size), "mean_cycles": float(sel.mean()),
                             "min_cycles": int(sel.min()), "max_cycles": int(sel.max())}
    checked = [(r["index"], op) for r in rows for op in r["ops"].values() if "values" in op]
    mean_cycles = float(cycles.mean())
    out = {
        "task": args.task, "split": split_name, "sentences": int(len(rows)),
        "checkpoint": Path(checkpoint).relative_to(REPO).as_posix(),
        "platform": part5.summary(),
        "tokens": {"mean": float(tokens.mean()), "median": float(np.median(tokens)),
                   "min": int(tokens.min()), "max": int(tokens.max())},
        "cycles": {"mean": mean_cycles, "median": float(np.median(cycles)),
                   "min": int(cycles.min()), "max": int(cycles.max()),
                   "p95": float(np.percentile(cycles, 95)), "total": int(cycles.sum())},
        "latency_ms_at_fmax": {"mean": part5.latency_ms(mean_cycles),
                               "median": part5.latency_ms(float(np.median(cycles))),
                               "max": part5.latency_ms(int(cycles.max()))},
        "latency_ms_at_50mhz": {"mean": part5.latency_ms(mean_cycles, 50.0),
                                "max": part5.latency_ms(int(cycles.max()), 50.0)},
        "energy_mj_at_50mhz": {"mean": part5.energy_mj(mean_cycles),
                               "max": part5.energy_mj(int(cycles.max()))},
        "sentences_per_second_at_fmax": part5.FMAX_MHZ * 1e6 / mean_cycles,
        "array_macs_per_cycle": float(array_macs.sum() / cycles.sum()),
        "useful_macs_per_cycle": float(useful.sum() / cycles.sum()),
        "share_of_peak": float(array_macs.sum() / cycles.sum() / part5.PEAK_MACS_PER_CYCLE),
        "mean_cycles_by_group": {k: kinds[k] for k in sorted(kinds, key=kinds.get, reverse=True)},
        "mean_cycles_by_op": names,
        "ops_with_two_or_more_bias_taps": int(sum(op["max_taps"] >= 2 for r in rows
                                                  for op in r["ops"].values())),
        "by_length": by_length,
        "functional_model": {
            "sentences": sorted(chosen), "ops": len(checked),
            "values_compared": int(sum(op["values"] for _, op in checked)),
            "mismatches": int(sum(op["mismatches"] for _, op in checked))},
        "wall_seconds": round(time.time() - start, 1),
    }
    path = Path(args.out) if args.out else REPO / ("Part1_Models/bert_tiny/results/dataset_cycles_%s.json" % args.task)
    path.write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({k: out[k] for k in ("sentences", "tokens", "cycles", "latency_ms_at_fmax",
                                           "energy_mj_at_50mhz", "share_of_peak",
                                           "functional_model", "wall_seconds")}, indent=1))
    return 1 if out["functional_model"]["mismatches"] else 0


if __name__ == "__main__":
    sys.exit(main())
