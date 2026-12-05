"""Build the 8-case vector directory for the board: the 7 generated cases plus
the real trained Part 4 case (VGG16 features.27, validation sample 0).

main converts the trained export with hardware/tb/prepare_trained_vectors.py,
which also hashes the checkpoint and final_test.json; those stay on the training
server and are not in the repository. This script repeats every other check of
that converter on the committed export (artifacts/vectors/part4_trained_validation_0000):
all export file hashes, the export recovery gate, an independent integer
convolution that must equal psum_raw.txt / psum.txt, and all 1152 kernel
partials. It then requires each generated course file to be byte-identical to
the one recorded by the official conversion in
docs/results/part4/trained_vector_manifest.json, which did verify the
checkpoint (SHA-256 and 91.57% test accuracy).
"""
import argparse
import hashlib
import json
import math
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as c  # noqa: E402

sys.path.insert(0, str(c.DESIGN_ROOT / "hardware/tb"))
import prepare_trained_vectors as ptv  # noqa: E402
from generate_vectors import course_vectors_from_tensors, pack  # noqa: E402

EXPORT_DIR = c.DESIGN_ROOT / "artifacts/vectors/part4_trained_validation_0000"
OFFICIAL = c.DESIGN_ROOT / "docs/results/part4/trained_vector_manifest.json"
CASE = ptv.CASE_NAME


def sha256_repo(path):
    """SHA-256 of a file as Git stores it. A Windows checkout with core.autocrlf
    turns the exported LF text files into CRLF, so text files are hashed with
    CRLF folded back to LF; binary files (.npy) are hashed unchanged."""
    data = path.read_bytes()
    if path.suffix in (".txt", ".json"):
        data = data.replace(b"\r\n", b"\n")
    return hashlib.sha256(data).hexdigest()


def build_trained(case_dir):
    """Write <case_dir>/course/ for the trained case; return a provenance record."""
    export = json.loads((EXPORT_DIR / "manifest.json").read_text(encoding="utf-8"))
    official = json.loads(OFFICIAL.read_text(encoding="utf-8"))
    for name, meta in export["files"].items():
        ptv.require(sha256_repo(EXPORT_DIR / name) == meta["sha256"], f"export SHA-256 mismatch: {name}")
    ptv.require(sha256_repo(EXPORT_DIR / "manifest.json") == official["provenance"]["export_manifest_sha256"],
                "export manifest differs from the one used by the official conversion")
    rec = export["verification"]
    ptv.require(rec["passed"] and rec["fp32_numerical_gate_passed"]
                and math.isfinite(rec["maximum_absolute_error"]) and rec["maximum_absolute_error"] < 1e-5,
                "export did not pass the float32 recovery gate")
    specs = {"input.txt": (128, 0, 15), "weight.txt": (576, -7, 7),
             "psum_raw.txt": (128, -(1 << 31), (1 << 31) - 1), "psum.txt": (128, 0, (1 << 31) - 1),
             "kernel_psum.txt": (1152, -(1 << 31), (1 << 31) - 1)}
    d = {n: ptv.read_decimal(EXPORT_DIR / n, *s) for n, s in specs.items()}
    act = [[[d["input.txt"][ch * 16 + y * 4 + x] for x in range(4)] for y in range(4)] for ch in range(8)]
    wgt = [[[[d["weight.txt"][((ch * 8 + r) * 3 + ky) * 3 + kx] for kx in range(3)] for ky in range(3)]
            for r in range(8)] for ch in range(8)]
    # Raises unless the independent convolution equals the exported outputs.
    vectors = course_vectors_from_tensors(act, wgt, expected_raw=ptv.channel_first_words(d["psum_raw.txt"]),
                                          expected_relu=ptv.channel_first_words(d["psum.txt"]))
    kernel = vectors["kernel_psum.txt"][0]
    for tap in range(9):
        ky, kx = divmod(tap, 3)
        for y in range(4):
            for x in range(4):
                lanes = [d["kernel_psum.txt"][(tap * 8 + ch) * 16 + y * 4 + x] for ch in range(8)]
                ptv.require(kernel[tap * 36 + (y + ky) * 6 + x + kx] == pack(lanes, 32),
                            f"kernel partial mismatch tap={tap} y={y} x={x}")
    want = official["cases"][CASE]["files"]
    course = case_dir / "course"
    course.mkdir(parents=True, exist_ok=False)
    hashes = {}
    for name, (values, width) in vectors.items():
        p = course / name
        p.write_bytes((f"ECE284\nWIDTH_{width}\nDATA\n" + "".join(f"{v:0{width}b}\n" for v in values))
                      .encode("ascii"))
        hashes[name] = ptv.sha256(p)
        ptv.require(hashes[name] == want[f"course/{name}"]["sha256"],
                    f"course/{name} differs from the official trained conversion")
    ptv.require(len(hashes) == sum(k.startswith("course/") for k in want), "course file set differs")
    prov = official["provenance"]
    return {"case": CASE, "export_dir": c.rel(EXPORT_DIR), "official_manifest": c.rel(OFFICIAL),
            "export_files_verified": len(export["files"]), "course_files_match_official": len(hashes),
            "checkpoint_sha256_recorded": prov["checkpoint_sha256"],
            "test_accuracy_percent_recorded": prov["test_accuracy_percent"],
            "target_layer": prov["target_layer"], "sample": prov["sample"], "course_sha256": hashes}


def build_vector_dir(out):
    """Copy the generated cases and add the trained case; return (dir, record)."""
    src = c.DESIGN_ROOT / c.VECTOR_DIR
    names = c.read_cases(src / "cases.txt")
    out.mkdir(parents=True, exist_ok=False)
    for n in names:
        shutil.copytree(src / n, out / n)
    record = build_trained(out / CASE)
    (out / "cases.txt").write_text("".join(n + "\n" for n in names + [CASE]), encoding="ascii")
    return out, record


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    _, record = build_vector_dir(args.out)
    print(json.dumps({k: v for k, v in record.items() if k != "course_sha256"}, indent=1))
    print(f"AX_TRAINED_OK files={record['course_files_match_official']}")


if __name__ == "__main__":
    main()
