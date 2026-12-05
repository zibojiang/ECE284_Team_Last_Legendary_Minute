"""Build the $readmemb ROM images of the AX7020 core self-test from course vectors.

Each case occupies one slot s (0..7) in every ROM:
  xin.mem   1024 x 32  : s*128 + [0..35] activation_tile0.txt,
                         [36 + 8*kij + t] weight_itile0_otile0_kij<kij>.txt
  aad.mem   2048 x 11  : s*256 + [0..143] acc_addr.txt
  gold.mem  4096 x 256 : s*512 + [0..323] kernel_psum.txt, [324..339] out.txt,
                         [340..355] relu.txt
  slots.mem    8 x 1   : word s is 1 when slot s holds a case
Unused words are zero (xin word 127 of slot 0 is the D_xmem value after reset).

Every course file must begin with the three header tokens ECE284, WIDTH_<n>,
DATA, followed by exactly the expected number of <n>-bit binary words,
whitespace separated, as hardware/tb/core_tb.v reads them.

Cases: the names in --cases (default hardware/tb/vectors/cases.txt), in order,
from --vector-dir, then each --extra-case directory (a case directory that
contains course/) in the next free slot.

--corrupt writes the negative-test variant: exactly one golden bit is flipped
(CORRUPT below). The manifest records which comparisons use that word and the
resulting expected mismatch count and first_fail value.
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as c  # noqa: E402

SLOTS = 8
XIN_SLOT, AAD_SLOT, GOLD_SLOT = 128, 256, 512
GOLD_OUT, GOLD_RELU = 324, 340
# One bit of out.txt word 5 (lane 3, bit 0) of slot 0. out.txt is compared twice
# per output by core_tb.v (sfp_out after accumulation, then the accumulator
# writeback read from PMEM), so this flip must produce exactly 2 lane mismatches.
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
    spec = {"activation_tile0.txt": (32, 36), "kernel_psum.txt": (256, 324), "acc_addr.txt": (11, 144),
            "out.txt": (256, 16), "relu.txt": (256, 16)}
    spec.update({f"weight_itile0_otile0_kij{k}.txt": (32, 8) for k in range(9)})
    words = {name: course_words(d / name, w, n) for name, (w, n) in spec.items()}
    hashes = {name: c.sha256(d / name) for name in spec}
    return words, hashes


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--vector-dir", type=Path, default=c.DESIGN_ROOT / c.VECTOR_DIR)
    ap.add_argument("--cases", type=Path, default=None, help="case list (default <vector-dir>/cases.txt)")
    ap.add_argument("--extra-case", type=Path, action="append", default=[])
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--corrupt", action="store_true")
    args = ap.parse_args()

    case_dirs = [args.vector_dir / n for n in c.read_cases(args.cases or args.vector_dir / "cases.txt")]
    case_dirs += args.extra_case
    if len(case_dirs) > SLOTS:
        raise SystemExit(f"{len(case_dirs)} cases do not fit {SLOTS} slots")

    xin = [0] * (SLOTS * XIN_SLOT)
    aad = [0] * (SLOTS * AAD_SLOT)
    gold = [0] * (SLOTS * GOLD_SLOT)
    slots = 0
    cases = []
    for s, case_dir in enumerate(case_dirs):
        words, hashes = load_case(case_dir)
        stim = words["activation_tile0.txt"] + sum((words[f"weight_itile0_otile0_kij{k}.txt"] for k in range(9)), [])
        xin[s * XIN_SLOT:s * XIN_SLOT + len(stim)] = stim
        aad[s * AAD_SLOT:s * AAD_SLOT + 144] = words["acc_addr.txt"]
        g = words["kernel_psum.txt"] + words["out.txt"] + words["relu.txt"]
        gold[s * GOLD_SLOT:s * GOLD_SLOT + len(g)] = g
        slots |= 1 << s
        try:
            where = c.rel(case_dir)
        except ValueError:
            where = str(case_dir.resolve()).replace("\\", "/")
        cases.append({"slot": s, "name": case_dir.name, "dir": where, "source_sha256": hashes})
    if xin[127] != 0:
        raise SystemExit("xin word 127 must stay zero")

    corrupt = None
    if args.corrupt:
        k = CORRUPT
        if not slots >> k["slot"] & 1:
            raise SystemExit(f"corrupt slot {k['slot']} is empty")
        base = {"kernel_psum.txt": 0, "out.txt": GOLD_OUT, "relu.txt": GOLD_RELU}[k["file"]]
        addr = k["slot"] * GOLD_SLOT + base + k["word"]
        gold[addr] ^= 1 << (32 * k["lane"] + k["bit"])
        # (first_fail code, core_tb.v stage, ticks completed at the compare)
        uses = {"kernel_psum.txt": [(1, "OFIFO -> PMEM", None)],
                "out.txt": [(2, "SFU accumulation", c.TICKS_BEFORE_STAGE6 + 30 * k["word"] + 24),
                            (3, "accumulator -> PMEM", c.TICKS_BEFORE_STAGE6 + 30 * k["word"] + 29)],
                "relu.txt": [(4, "ReLU -> PMEM", None)]}[k["file"]]
        code, _, cycle = uses[0]
        corrupt = dict(k, gold_address=addr, compared_by=[u[1] for u in uses], expected_mismatches=len(uses),
                       expected_first_fail=c.encode_first_fail(code, k["word"], k["lane"], cycle or 0)
                       if cycle is not None else None)
        if corrupt["expected_first_fail"] is None:
            raise SystemExit("expected first_fail is only derived for out.txt targets")

    args.out.mkdir(parents=True, exist_ok=True)
    outputs = {}
    slot_bits = [slots >> s & 1 for s in range(SLOTS)]
    for name, width, data in (("xin", 32, xin), ("aad", 11, aad), ("gold", 256, gold), ("slots", 1, slot_bits)):
        text = "".join(format(w, f"0{width}b") + "\n" for w in data)
        (args.out / f"{name}.mem").write_text(text, encoding="ascii", newline="\n")
        outputs[f"{name}.mem"] = c.sha256(args.out / f"{name}.mem")
    manifest = {"cases": cases, "slots_mask": slots, "corrupt": corrupt, "mem_sha256": outputs}
    (args.out / "mem_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"GEN_MEM_OK out={args.out} cases={len(cases)} corrupt={int(args.corrupt)}")


if __name__ == "__main__":
    main()
