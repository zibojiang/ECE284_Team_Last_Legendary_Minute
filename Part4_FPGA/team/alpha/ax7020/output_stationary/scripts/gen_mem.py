"""Build the $readmemb ROM images of the output-stationary AX7020 self-test.

Each case occupies one slot s (0..7) in every ROM (see rtl/os_selftest.v):
  xin.mem   2048 x 32  : s*256 + [0..71] activation_tile0.txt, [72..143]
                         activation_tile1.txt, [144 + 8*kij + t] weight_itile0_otile0_kij<kij>.txt
  aad.mem   2048 x 11  : s*256 + [0..143] acc_addr.txt
  gold.mem  2048 x 256 : s*256 + [0..143] kernel_psum.txt, [144..159] out.txt,
                         [160..175] relu.txt
  slots.mem    8 x 1   : word s is 1 when slot s holds a case
Unused words are zero (xin word 255 of slot 0 is the D_xmem value after reset).

Cases: the names in <vector-dir>/cases.txt, in order. The vector folder must use
the output-stationary course format of branch output_stationary (two activation
tiles of 72 tokens, kernel_psum.txt with 16 words per kernel position).

--corrupt flips exactly one golden bit (CORRUPT below). The manifest records,
per schedule, the predicted mismatch count and first_fail value.
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import os_common as c  # noqa: E402

SLOTS, SLOT = 8, 256
G_OUT, G_RELU = 144, 160
# One bit of out.txt word 5 (lane 3, bit 0) of slot 0. In place, out.txt is
# compared once (the OFIFO -> PMEM readback after the unload); tap-wise it is
# compared twice (sfp_out after accumulation, then the accumulator readback).
CORRUPT = {"slot": 0, "file": "out.txt", "word": 5, "lane": 3, "bit": 0}


def course_words(path, width, count):
    tokens = path.read_text(encoding="ascii").split()
    if tokens[:3] != ["ECE284", f"WIDTH_{width}", "DATA"]:
        raise ValueError(f"{path}: header {tokens[:3]} != ['ECE284', 'WIDTH_{width}', 'DATA']")
    data = tokens[3:]
    if len(data) != count:
        raise ValueError(f"{path}: expected {count} words, got {len(data)}")
    for s in data:
        if len(s) != width or set(s) - {"0", "1"}:
            raise ValueError(f"{path}: bad {width}-bit binary word {s!r}")
    return [int(s, 2) for s in data]


def load_case(case_dir):
    d = case_dir / "course"
    spec = {"activation_tile0.txt": (32, 72), "activation_tile1.txt": (32, 72),
            "kernel_psum.txt": (256, 144), "acc_addr.txt": (11, 144),
            "out.txt": (256, 16), "relu.txt": (256, 16)}
    spec.update({f"weight_itile0_otile0_kij{k}.txt": (32, 8) for k in range(9)})
    words = {name: course_words(d / name, w, n) for name, (w, n) in spec.items()}
    hashes = {name: c.sha256(d / name) for name in spec}
    return words, hashes


def corrupt_expectation(k):
    """Predicted (mismatches, first_fail) per schedule for an out.txt bit flip.

    Ticks before a step: 250 (reset 12 + activations 148 + weights 90); each
    (tile, kij) takes 30 (two fills of 11, execute 8); an unload takes
    21 + DRAIN_BUSY; a read_pmem takes 3 and compares in its third step."""
    n = c.DRAIN_BUSY
    w = k["word"]
    tile, t = divmod(w, 8)
    in_place = 250 + tile * (270 + 21 + n + 24) + 270 + 21 + n + 3 * t + 2
    tap_wise = 250 + 18 * (30 + 21 + n + 24) + 19 * w + 13
    return {"in_place": {"mismatches": 1, "stage": c.FAIL_CODES[1],
                         "first_fail": c.encode_first_fail(1, w, k["lane"], in_place)},
            "tap_wise": {"mismatches": 2, "stage": c.FAIL_CODES[2],
                         "first_fail": c.encode_first_fail(2, w, k["lane"], tap_wise)}}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--vector-dir", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--corrupt", action="store_true")
    args = ap.parse_args()

    case_dirs = [args.vector_dir / n for n in c.read_cases(args.vector_dir / "cases.txt")]
    if len(case_dirs) > SLOTS:
        raise SystemExit(f"{len(case_dirs)} cases do not fit {SLOTS} slots")

    xin = [0] * (SLOTS * SLOT)
    aad = [0] * (SLOTS * SLOT)
    gold = [0] * (SLOTS * SLOT)
    slots = 0
    cases = []
    for s, case_dir in enumerate(case_dirs):
        words, hashes = load_case(case_dir)
        stim = (words["activation_tile0.txt"] + words["activation_tile1.txt"] +
                sum((words[f"weight_itile0_otile0_kij{k}.txt"] for k in range(9)), []))
        xin[s * SLOT:s * SLOT + len(stim)] = stim
        aad[s * SLOT:s * SLOT + 144] = words["acc_addr.txt"]
        g = words["kernel_psum.txt"] + words["out.txt"] + words["relu.txt"]
        gold[s * SLOT:s * SLOT + len(g)] = g
        slots |= 1 << s
        cases.append({"slot": s, "name": case_dir.name, "source_sha256": hashes})
    if xin[255] != 0:
        raise SystemExit("xin word 255 must stay zero")

    corrupt = None
    if args.corrupt:
        k = CORRUPT
        if not slots >> k["slot"] & 1:
            raise SystemExit(f"corrupt slot {k['slot']} is empty")
        addr = k["slot"] * SLOT + G_OUT + k["word"]
        gold[addr] ^= 1 << (32 * k["lane"] + k["bit"])
        corrupt = dict(k, gold_address=addr, expected=corrupt_expectation(k))

    args.out.mkdir(parents=True, exist_ok=True)
    outputs = {}
    slot_bits = [slots >> s & 1 for s in range(SLOTS)]
    for name, width, data in (("xin", 32, xin), ("aad", 11, aad), ("gold", 256, gold), ("slots", 1, slot_bits)):
        text = "".join(format(w, f"0{width}b") + "\n" for w in data)
        (args.out / f"{name}.mem").write_text(text, encoding="ascii", newline="\n")
        outputs[f"{name}.mem"] = c.sha256(args.out / f"{name}.mem")
    manifest = {"cases": cases, "slots_mask": slots, "corrupt": corrupt, "mem_sha256": outputs}
    (args.out / "mem_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"AX_GEN_MEM_OK cases={len(cases)} corrupt={int(bool(corrupt))} out={args.out}")


if __name__ == "__main__":
    main()
