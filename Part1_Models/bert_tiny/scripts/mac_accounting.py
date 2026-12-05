"""MAC accounting of the W4A4 BERT-tiny on the 8x8 array.

Run from the repository root (after export_cases.py for both tasks):

    python -B Part1_Models/bert_tiny/scripts/mac_accounting.py

Writes Part1_Models/bert_tiny/results/mac_coverage.json:

* useful MACs (primitive.mac_count on the real dims) and array MACs
  (T * 8K * 8M with (K, M) = primitive.tile_counts, i.e. after padding both
  dims to 8 lanes) per op and per op kind, as a function of the token count T;
* their averages over the real length distributions (SST-2 dev, AG News test);
* the list of the model's matrix multiplications against the 22 op names, with
  a runtime audit of an integer forward (every matmul call is inside
  quant.int_matmul, i.e. is one of the ops);
* the host-side elementwise work that is NOT on the array, as element counts
  (these are not MACs);
* a cross-check of the formulas against the exported op cases.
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

import numpy as np  # noqa: E402
import torch  # noqa: E402

from nlpmap import data as D  # noqa: E402
from nlpmap import export as E  # noqa: E402
from nlpmap import model as M  # noqa: E402
from nlpmap import primitive as P  # noqa: E402
from nlpmap import quant as Q  # noqa: E402

KINDS = ("linear", "attn_scores", "attn_context", "head")
T_POINTS = (8, 16, 24, 32, 48, 64)
N_CLASSES = {"sst2": 2, "ag_news": 4}


def op_dims(cfg: M.ModelConfig, t: int):
    """(name, kind, positions, d_in, d_out) of the 22 ops for a T-token sentence."""
    h, inter, dh = cfg.hidden, cfg.intermediate, cfg.hidden // cfg.n_heads
    ops = []
    for layer in range(cfg.n_layers):
        pre = "L%d." % layer
        ops += [(pre + n, "linear", t, h, h) for n in ("q_proj", "k_proj", "v_proj")]
        ops += [("%sh%d.attn_scores" % (pre, i), "attn_scores", t, dh, t)
                for i in range(cfg.n_heads)]
        ops += [("%sh%d.attn_context" % (pre, i), "attn_context", t, t, dh)
                for i in range(cfg.n_heads)]
        ops += [(pre + "o_proj", "linear", t, h, h), (pre + "ffn1", "linear", t, h, inter),
                (pre + "ffn2", "linear", t, inter, h)]
    ops += [("pooler", "head", 1, h, h), ("classifier", "head", 1, h, cfg.n_classes)]
    return ops


def array_macs(positions: int, d_in: int, d_out: int) -> int:
    k, m = P.tile_counts(d_in, d_out)
    return positions * (P.LANES * k) * (P.LANES * m)


def macs_by_kind(cfg: M.ModelConfig, t: int):
    """{"useful": {kind: MACs, "total": ...}, "array": {...}} for one sentence."""
    out = {"useful": dict.fromkeys(KINDS, 0), "array": dict.fromkeys(KINDS, 0)}
    for _, kind, positions, d_in, d_out in op_dims(cfg, t):
        out["useful"][kind] += P.mac_count(positions, d_in, d_out)
        out["array"][kind] += array_macs(positions, d_in, d_out)
    for group in out.values():
        group["total"] = sum(group[kind] for kind in KINDS)
    return out


def host_elements(cfg: M.ModelConfig, t: int):
    """Elementwise host-side work of one sentence (element counts, NOT MACs)."""
    h, inter, heads, layers = cfg.hidden, cfg.intermediate, cfg.n_heads, cfg.n_layers
    dh = h // heads
    out_elements = sum(positions * d_out for _, _, positions, _, d_out in op_dims(cfg, t))
    quantized = layers * (t * h           # act_in: layer input, shared by q/k/v_proj
                          + 3 * t * h     # Q codes (inputs), K and V codes (dynamic weights)
                          + heads * t * t  # attention probabilities
                          + t * h         # context -> o_proj
                          + t * h         # ffn1 input
                          + t * inter)    # ffn2 input
    quantized += 2 * h                    # pooler input, classifier input
    return {
        "embedding_adds": 2 * t * h,
        "layernorm_elements": (1 + 2 * layers) * t * h,
        "softmax_elements": layers * heads * t * t,
        "residual_adds": 2 * layers * t * h,
        "requant_output_scalings": out_elements,
        "requant_input_roundings": quantized,
        "attn_score_const_adds": layers * heads * t * dh,
        "tanh_elements": h,
    }


def shares(group):
    return {kind: group[kind] / group["total"] for kind in KINDS}


def point(cfg: M.ModelConfig, t: int):
    macs = macs_by_kind(cfg, t)
    host = host_elements(cfg, t)
    return {"T": t, "useful_macs": macs["useful"], "array_macs": macs["array"],
            "useful_share": shares(macs["useful"]), "array_share": shares(macs["array"]),
            "array_utilization": macs["useful"]["total"] / macs["array"]["total"],
            "host_elements_not_macs": host,
            "host_elements_total": sum(host.values())}


def average(cfg: M.ModelConfig, lengths):
    """Mean per-sentence counts over a list of token counts."""
    lengths = [int(v) for v in lengths]
    table = {t: point(cfg, t) for t in sorted(set(lengths))}
    out = {"sentences": len(lengths), "mean_T": float(np.mean(lengths)),
           "min_T": min(lengths), "max_T": max(lengths)}
    for key in ("useful_macs", "array_macs"):
        out["mean_" + key] = {k: float(np.mean([table[t][key][k] for t in lengths]))
                              for k in KINDS + ("total",)}
        out[key.replace("macs", "share")] = shares(out["mean_" + key])
    out["array_utilization"] = out["mean_useful_macs"]["total"] / out["mean_array_macs"]["total"]
    out["mean_host_elements_not_macs"] = {
        k: float(np.mean([table[t]["host_elements_not_macs"][k] for t in lengths]))
        for k in table[lengths[0]]["host_elements_not_macs"]}
    out["mean_host_elements_total"] = sum(out["mean_host_elements_not_macs"].values())
    return out


@torch.no_grad()
def audit_matmuls(model: M.QBertTiny, input_ids: torch.Tensor):
    """Count the matrix products of an integer forward at run time.

    torch.matmul and F.linear are wrapped; a call is "on the array" when it
    happens inside quant.int_matmul (one primitive op per head and call).
    """
    state = {"inside": 0, "outside_calls": 0, "int_calls": 0, "int_ops": 0, "int_macs": 0}
    real_matmul, real_linear, real_int = torch.matmul, M.F.linear, Q.int_matmul

    def matmul(*args, **kwargs):
        state["outside_calls"] += 0 if state["inside"] else 1
        return real_matmul(*args, **kwargs)

    def linear(*args, **kwargs):
        state["outside_calls"] += 1
        return real_linear(*args, **kwargs)

    def int_matmul(x_codes, w_codes, const=None, relu=False):
        batch = int(np.prod(x_codes.shape[:-2]))
        state["int_calls"] += 1
        state["int_ops"] += batch
        state["int_macs"] += batch * P.mac_count(x_codes.shape[-2], x_codes.shape[-1],
                                                 w_codes.shape[-2])
        state["inside"] += 1
        try:
            return real_int(x_codes, w_codes, const, relu)
        finally:
            state["inside"] -= 1

    torch.matmul, M.F.linear, Q.int_matmul = matmul, linear, int_matmul
    try:
        model(input_ids, None, mode="int")
    finally:
        torch.matmul, M.F.linear, Q.int_matmul = real_matmul, real_linear, real_int
    del state["inside"]
    return state


def cross_check(cfg: M.ModelConfig, cases_root: Path, task: str):
    """Formula against the exported op cases of every sentence of a task."""
    rows = []
    for directory in E.list_sentences(cases_root, task):
        manifest = E.read_json(directory / "sentence.json")
        headers = [E.read_json(c / "op.json") for c in P.list_cases(directory)]
        dims = [(h["name"], h["positions"], h["d_in"], h["d_out"]) for h in headers]
        formula = [(n, p, i, o) for n, _, p, i, o in op_dims(cfg, manifest["T"])]
        cases_useful = sum(P.mac_count(p, i, o) for _, p, i, o in dims)
        cases_array = sum(array_macs(p, i, o) for _, p, i, o in dims)
        macs = macs_by_kind(cfg, manifest["T"])
        rows.append({"index": manifest["index"], "T": manifest["T"], "cases": len(dims),
                     "useful_macs_cases": cases_useful,
                     "useful_macs_formula": macs["useful"]["total"],
                     "array_macs_cases": cases_array,
                     "array_macs_formula": macs["array"]["total"],
                     "match": bool(dims == formula and cases_useful == macs["useful"]["total"]
                                   and cases_array == macs["array"]["total"]
                                   and cases_useful == manifest["total_useful_macs"])})
    return rows


def task_report(task_name: str, cases_root: Path):
    model = M.load_checkpoint(REPO / E.FINAL_CHECKPOINT[task_name], device="cpu")
    cfg = model.cfg
    task = D.load_task(task_name, max_length=64)
    split = task.val if E.EVAL_SPLIT[task_name] == "val" else task.test
    names = [op[0] for op in op_dims(cfg, 8)]
    check = cross_check(cfg, cases_root, task_name)
    sentences = E.list_sentences(cases_root, task_name)
    audit = None
    if sentences:
        manifest = E.read_json(sentences[0] / "sentence.json")
        audit = audit_matmuls(model, torch.tensor([manifest["input_ids"]], dtype=torch.long))
        audit["sentence"] = manifest["index"]
        audit["formula_useful_macs"] = macs_by_kind(cfg, manifest["T"])["useful"]["total"]
        audit["all_matmuls_are_array_ops"] = bool(
            audit["outside_calls"] == 0 and audit["int_ops"] == E.N_OPS
            and audit["int_macs"] == audit["formula_useful_macs"])
    return {
        "n_classes": cfg.n_classes,
        "split": E.EVAL_SPLIT[task_name],
        "op_names_match_model": names == model.op_names(),
        "ops_at_T8": [{"name": n, "kind": k, "T": p, "d_in": i, "d_out": o,
                       "useful_macs": P.mac_count(p, i, o), "array_macs": array_macs(p, i, o)}
                      for n, k, p, i, o in op_dims(cfg, 8)],
        "average_over_split": average(cfg, split.lengths.tolist()),
        "at_T": [point(cfg, t) for t in T_POINTS],
        "matmul_audit": audit,
        "exported_sentences_check": check,
        "exported_sentences_all_match": bool(check) and all(r["match"] for r in check),
    }


FORMULAS = {
    "symbols": "T tokens, H=128 hidden, I=512 intermediate, heads=2, dh=64, layers=2, "
               "C classes; pad(n) = n rounded up to a multiple of 8",
    "useful_linear": "layers * T * (4*H*H + 2*H*I)",
    "useful_attn_scores": "layers * heads * T * dh * T",
    "useful_attn_context": "layers * heads * T * T * dh",
    "useful_head": "H*H + H*C",
    "array_linear": "equal to useful (H and I are multiples of 8)",
    "array_attn_scores": "layers * heads * T * dh * pad(T)",
    "array_attn_context": "layers * heads * T * pad(T) * dh",
    "array_head": "H*H + H*pad(C)",
}

MATMUL_STATEMENT = (
    "The model has 22 matrix multiplications per sentence: per layer the six linear layers "
    "(q/k/v/o projections, ffn1, ffn2), one Q.K^T score product and one P.V context product "
    "per head (2 heads), and after the encoder the pooler and the classifier. They are "
    "exactly the 22 primitive ops, so 100 % of the matrix-multiply MACs run on the array. "
    "The embedding is a table lookup, not a matmul. Everything else (see "
    "host_elements_not_macs) is elementwise host-side work and is counted in elements, "
    "not in MACs.")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--cases", default=str(NLP / "work" / "cases"))
    parser.add_argument("--out", default=str(NLP / "results" / "mac_coverage.json"))
    args = parser.parse_args(argv)

    tasks = {name: task_report(name, Path(args.cases)) for name in ("sst2", "ag_news")}
    ok = True
    for name, rep in tasks.items():
        avg = rep["average_over_split"]
        audit = rep["matmul_audit"] or {}
        ok = ok and rep["op_names_match_model"] and rep["exported_sentences_all_match"] \
            and audit.get("all_matmuls_are_array_ops", False)
        print("%s: %d sentences, mean T %.2f, mean useful MACs %.0f, mean array MACs %.0f "
              "(utilization %.4f)" % (name, avg["sentences"], avg["mean_T"],
                                     avg["mean_useful_macs"]["total"],
                                     avg["mean_array_macs"]["total"], avg["array_utilization"]))
        print("  useful share: " + ", ".join("%s %.4f" % (k, avg["useful_share"][k])
                                             for k in KINDS))
        print("  host elements (not MACs) per sentence: %.0f" % avg["mean_host_elements_total"])
        print("  matmul audit: %s" % audit)
        for row in rep["exported_sentences_check"]:
            print("  s%04d T=%2d useful %d array %d %s"
                  % (row["index"], row["T"], row["useful_macs_cases"], row["array_macs_cases"],
                     "match" if row["match"] else "MISMATCH"))
    report = {
        "definitions": {
            "useful_macs": "primitive.mac_count(T, d_in, d_out), no padding",
            "array_macs": "T * 8K * 8M with (K, M) = primitive.tile_counts(d_in, d_out)",
            "kinds": "linear = the 12 encoder linear ops; attn_scores, attn_context = 4 ops "
                     "each; head = pooler + classifier",
            "host_elements_not_macs": "elementwise host-side operations per sentence; "
                                      "element counts, NOT MACs",
        },
        "formulas": FORMULAS,
        "matmul_coverage": {"share_of_matmul_macs_on_array": 1.0, "statement": MATMUL_STATEMENT},
        "all_checks_passed": bool(ok),
        "tasks": tasks,
    }
    E.write_json(args.out, report)
    print("wrote", args.out)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
