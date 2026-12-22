"""Export and verify two integer BERT-tiny operators for the unified RTL.

Default: python -B Part3_Verification/multicore/unified/export_ffn.py
Rebuild: add --cases ../ece284-final-project/alpha/nlp/work/cases --out NEW_DIRECTORY

Each operator is a standalone input. FFN2 consumes a requantized U4 tensor,
not the unscaled 32-bit result of FFN1. bias.hex stores the complete additive
constant from the original integer case, including any zero-point correction.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re


HERE = Path(__file__).resolve().parent
HISTORY = HERE.parents[2] / "Part1_Models/bert_tiny/results/rtl_real.json"
CASES = {
    "ffn1": ("sst2/s0130/08_L0.ffn1", 128, 512, True),
    "ffn2": ("sst2/s0130/09_L0.ffn2", 512, 128, False),
}
ORIGINAL = ("op.json", "input.txt", "weight.txt", "const.txt", "psum.txt")
TOKENS = 16
LANES = 8


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def fingerprint(layer):
    case, k, n, relu = CASES[layer]
    entry = json.loads(HISTORY.read_bytes())["ops"][case]
    if (entry["pass"] is not True or entry["mismatches"] != 0 or
            (entry["positions"], entry["d_in"], entry["d_out"], entry["relu"]) !=
            (TOKENS, k, n, relu)):
        raise ValueError(f"Unexpected historical reference for {case}")
    return entry["fingerprint"]["case"]


def layout(k, n):
    return {"input.hex": (TOKENS * k // LANES, 32), "weight.hex": (k * n // LANES, 32),
            "bias.hex": (n, 32), "raw.hex": (TOKENS * n // LANES, 256),
            "host.hex": (TOKENS * n // LANES, 256)}


def reference(layer, op, x, w, c, host):
    """Scalar row-major dot products, independent of the hardware block order."""
    _, k, n, relu = CASES[layer]
    if (op["name"] != "L0." + layer or op["kind"] != "linear" or op["relu"] is not relu or
            (op["positions"], op["d_in"], op["d_out"]) != (TOKENS, k, n)):
        raise ValueError("Wrong FFN operator, shape or activation")
    if (len(x), len(w), len(c), len(host)) != (TOKENS * k, n * k, n, TOKENS * n):
        raise ValueError("Wrong element count")
    if min(x) < 0 or max(x) > 15 or min(w) < -7 or max(w) > 7:
        raise ValueError("Invalid W4A4 model codes")
    rows = [w[o*k:(o+1)*k] for o in range(n)]
    for row, bias in zip(rows, c):
        if abs(bias) + 15 * sum(map(abs, row)) > 2**31 - 1:
            raise ValueError("Unsafe signed 32-bit accumulation")
    raw = []
    for t in range(TOKENS):
        activation = x[t*k:(t+1)*k]
        for o, row in enumerate(rows):
            value = c[o] + sum(a * b for a, b in zip(activation, row))
            if host[t*n + o] != (max(0, value) if relu else value):
                raise ValueError(f"Host golden mismatch at token {t}, channel {o}")
            raw.append(value)
    return raw


def pack(values, bits):
    mask = (1 << bits) - 1
    return sum((v & mask) << (lane * bits) for lane, v in enumerate(values))


def unpack(word, lane, bits, signed=True):
    code = (word >> (bits * lane)) & ((1 << bits) - 1)
    return code - (1 << bits) if signed and code >= 1 << (bits - 1) else code


def export(layer, cases: Path, folder: Path):
    case, k, n, _ = CASES[layer]
    blobs = [(cases / case / name).read_bytes() for name in ORIGINAL]
    case_sha = digest(b"".join(blobs))
    if case_sha != fingerprint(layer):
        raise ValueError(f"Source fingerprint mismatch for {case}")
    op = json.loads(blobs[0])
    x, w, c, host = (list(map(int, data.split())) for data in blobs[1:])
    raw = reference(layer, op, x, w, c, host)
    blocks = range(0, n, LANES)
    taps = range(0, k, LANES)

    def outputs(values):
        return (pack(values[t*n+o:t*n+o+LANES], 32) for o in blocks for t in range(TOKENS))

    # Lane zero occupies the least significant bits of every word.
    words = {
        "input.hex": (pack(x[t*k+i:t*k+i+LANES], 4) for i in taps for t in range(TOKENS)),
        "weight.hex": (pack(w[o*k+i:o*k+i+LANES], 4) for b in blocks for i in taps
                       for o in range(b, b+LANES)),
        "bias.hex": (v & 0xffffffff for v in c),
        "raw.hex": outputs(raw),
        "host.hex": outputs(host),
    }
    folder.mkdir(parents=True, exist_ok=False)
    files = {}
    for name, (count, width) in layout(k, n).items():
        content = "".join(f"{word:0{width // 4}x}\n" for word in words[name]).encode("ascii")
        (folder / name).write_bytes(content)
        files[name] = dict(words=count, width_bits=width, sha256=digest(content))
    manifest = dict(source_id=case, case_sha256=case_sha, op=op, files=files)
    (folder / "manifest.json").write_bytes((json.dumps(manifest, indent=2, sort_keys=True)
                                            + "\n").encode("ascii"))
    return verify(folder)


def verify(folder: Path) -> dict:
    """Check every word and recover the five-file source fingerprint offline."""
    folder = Path(folder)
    manifest = json.loads((folder / "manifest.json").read_bytes())
    layer = folder.name
    if layer not in CASES:
        raise ValueError("Expected a fixture directory named ffn1 or ffn2")
    case, k, n, _ = CASES[layer]
    expected = fingerprint(layer)
    if manifest["source_id"] != case or manifest["case_sha256"] != expected:
        raise ValueError("Wrong source or case fingerprint")
    spec = layout(k, n)
    if set(manifest["files"]) != set(spec):
        raise ValueError("Wrong vector file set")
    decoded = {}
    for name, (count, width) in spec.items():
        content = (folder / name).read_bytes()
        if manifest["files"][name] != dict(words=count, width_bits=width, sha256=digest(content)):
            raise ValueError(f"Invalid digest or layout for {name}")
        if len(content) != count * (width // 4 + 1) or not re.fullmatch(
                rb"(?:[0-9a-f]{%d}\n)+" % (width // 4), content):
            raise ValueError(f"Malformed words in {name}")
        decoded[name] = [int(word, 16) for word in content.splitlines()]

    # Reconstruct by tensor coordinate, separately from the export loop nests.
    x = [unpack(decoded["input.hex"][(i//8)*TOKENS+t], i%8, 4, False)
         for t in range(TOKENS) for i in range(k)]
    w = [unpack(decoded["weight.hex"][(o//8)*k + (i//8)*8 + o%8], i%8, 4)
         for o in range(n) for i in range(k)]
    c = [unpack(word, 0, 32) for word in decoded["bias.hex"]]

    def matrix(name):
        return [unpack(decoded[name][(o//8)*TOKENS+t], o%8, 32)
                for t in range(TOKENS) for o in range(n)]

    host = matrix("host.hex")
    op = manifest["op"]
    if matrix("raw.hex") != reference(layer, op, x, w, c, host):
        raise ValueError("Signed raw output mismatch")
    # Recreate primitive.write_case byte-for-byte, including LF terminators.
    sha = hashlib.sha256((json.dumps(op, indent=2, sort_keys=True) + "\n").encode("utf-8"))
    for array in (x, w, c, host):
        sha.update("".join(f"{v}\n" for v in array).encode("ascii"))
    if sha.hexdigest() != expected:
        raise ValueError("Decoded vectors differ from the archived BERT case")
    return manifest


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cases", type=Path, help="Original case root for export, omit for offline checks")
    p.add_argument("--out", type=Path, default=HERE / "vectors", help="Root of ffn1 and ffn2")
    args = p.parse_args()
    for name in CASES:
        dest = args.out / name
        meta = export(name, args.cases, dest) if args.cases else verify(dest)
        print(f"PASS {meta['source_id']} {meta['case_sha256']}")
