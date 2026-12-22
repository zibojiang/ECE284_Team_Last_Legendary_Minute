"""Convert the Part3_Verification vectors into $readmemb images for the AX7020 ROMs.

Three samples share each ROM; sample s occupies a fixed slot:
  xin.mem  384 x 32  : s*128 + [0..35] activations (input.txt), [36..107] weights
                       (weight.txt, kij-major, 8 lines per kij); unused = 0
  aad.mem  768 x 11  : s*256 + [0..143] acc_address.txt
  fin.mem   64 x 256 : s*16  + onij   psum.txt   (final, after ReLU)
  acc.mem   64 x 256 : s*16  + onij   psum_acc.txt (accumulated, before ReLU)
  kij.mem 1024 x 256 : s*324 + kij*36+nij  psum_kij.txt (raw psum per kij)
Only data lines are kept ('#' lines and blank lines are skipped, like core_tb.v).

--corrupt writes the negative variant: one golden bit flipped in fin (sample 0,
onij 5, bit 0) and one in kij (sample 0, address 100, bit 0). Stimulus is untouched.
"""
import argparse
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DEFAULT_VECTORS = ROOT / "Part3_Verification/vectors/course-template-psum32"
PSUM_BW = 32             # psum lane width; a3_selftest.v uses the same
PSUM_WORD = 8 * PSUM_BW  # one eight-lane psum word
SAMPLES = ("sample-00000", "sample-00001", "sample-00002")
CORRUPT = ({"rom": "fin", "sample": 0, "index": 5, "bit": 0},
           {"rom": "kij", "sample": 0, "index": 100, "bit": 0})


def data_lines(path, width, count):
    lines = [s.strip() for s in path.read_text(encoding="ascii").splitlines()]
    lines = [s for s in lines if s and not s.startswith("#")]
    if len(lines) != count:
        raise ValueError(f"{path}: expected {count} data lines, got {len(lines)}")
    for s in lines:
        if len(s) != width or set(s) - {"0", "1"}:
            raise ValueError(f"{path}: bad {width}-bit binary line {s!r}")
    return [int(s, 2) for s in lines]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--vectors", type=Path, default=DEFAULT_VECTORS)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--corrupt", action="store_true")
    args = ap.parse_args()

    roms = {"xin": (32, [0] * 384), "aad": (11, [0] * 768), "fin": (PSUM_WORD, [0] * 64),
            "acc": (PSUM_WORD, [0] * 64), "kij": (PSUM_WORD, [0] * 1024)}
    sources = {}
    for s, name in enumerate(SAMPLES):
        d = args.vectors / name / "v2026"
        files = {k: d / f"{k}.txt" for k in ("input", "weight", "acc_address", "psum", "psum_acc", "psum_kij")}
        sources[name] = {k: hashlib.sha256(p.read_bytes()).hexdigest() for k, p in files.items()}
        act = data_lines(files["input"], 32, 36)
        wgt = data_lines(files["weight"], 32, 72)
        aad = data_lines(files["acc_address"], 11, 144)
        fin = data_lines(files["psum"], PSUM_WORD, 16)
        acc = data_lines(files["psum_acc"], PSUM_WORD, 16)
        kij = data_lines(files["psum_kij"], PSUM_WORD, 324)
        # The board compare implements core_tb.v's expected_final=relu mode only.
        for v in fin:
            if any((v >> (PSUM_BW * lane + PSUM_BW - 1)) & 1 for lane in range(8)):
                raise ValueError(f"{name}: psum.txt has a negative lane (pre-ReLU expected file not supported)")
        roms["xin"][1][s * 128:s * 128 + 108] = act + wgt
        roms["aad"][1][s * 256:s * 256 + 144] = aad
        roms["fin"][1][s * 16:s * 16 + 16] = fin
        roms["acc"][1][s * 16:s * 16 + 16] = acc
        roms["kij"][1][s * 324:s * 324 + 324] = kij

    flips = []
    if args.corrupt:
        for c in CORRUPT:
            base = {"fin": 16, "kij": 324}[c["rom"]] * c["sample"]
            roms[c["rom"]][1][base + c["index"]] ^= 1 << c["bit"]
            flips.append(c)

    args.out.mkdir(parents=True, exist_ok=True)
    outputs = {}
    for name, (width, words) in roms.items():
        text = "".join(format(w, f"0{width}b") + "\n" for w in words)
        (args.out / f"{name}.mem").write_text(text, encoding="ascii", newline="\n")
        outputs[f"{name}.mem"] = hashlib.sha256(text.encode()).hexdigest()
    manifest = {"vectors": str(args.vectors.relative_to(ROOT)).replace("\\", "/"), "samples": list(SAMPLES),
                "corrupt": flips, "source_sha256": sources, "mem_sha256": outputs}
    (args.out / "mem_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"GEN_MEM_OK out={args.out} corrupt={int(args.corrupt)}")


if __name__ == "__main__":
    main()
