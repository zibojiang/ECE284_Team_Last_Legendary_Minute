"""Independent re-derivation of the Part4 vectors (verify session 2026-11-03).

Does NOT import or call the vector generator (gen_template_vectors.py) or export_layer.py's math.
1. Pure-integer golden: decode the template text files (input.txt / weight.txt) as the TB does,
   recompute every raw psum (kij, nij), every accumulated output and the ReLU output with plain
   Python ints, and compare with psum_kij.txt / psum_acc.txt / psum.txt; check acc_address.txt and
   that the 2025-named files hold the same data lines.
2. PyTorch tie-back (only with --torch): load the Part1 checkpoint, run CIFAR-10 validation image
   <index>, capture the features.27 input and the features.30 (next layer) input with my own
   forward pre-hooks, quantize with my own round/clamp, require the codes to equal the decoded
   text files, then require max |relu(psum) * s_act * s_w - prehook| < 1e-5.
Usage (repo root):  F:/Anaconda/envs/pytorch/python.exe -B docs/verify/2026-11-03/scripts/golden_tieback.py --torch
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
VEC = ROOT / "Part4_Verification/vectors/course-template-best"
CKPT = ROOT / "Part1_VGGnet/artifacts/runs/vgg16_qat_w4a4_20261031_011045/best.pt"
PSUM_BW, COL, ROW = 16, 8, 8


def data_lines(path):
    out = []
    for raw in Path(path).read_text(encoding="ascii").splitlines():
        s = raw.strip()
        if s and not s.startswith("#"):
            out.append(s)
    return out


def s4(v):
    return v - 16 if v & 8 else v


def lanes(line, width, n, signed):
    v = int(line, 2)
    res = []
    for k in range(n):
        x = (v >> (width * k)) & ((1 << width) - 1)
        if signed and x >> (width - 1):
            x -= 1 << width
        res.append(x)
    return res


def golden(sample):
    d = VEC / sample / "v2026"
    act_l, wgt_l = data_lines(d / "input.txt"), data_lines(d / "weight.txt")
    assert len(act_l) == 36 and all(len(l) == 32 for l in act_l), "input.txt shape"
    assert len(wgt_l) == 72 and all(len(l) == 32 for l in wgt_l), "weight.txt shape"
    a = [lanes(l, 4, ROW, False) for l in act_l]                 # a[nij][ic], unsigned
    w = [[lanes(wgt_l[k * 8 + oc], 4, ROW, True) for oc in range(COL)] for k in range(9)]  # w[kij][oc][ic]
    pad_ok = all(a[i * 6 + j] == [0] * 8 for i in range(6) for j in range(6) if i in (0, 5) or j in (0, 5))
    raw = [[sum(a[n][ic] * w[k][oc][ic] for ic in range(8)) for oc in range(8)] for k in range(9) for n in range(36)]
    acc, addr = [], []
    for oi in range(4):
        for oj in range(4):
            v = [0] * 8
            for ki in range(3):
                for kj in range(3):
                    k, n = ki * 3 + kj, (oi + ki) * 6 + (oj + kj)
                    addr.append(k * 36 + n)
                    v = [v[oc] + raw[k * 36 + n][oc] for oc in range(8)]
            acc.append(v)
    relu = [[max(0, x) for x in v] for v in acc]
    f_kij = [lanes(l, PSUM_BW, COL, True) for l in data_lines(d / "psum_kij.txt")]
    f_acc = [lanes(l, PSUM_BW, COL, True) for l in data_lines(d / "psum_acc.txt")]
    f_out_l = data_lines(d / "psum.txt")
    f_out = [lanes(l, PSUM_BW, COL, True) for l in f_out_l]
    f_addr = [int(l, 2) for l in data_lines(d / "acc_address.txt")]
    d25 = VEC / sample / "v2025"
    w25 = sum((data_lines(d25 / f"weight_itile0_otile0_kij{k}.txt") for k in range(9)), [])
    res = {
        "sample": sample,
        "padding_border_zero": pad_ok,
        "act_range": [min(min(r) for r in a), max(max(r) for r in a)],
        "wgt_range": [min(min(min(x) for x in k) for k in w), max(max(max(x) for x in k) for k in w)],
        "raw_psum_lines": len(f_kij), "raw_psum_mismatch": sum(x != y for x, y in zip(raw, f_kij)) + abs(len(raw) - len(f_kij)),
        "acc_mismatch": sum(x != y for x, y in zip(acc, f_acc)) + abs(len(acc) - len(f_acc)),
        "psum_txt_lines": len(f_out_l), "psum_txt_bits": sorted({len(l) for l in f_out_l}),
        "psum_txt_mismatch": sum(x != y for x, y in zip(relu, f_out)) + abs(len(relu) - len(f_out)),
        "acc_address_mismatch": sum(x != y for x, y in zip(addr, f_addr)) + abs(len(addr) - len(f_addr)),
        "v2025_same_data": (data_lines(d25 / "activation_tile0.txt") == act_l and w25 == wgt_l
                            and data_lines(d25 / "out.txt") == f_out_l),
        "max_abs_raw": max(abs(x) for v in raw for x in v), "max_abs_acc": max(abs(x) for v in acc for x in v),
        "negative_acc_values": sum(x < 0 for v in acc for x in v),
        "fits_psum_bw": max(abs(x) for v in raw + acc for x in v) < 2 ** (PSUM_BW - 1),
    }
    res["ok"] = (pad_ok and res["raw_psum_mismatch"] == 0 and res["acc_mismatch"] == 0 and res["psum_txt_mismatch"] == 0
                 and res["acc_address_mismatch"] == 0 and res["v2025_same_data"] and res["fits_psum_bw"]
                 and res["psum_txt_lines"] == 16 and res["psum_txt_bits"] == [128])
    return res, a, w, acc


def tieback(index, a, w, acc, model_cache={}):
    import torch
    sys.path.insert(0, str(ROOT / "Part1_VGGnet"))
    from software.training.common import load_checkpoint_model
    from software.training.data import make_datasets
    if "m" not in model_cache:
        model_cache["m"] = load_checkpoint_model(CKPT, device="cpu", dtype=torch.float32)
    model, ckpt = model_cache["m"]
    cfg = copy.deepcopy(ckpt.get("config", {}))
    cfg.setdefault("data", {})["root"] = str(ROOT / "Part1_VGGnet/data")
    cfg["data"]["augment"] = False
    image, label = make_datasets(cfg, download=False, synthetic=False)["validation"][index]
    cap = {}
    tgt, nxt = model.features[27], model.features[30]
    h = [tgt.register_forward_pre_hook(lambda m, x: cap.__setitem__("in", x[0].detach().clone())),
         nxt.register_forward_pre_hook(lambda m, x: cap.__setitem__("next", x[0].detach().clone()))]
    with torch.no_grad():
        logits = model(image.unsqueeze(0))
    for x in h:
        x.remove()
    s_a = float(tgt.input_quant.scale.detach())
    s_w = float(tgt.weight_quant.scale.detach())
    a_codes = torch.clamp(torch.round(cap["in"] / s_a), 0, 15).to(torch.int64)[0]          # [ic,4,4]
    w_codes = torch.clamp(torch.round(tgt.weight.detach() / s_w), -7, 7).to(torch.int64)   # [oc,ic,3,3]
    act_mis = 0
    for i in range(6):
        for j in range(6):
            for ic in range(8):
                want = int(a_codes[ic, i - 1, j - 1]) if 1 <= i <= 4 and 1 <= j <= 4 else 0
                act_mis += a[i * 6 + j][ic] != want
    wgt_mis = sum(w[ki * 3 + kj][oc][ic] != int(w_codes[oc, ic, ki, kj])
                  for oc in range(8) for ic in range(8) for ki in range(3) for kj in range(3))
    nx = cap["next"][0].double()
    err = 0.0
    for oi in range(4):
        for oj in range(4):
            for oc in range(8):
                rec = max(0, acc[oi * 4 + oj][oc]) * s_a * s_w
                err = max(err, abs(rec - float(nx[oc, oi, oj])))
    return {"index": index, "label": int(label), "pred": int(logits.argmax()), "s_act": s_a, "s_w": s_w,
            "act_code_mismatch": int(act_mis), "wgt_code_mismatch": int(wgt_mis),
            "next_input_shape": list(cap["next"].shape), "max_abs_err_vs_prehook": err,
            "ok": act_mis == 0 and wgt_mis == 0 and err < 1e-5}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--torch", action="store_true")
    p.add_argument("--out", type=Path)
    args = p.parse_args()
    report = {"checkpoint": str(CKPT.relative_to(ROOT)),
              "checkpoint_sha256": hashlib.sha256(CKPT.read_bytes()).hexdigest() if CKPT.exists() else None,
              "manifest_checkpoint_sha256": json.loads((VEC / "manifest.json").read_text())["checkpoint_sha256"],
              "samples": []}
    ok = True
    for k, s in enumerate(("sample-00000", "sample-00001", "sample-00002")):
        g, a, w, acc = golden(s)
        if args.torch:
            g["torch"] = tieback(k, a, w, acc)
            g["ok"] = g["ok"] and g["torch"]["ok"]
        ok &= g["ok"]
        report["samples"].append(g)
        print(json.dumps(g))
    ok &= report["checkpoint_sha256"] == report["manifest_checkpoint_sha256"]
    print("checkpoint_sha256", report["checkpoint_sha256"], "matches_manifest",
          report["checkpoint_sha256"] == report["manifest_checkpoint_sha256"])
    report["ok"] = ok
    if args.out:
        args.out.write_text(json.dumps(report, indent=1), encoding="utf-8")
    print("GOLDEN_TIEBACK_" + ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
