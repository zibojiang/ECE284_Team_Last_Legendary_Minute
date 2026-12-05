"""Build the ROM images of the multicore AX7020 self-test (see rtl/mc_selftest.v).

The case fixtures are generated with the testbench branch's own
hardware/tb/scalable_vectors.py from the extracted source tree (--src), for the
cases in mc_common.CASES, into <out>/vectors/<case>/. Their expected results
(psum_raw.txt, psum.txt, hashed with LF line endings) must equal the SHA-256
values recorded by that branch's validation runs.

  ucode.mem  8192 x 58  : the testbench schedule (scripts/mc_program.py)
  data.mem   1024 x 32  : c*256 + [0..35] input.hex, [36..251] weight.hex
  acc.mem    1024 x 11  : c*256 + [0..143] acc_addr.hex
  gold.mem   4272 x 256 : c*1068 + [0..971] tap.hex, [972..1019] raw.hex, [1020..1067] relu.hex
  slots.mem     8 x 2   : word c = {slot valid, 3 tiles}

--corrupt flips one bit of raw.hex (tile 0, pixel 5, lane 3, bit 0) of slot 0,
which the testbench compares once (the accumulator writeback readback).
"""
import argparse
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mc_common as c  # noqa: E402
import mc_program as prog  # noqa: E402

SLOTS, DSLOT, ASLOT = 8, 256, 256
CORRUPT = {"slot": 0, "file": "raw.hex", "tile": 0, "pixel": 5, "lane": 3, "bit": 0}


def hex_words(path, digits, count):
    lines = path.read_text(encoding="ascii").split()
    if len(lines) != count or any(len(s) != digits for s in lines):
        raise ValueError(f"{path}: expected {count} words of {digits} hex digits")
    return [int(s, 16) for s in lines]


def lf_sha256(path):
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def recorded(src):
    """Expected-output hashes recorded by the testbench branch, per case."""
    out = {}
    for name in ("scalable_alpha_validation.json", "scalable_part4_golden_validation.json"):
        functional = json.loads((src / "docs/results" / name).read_text(encoding="utf-8"))["functional"]
        for case, rec in functional.items():
            out[case] = {"psum_raw.txt": rec["raw_comparison"]["expected_sha256"],
                         "psum.txt": rec["relu_comparison"]["expected_sha256"]}
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--src", type=Path, required=True, help="extracted source tree (mc_common.extract_source)")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--corrupt", action="store_true")
    args = ap.parse_args()

    sys.path.insert(0, str(args.src / "hardware/tb"))
    import scalable_vectors as sv  # noqa: E402  (the testbench branch's generator)
    export = args.src / "artifacts/vectors/part4_trained_validation_0000"
    want_hash = recorded(args.src)

    words, w1_end = prog.build()
    data = [0] * (SLOTS // 2 * DSLOT)
    acc = [0] * (SLOTS // 2 * ASLOT)
    gold = [0] * (len(c.CASES) * prog.G_SLOT)
    slots = [0] * SLOTS
    cases = []
    for s, (name, tiles) in enumerate(c.CASES):
        d = args.out / "vectors" / name
        if name == sv.PART4_CASE:
            info = sv.generate_part4_case(d, export)
        else:
            info = sv.generate_case(name, d, export)
        golden_hash = {f: lf_sha256(d / f) for f in ("psum_raw.txt", "psum.txt")}
        if golden_hash != want_hash[name]:
            raise SystemExit(f"{name}: expected outputs {golden_hash} differ from the branch record {want_hash[name]}")
        act = hex_words(d / "input.hex", 8, 36)
        wgt = hex_words(d / "weight.hex", 8, tiles * 72)
        aad = hex_words(d / "acc_addr.hex", 3, 144)
        tap = hex_words(d / "tap.hex", 64, tiles * 324)
        raw = hex_words(d / "raw.hex", 64, tiles * 16)
        relu = hex_words(d / "relu.hex", 64, tiles * 16)
        data[s * DSLOT:s * DSLOT + 36 + len(wgt)] = act + wgt
        acc[s * ASLOT:s * ASLOT + 144] = aad
        g = s * prog.G_SLOT
        gold[g:g + len(tap)] = tap
        gold[g + prog.G_RAW:g + prog.G_RAW + len(raw)] = raw
        gold[g + prog.G_RELU:g + prog.G_RELU + len(relu)] = relu
        slots[s] = 0b10 | (1 if tiles == 3 else 0)
        cases.append({"slot": s, "name": name, "tiles": tiles, "info": info, "golden_lf_sha256": golden_hash,
                      "fixture_sha256": {f.name: c.sha256(f) for f in sorted(d.glob("*.hex"))}})

    expected = {"3": prog.expected(words, len(words) - 1), "2": prog.expected(words, w1_end)}
    # rtl/mc_selftest.v parameters (W1_END, EXP_*) and the testbench's own PASS lines.
    if (w1_end, expected) != (4939, {"3": {"cycles": 7544, "commands": 6984, "responses": 1500, "checks": 8544},
                                     "2": {"cycles": 4939, "commands": 4656, "responses": 1000, "checks": 5696}}):
        raise SystemExit(f"program counts changed: w1_end={w1_end} {expected}; update rtl/mc_selftest.v")
    corrupt = None
    if args.corrupt:
        k = CORRUPT
        slot = cases[k["slot"]]
        gidx = prog.G_RAW + k["tile"] * 16 + k["pixel"]
        end = len(words) - 1 if slot["tiles"] == 3 else w1_end
        hits, cycle = prog.compare_cycle(words, end, gidx)
        addr = k["slot"] * prog.G_SLOT + gidx
        gold[addr] ^= 1 << (32 * k["lane"] + k["bit"])
        corrupt = dict(k, gold_address=addr, golden_index=gidx, expected_mismatches=hits,
                       expected_first_fail=(1 << 31) | (1 << 27) | (k["lane"] << 24) | (gidx << 11),
                       expected_first_cycle=cycle)

    args.out.mkdir(parents=True, exist_ok=True)
    outputs = {}
    ucode = [prog.encode(w) for w in words] + [0] * (8192 - len(words))
    for name, width, values in (("ucode", prog.WIDTH, ucode), ("data", 32, data), ("acc", 11, acc),
                                ("gold", 256, gold), ("slots", 2, slots)):
        text = "".join(format(v, f"0{width}b") + "\n" for v in values)
        (args.out / f"{name}.mem").write_text(text, encoding="ascii", newline="\n")
        outputs[f"{name}.mem"] = c.sha256(args.out / f"{name}.mem")
    manifest = {"cases": cases, "program": {"words": len(words), "w1_end": w1_end, "wait_edges": prog.WAIT_EDGES,
                                            "expected": expected},
                "corrupt": corrupt, "mem_sha256": outputs}
    (args.out / "mem_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"AX_GEN_MEM_OK cases={len(cases)} corrupt={int(bool(corrupt))} words={len(words)} out={args.out}")


if __name__ == "__main__":
    main()
