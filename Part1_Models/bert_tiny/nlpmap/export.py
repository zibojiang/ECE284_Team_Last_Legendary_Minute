"""Real sentences as primitive op cases, and the closed-loop replay of RTL results.

Export: one sentence gives 22 op cases (the capture order of model.capture):

    <root>/<task>/s<index:04d>/<order:02d>_<op name>/   op.json, input.txt, ...
    <root>/<task>/s<index:04d>/sentence.json            the manifest

Replay: the RTL runner mirrors the case tree and writes actual.txt (the layout
of psum.txt) next to each case. replay_sentence() runs the integer forward with
every op result replaced by its actual.txt, so each op input of the replayed run
is computed from the RTL results of the ops before it.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import numpy as np
import torch

from . import data as D
from . import model as M
from . import primitive as P

N_OPS = 22
EVAL_SPLIT = {"sst2": "val", "ag_news": "test"}
FINAL_CHECKPOINT = {
    "sst2": "Part1_Models/bert_tiny/work/runs/sst2_e4_w4a4_all/best.pt",
    "ag_news": "Part1_Models/bert_tiny/work/runs/ag_news_a2_w4a4_all/best.pt",
}


def sentence_dir(root: Any, task: str, index: int) -> Path:
    return Path(root) / task / ("s%04d" % index)


def case_dir_name(order: int, name: str) -> str:
    return "%02d_%s" % (order, name)


def write_json(path: Any, data: Any) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        json.dump(data, handle, indent=2)
        handle.write("\n")


def read_json(path: Any) -> Any:
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def bias_taps(const: np.ndarray) -> Tuple[int, int]:
    """(max, total) number of bias taps over the 8-wide output tiles of an op."""
    c = np.asarray(const, dtype=np.int64).reshape(-1)
    padded = np.zeros(P.pad_to_lanes(c.shape[0]), dtype=np.int64)
    padded[:c.shape[0]] = c
    taps = [int(P.decompose_const(padded[i:i + P.LANES]).shape[0])
            for i in range(0, padded.shape[0], P.LANES)]
    return max(taps), sum(taps)


def op_stats(record: Dict[str, Any]) -> Dict[str, Any]:
    """Dimensions and magnitudes of one captured op for the manifest."""
    t, d_in = record["x_codes"].shape
    d_out = record["w_codes"].shape[0]
    taps_max, taps_total = bias_taps(record["const"])
    return {
        "name": record["name"],
        "kind": record["kind"],
        "T": int(t),
        "d_in": int(d_in),
        "d_out": int(d_out),
        "relu": bool(record["relu"]),
        "useful_macs": P.mac_count(t, d_in, d_out),
        "max_abs_const": int(np.abs(record["const"]).max()),
        "bias_taps_max": taps_max,
        "bias_taps_total": taps_total,
        "max_abs_y": int(np.abs(record["y_int"]).max()),
    }


@torch.no_grad()
def predict(model: M.QBertTiny, input_ids: torch.Tensor, mode: str) -> int:
    return int(model(input_ids, None, mode=mode).argmax(dim=-1)[0])


def export_sentence(model: M.QBertTiny, task: D.TaskData, index: int, root: Any,
                    text: str = "", checkpoint: str = "",
                    selection: str = "") -> Dict[str, Any]:
    """Write the 22 op cases and the manifest of one sentence; returns the manifest.

    The sentence directory is removed first, so the export is idempotent.
    """
    split_name = EVAL_SPLIT[task.name]
    split = task.val if split_name == "val" else task.test
    input_ids = split.sentence(index)
    out = sentence_dir(root, task.name, index)
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)

    logits, records = model.capture(input_ids)
    if len(records) != N_OPS:
        raise RuntimeError("expected %d ops, captured %d" % (N_OPS, len(records)))
    ops = []
    for order, rec in enumerate(records):
        meta = {"scale": rec["scale"], "task": task.name, "split": split_name,
                "sentence": int(index), "order": order}
        case = P.make_case(rec["name"], rec["x_codes"], rec["w_codes"], rec["const"],
                           rec["relu"], y=rec["y_int"], kind=rec["kind"], meta=meta)
        name = case_dir_name(order, rec["name"])
        P.write_case(out / name, case)
        stats = op_stats(rec)
        stats.update({"order": order, "dir": name, "scale": rec["scale"]})
        ops.append(stats)

    values = [float(v) for v in logits[0].double().tolist()]
    manifest = {
        "task": task.name,
        "split": split_name,
        "index": int(index),
        "selection": selection,
        "text": text,
        "input_ids": [int(v) for v in input_ids[0].tolist()],
        "tokens": D.get_tokenizer().convert_ids_to_tokens(input_ids[0].tolist()),
        "T": int(input_ids.shape[1]),
        "label": int(split.labels[index]),
        "logits_int": values,
        "prediction_int": int(np.argmax(values)),
        "prediction_fake": predict(model, input_ids, "fake"),
        "checkpoint": checkpoint,
        "total_useful_macs": sum(op["useful_macs"] for op in ops),
        "ops": ops,
    }
    write_json(out / "sentence.json", manifest)
    return manifest


def verify_sentence(root: Any, task: str, index: int) -> int:
    """Re-read every case of a sentence (psum is re-checked); returns the case count."""
    cases = P.list_cases(sentence_dir(root, task, index))
    for case_dir in cases:
        P.read_case(case_dir)
    if len(cases) != N_OPS:
        raise RuntimeError("sentence %d of %s has %d cases, expected %d"
                           % (index, task, len(cases), N_OPS))
    return len(cases)


def list_sentences(root: Any, task: str) -> List[Path]:
    """Exported sentence directories of a task (those with sentence.json), sorted."""
    return sorted(p.parent for p in (Path(root) / task).glob("s*/sentence.json"))


def _nearest(lengths: np.ndarray, target: int) -> int:
    """Lowest index among the sentences whose token count is nearest to target."""
    return int(np.argmin(np.abs(lengths - target)))        # argmin takes the first minimum


def _first(lengths: np.ndarray, target: int) -> int:
    hits = np.nonzero(lengths == target)[0]
    if hits.size == 0:
        raise RuntimeError("no sentence with %d tokens" % target)
    return int(hits[0])


def select_sentences(model: M.QBertTiny, task: D.TaskData) -> List[Dict[str, Any]]:
    """Deterministic choice of the exported sentences: [{"index", "rule"}, ...].

    SST-2 (dev): the shortest and the longest sentence and those nearest to 8, 16,
    24 and 40 tokens; if only one class is predicted among them, the 16-token
    pick is replaced by the lowest-index sentence of the other predicted class
    with 14..18 tokens. AG News (test): the first 64-token sentence, the shortest
    sentence and the first 50-token sentence. Ties go to the lowest index.
    """
    split = task.val if EVAL_SPLIT[task.name] == "val" else task.test
    lengths = split.lengths.cpu().numpy()
    if task.name == "ag_news":
        return [
            {"index": _first(lengths, 64), "rule": "lowest index with exactly 64 tokens"},
            {"index": int(np.argmin(lengths)), "rule": "shortest sentence"},
            {"index": _first(lengths, 50), "rule": "lowest index with exactly 50 tokens"},
        ]
    picks = [{"index": int(np.argmin(lengths)), "rule": "shortest sentence"},
             {"index": int(np.argmax(lengths)), "rule": "longest sentence"}]
    for target in (8, 16, 24, 40):
        picks.append({"index": _nearest(lengths, target),
                      "rule": "token count nearest to %d" % target})
    classes = {predict(model, split.sentence(p["index"]), "int") for p in picks}
    if len(classes) < task.n_classes:
        for i in np.nonzero((lengths >= 14) & (lengths <= 18))[0]:
            if predict(model, split.sentence(int(i)), "int") not in classes:
                picks[3] = {"index": int(i), "rule": "lowest index with 14..18 tokens whose "
                            "predicted class was missing (replaces the 16-token pick)"}
                break
        else:
            raise RuntimeError("no 14..18-token sentence of the missing class")
    return picks


def find_two_tap_sentence(model: M.QBertTiny, task: D.TaskData,
                          op: str = "L0.h0.attn_scores") -> Dict[str, Any]:
    """Scan the evaluation split in index order for a sentence whose constants of
    `op` need two bias taps (max |const| > BIAS_TAP_LIMIT).

    Returns {"op", "index" (None if there is none), "scanned", "largest_abs_const",
    "largest_at"}; the scan stops at the first hit.
    """
    split = task.val if EVAL_SPLIT[task.name] == "val" else task.test
    out = {"op": op, "index": None, "scanned": 0, "largest_abs_const": 0, "largest_at": None}
    for i in range(len(split)):
        _, records = model.capture(split.sentence(i))
        peak = int(np.abs(next(r for r in records if r["name"] == op)["const"]).max())
        out["scanned"] = i + 1
        if peak > out["largest_abs_const"]:
            out["largest_abs_const"], out["largest_at"] = peak, i
        if peak > P.BIAS_TAP_LIMIT:
            out["index"] = i
            break
    return out


def read_actual(path: Any, positions: int, d_out: int) -> np.ndarray:
    """RTL result file (the psum.txt layout) as int64 [T, d_out]; ValueError if malformed."""
    path = Path(path)
    if not path.is_file():
        raise ValueError("missing %s" % path)
    try:
        with open(path, "r", encoding="ascii") as handle:
            values = [int(line) for line in handle.read().split()]
    except (UnicodeDecodeError, ValueError) as err:
        raise ValueError("malformed %s: %s" % (path, err))
    if len(values) != positions * d_out:
        raise ValueError("%s holds %d integers, expected %d x %d"
                         % (path, len(values), positions, d_out))
    return np.asarray(values, dtype=np.int64).reshape(positions, d_out)


@torch.no_grad()
def replay_sentence(model: M.QBertTiny, cases_dir: Any, sim_dir: Any) -> Dict[str, Any]:
    """Integer forward of one exported sentence with every op result taken from
    <sim_dir>/<case>/actual.txt. Returns the report of the sentence.

    The token ids come from the manifest; the op inputs come from the
    replaced upstream results and are compared with the stored input.txt.
    """
    cases_dir, sim_dir = Path(cases_dir), Path(sim_dir)
    manifest = read_json(cases_dir / "sentence.json")
    report = {"index": manifest["index"], "T": manifest["T"], "label": manifest["label"],
              "prediction_int": manifest["prediction_int"], "ops_expected": N_OPS}
    try:
        cases, actual = {}, {}
        for op in manifest["ops"]:
            case = P.read_case(cases_dir / op["dir"])
            cases[op["name"]] = case
            actual[op["name"]] = read_actual(sim_dir / op["dir"] / "actual.txt",
                                             case.positions, case.d_out)
    except (ValueError, OSError) as err:
        report.update({"ok": False, "error": str(err), "ops_replaced": 0})
        return report

    replaced: List[str] = []

    def override(name: str, y_int: torch.Tensor):
        if tuple(y_int.shape) != actual[name].shape:
            raise ValueError("op %s computes %s, the case holds %s"
                             % (name, tuple(y_int.shape), actual[name].shape))
        replaced.append(name)
        return actual[name]

    ids = torch.tensor([manifest["input_ids"]], dtype=torch.long)
    logits, records = model.capture(ids, override=override)
    ops = []
    for rec in records:
        case = cases[rec["name"]]
        ops.append({
            "name": rec["name"],
            "actual_equals_psum": bool(np.array_equal(actual[rec["name"]], case.y)),
            "mismatching_values": int((actual[rec["name"]] != case.y).sum()),
            "input_equals_stored": bool(np.array_equal(rec["x_codes"], case.x)),
            "weight_equals_stored": bool(np.array_equal(rec["w_codes"], case.w)
                                         and np.array_equal(rec["const"], case.c)),
        })
    values = [float(v) for v in logits[0].double().tolist()]
    diff = max(abs(a - b) for a, b in zip(values, manifest["logits_int"]))
    report.update({
        "ops_replaced": len(replaced),
        "ops_actual_equal_psum": sum(op["actual_equals_psum"] for op in ops),
        "ops_input_equal_stored": sum(op["input_equals_stored"] for op in ops),
        "ops_weight_equal_stored": sum(op["weight_equals_stored"] for op in ops),
        "logits_rtl": values,
        "logits_int": manifest["logits_int"],
        "max_abs_logit_diff": diff,
        "prediction_rtl": int(np.argmax(values)),
        "ops": ops,
    })
    report["ok"] = bool(report["ops_replaced"] == N_OPS and diff == 0.0
                        and report["prediction_rtl"] == manifest["prediction_int"]
                        and replaced == [op["name"] for op in manifest["ops"]])
    return report


def make_fake_mirror(cases_root: Any, sim_root: Any) -> int:
    """Copy every psum.txt below cases_root to actual.txt in the mirror tree (a
    stand-in for the RTL runner in tests); returns the number of files."""
    count = 0
    for case_dir in P.list_cases(cases_root):
        target = Path(sim_root) / case_dir.relative_to(cases_root)
        target.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(case_dir / "psum.txt", target / "actual.txt")
        count += 1
    return count
