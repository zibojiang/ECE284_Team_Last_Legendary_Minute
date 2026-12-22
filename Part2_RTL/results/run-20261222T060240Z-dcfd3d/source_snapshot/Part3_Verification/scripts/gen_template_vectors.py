"""Write course-template text vectors for the squeezed layer (features.27, 8->8, 3x3, pad 1).

Source: the existing Part1 export of the fixed checkpoint (decimal NCHW/OIHW files plus
manifest with SHA256), e.g. Part1_Models/artifacts/notebook_runs/20261031/sample_0000N.
No model is loaded or trained here.

Golden: computed independently in plain Python integer loops (no NumPy/PyTorch) from the
exported input/weight codes, and cross-checked against three PyTorch-derived Part1 files:
psum_raw.txt (accumulated, pre-ReLU), psum.txt (ReLU) and kernel_psum.txt (per kernel offset).

Output per sample (both naming schemes, see docs/overnight/2026-11-02/PART3_DESIGN.md):
  v2026/ input.txt  weight.txt  psum.txt  acc_address.txt  psum_kij.txt  psum_acc.txt
  v2025/ activation_tile0.txt  weight_itile0_otile0_kij0..8.txt  out.txt  acc_address.txt
         psum_kij.txt  psum_acc.txt
Bit order: activation/weight line = row7..row0 (4 bits each, row r = input channel r),
psum line = col7..col0 (psum_bw bits each, col c = output channel c), MSB first.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
EXPECTED_CHECKPOINT_SHA = "cff2ffd760d19baa81150bf85ad7c92f4207938f6af36553b16fb323e1f61160"
DEFAULT_SOURCE = ROOT / "Part1_Models/artifacts/notebook_runs/20261031"
DEFAULT_OUT = ROOT / "Part3_Verification/vectors/course-template-psum32"
C = 8            # input = output channels = array rows = columns
H = W = 4        # output and unpadded input size
K = 3            # kernel
P = 6            # padded input size
LEN_NIJ, LEN_KIJ, LEN_ONIJ = P * P, K * K, H * W

HEADERS = {
    "act": ["#time0row7[msb-lsb],time0row6[msb-lsb],....,time0row0[msb-lsb]#",
            "#time1row7[msb-lsb],time1row6[msb-lsb],....,time1row0[msb-lsb]#",
            "#nij=padded6x6_row_major,unsigned4b#"],
    "weight": ["#col0row7[msb-lsb],col0row6[msb-lsb],....,col0row0[msb-lsb]#",
               "#col1row7[msb-lsb],col1row6[msb-lsb],....,col1row0[msb-lsb]#",
               "#signed4b,line_t=output_channel_t#"],
    "weight_all": ["#kij0col0row7[msb-lsb],....,kij0col0row0[msb-lsb]#",
                   "#lines=kij0col0..kij0col7,kij1col0..kij8col7#",
                   "#signed4b,kij=ki*3+kj#"],
    "out": ["#time0col7[msb-lsb],time0col6[msb-lsb],....,time0col0[msb-lsb]#",
            "#time1col7[msb-lsb],time1col6[msb-lsb],....,time1col0[msb-lsb]#",
            "#onij=oi*4+oj,signed,after_accumulation_and_ReLU#"],
    "acc": ["#time0col7[msb-lsb],....,time0col0[msb-lsb]#",
            "#onij=oi*4+oj,signed,accumulated_before_ReLU#",
            "#................#"],
    "kij": ["#addr0col7[msb-lsb],....,addr0col0[msb-lsb]#",
            "#line=psum_sram_address=kij*36+nij,signed,raw_psum#",
            "#................#"],
}


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def require(condition: bool, message: str) -> None:
    if not condition:
        raise SystemExit(f"GENERATOR_FAIL {message}")


def read_decimal(path: Path, count: int) -> list[int]:
    lines = path.read_text(encoding="ascii").split()
    require(len(lines) == count, f"{path.name}: {len(lines)} values, expected {count}")
    return [int(v, 10) for v in lines]


def twos(value: int, bits: int) -> str:
    require(-(1 << (bits - 1)) <= value < (1 << (bits - 1)), f"value {value} does not fit signed {bits}b")
    return format(value & ((1 << bits) - 1), f"0{bits}b")


def pack(values: list[int], bits: int, signed: bool) -> str:
    """values[0] is lane 0 = least significant = rightmost."""
    out = []
    for v in reversed(values):
        if signed:
            out.append(twos(v, bits))
        else:
            require(0 <= v < (1 << bits), f"unsigned value {v} does not fit {bits}b")
            out.append(format(v, f"0{bits}b"))
    return "".join(out)


def golden(act: list[int], wgt: list[int]):
    """act NCHW (1,8,4,4) U4, wgt OIHW (8,8,3,3) S4 -> padded acts, raw psums, acc, relu."""
    a = lambda c, y, x: act[(c * H + y) * W + x]
    w = lambda o, c, ki, kj: wgt[((o * C + c) * K + ki) * K + kj]
    pad = [[0] * C for _ in range(LEN_NIJ)]                    # pad[nij][ic]
    for y in range(H):
        for x in range(W):
            for c in range(C):
                pad[(y + 1) * P + (x + 1)][c] = a(c, y, x)
    raw = [[[0] * C for _ in range(LEN_NIJ)] for _ in range(LEN_KIJ)]   # raw[kij][nij][oc]
    for kij in range(LEN_KIJ):
        ki, kj = divmod(kij, K)
        for nij in range(LEN_NIJ):
            for o in range(C):
                raw[kij][nij][o] = sum(pad[nij][c] * w(o, c, ki, kj) for c in range(C))
    acc = [[0] * C for _ in range(LEN_ONIJ)]                    # acc[onij][oc]
    addresses = []
    for onij in range(LEN_ONIJ):
        oi, oj = divmod(onij, W)
        for kij in range(LEN_KIJ):
            ki, kj = divmod(kij, K)
            nij = (oi + ki) * P + (oj + kj)
            addresses.append(kij * LEN_NIJ + nij)
            for o in range(C):
                acc[onij][o] += raw[kij][nij][o]
    relu = [[max(v, 0) for v in row] for row in acc]
    return pad, raw, acc, relu, addresses


def write(path: Path, header: list[str] | None, lines: list[str]) -> None:
    body = (header or []) + lines
    path.write_text("\n".join(body) + "\n", encoding="ascii", newline="\n")


def generate_sample(folder: Path, out: Path, psum_bw: int) -> dict:
    manifest_path = folder / "manifest.json"
    native = json.loads(manifest_path.read_text(encoding="utf-8"))
    require(native["checkpoint"]["sha256"] == EXPECTED_CHECKPOINT_SHA, "export is from a different checkpoint")
    require(native.get("target_layer") == "features.27", "target layer is not features.27")
    conv = native["convolution"]
    require(conv["input_shape"] == [1, C, H, W] and conv["weight_shape"] == [C, C, K, K]
            and conv["padding"] == [1, 1] and conv["stride"] == [1, 1], "unexpected layer geometry")
    require(native["quantization"]["activation"]["signed"] is False, "activations must be unsigned")
    files = {}
    for name in ("input.txt", "weight.txt", "psum.txt", "psum_raw.txt", "kernel_psum.txt"):
        digest = sha256(folder / name)
        require(digest == native["files"][name]["sha256"], f"{folder.name}/{name} SHA256 differs from its manifest")
        files[name] = digest
    act = read_decimal(folder / "input.txt", C * H * W)
    wgt = read_decimal(folder / "weight.txt", C * C * K * K)
    require(all(0 <= v <= 15 for v in act), "activation outside U4")
    require(all(-8 <= v <= 7 for v in wgt), "weight outside S4")
    pad, raw, acc, relu, addresses = golden(act, wgt)

    # Cross-check the independent golden against the PyTorch-derived Part1 files.
    exp_raw = read_decimal(folder / "psum_raw.txt", C * H * W)       # NCHW, pre-ReLU accumulated
    exp_relu = read_decimal(folder / "psum.txt", C * H * W)
    kpsum = read_decimal(folder / "kernel_psum.txt", K * K * C * H * W)   # KH,KW,N,O,OH,OW
    for onij in range(LEN_ONIJ):
        oi, oj = divmod(onij, W)
        for o in range(C):
            require(acc[onij][o] == exp_raw[(o * H + oi) * W + oj], f"accumulated mismatch vs psum_raw.txt onij={onij} oc={o}")
            require(relu[onij][o] == exp_relu[(o * H + oi) * W + oj], f"ReLU mismatch vs psum.txt onij={onij} oc={o}")
            for kij in range(LEN_KIJ):
                ki, kj = divmod(kij, K)
                nij = (oi + ki) * P + (oj + kj)
                require(raw[kij][nij][o] == kpsum[(((ki * K + kj) * 1 + 0) * C + o) * H * W + oi * W + oj],
                        f"raw psum mismatch vs kernel_psum.txt kij={kij} onij={onij} oc={o}")
    bound = max(abs(v) for plane in raw for row in plane for v in row)
    bound = max(bound, max(abs(v) for row in acc for v in row))
    require(bound < (1 << (psum_bw - 1)), f"|psum| {bound} does not fit signed {psum_bw}b")

    act_lines = [pack(pad[nij], 4, False) for nij in range(LEN_NIJ)]
    w_lines = {kij: [pack([wgt[((o * C + c) * K + kij // K) * K + kij % K] for c in range(C)], 4, True)
                     for o in range(C)] for kij in range(LEN_KIJ)}
    kij_lines = [pack(raw[kij][nij], psum_bw, True) for kij in range(LEN_KIJ) for nij in range(LEN_NIJ)]
    acc_lines = [pack(row, psum_bw, True) for row in acc]
    relu_lines = [pack(row, psum_bw, True) for row in relu]
    addr_lines = [format(a, "011b") for a in addresses]

    written = {}
    for scheme in ("v2026", "v2025"):
        d = out / scheme
        d.mkdir(parents=True, exist_ok=True)
        if scheme == "v2026":
            write(d / "input.txt", HEADERS["act"], act_lines)
            write(d / "weight.txt", HEADERS["weight_all"], [l for k in range(LEN_KIJ) for l in w_lines[k]])
            write(d / "psum.txt", HEADERS["out"], relu_lines)
        else:
            write(d / "activation_tile0.txt", HEADERS["act"], act_lines)
            for kij in range(LEN_KIJ):
                write(d / f"weight_itile0_otile0_kij{kij}.txt", HEADERS["weight"], w_lines[kij])
            write(d / "out.txt", HEADERS["out"], relu_lines)
        write(d / "acc_address.txt", None, addr_lines)
        write(d / "psum_kij.txt", HEADERS["kij"], kij_lines)
        write(d / "psum_acc.txt", HEADERS["acc"], acc_lines)
        for f in sorted(d.iterdir()):
            written[f"{scheme}/{f.name}"] = sha256(f)
    source_folder = folder.relative_to(ROOT).as_posix() if folder.is_relative_to(ROOT) else str(folder)
    return {"source_folder": source_folder,
            "source_manifest_sha256": sha256(manifest_path), "source_files_sha256": files,
            "sample": native["sample"].get("index"), "label": native["sample"].get("label"),
            "max_abs_psum": bound, "negative_accumulated_values": sum(v < 0 for row in acc for v in row),
            "relu_zero_values": sum(v == 0 for row in relu for v in row),
            "cross_checks": ["accumulated == psum_raw.txt (128)", "ReLU == psum.txt (128)",
                             "raw per-kij psum == kernel_psum.txt (1152)"],
            "files_sha256": written}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--source-dir", type=Path, default=DEFAULT_SOURCE)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--psum-bw", type=int, default=32)
    args = parser.parse_args(argv)
    source = args.source_dir.resolve()
    out = args.out.resolve()
    samples = sorted(p for p in source.iterdir() if p.is_dir() and p.name.startswith("sample_"))
    require(samples, f"no sample_* folders in {source}")
    require(not out.exists() or not any(out.iterdir()), f"refusing to overwrite non-empty {out}")
    manifest = {"schema": "course-template-vectors-v1",
                "created_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
                "generator": {"path": Path(__file__).resolve().relative_to(ROOT).as_posix(),
                              "sha256": sha256(Path(__file__).resolve())},
                "checkpoint_sha256": EXPECTED_CHECKPOINT_SHA, "layer": "features.27 (8->8, 3x3, pad 1, 4x4)",
                "psum_bw": args.psum_bw, "len_nij": LEN_NIJ, "len_kij": LEN_KIJ, "len_onij": LEN_ONIJ,
                "psum_sram_map": {"raw": "kij*36+nij", "accumulated": "512+onij", "relu": "768+onij"},
                "samples": {}}
    for folder in samples:
        name = "sample-" + folder.name.split("_")[-1]
        manifest["samples"][name] = generate_sample(folder, out / name, args.psum_bw)
        print(f"GENERATED {name} max_abs_psum={manifest['samples'][name]['max_abs_psum']}")
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"GENERATOR_PASS samples={len(samples)} out={out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
