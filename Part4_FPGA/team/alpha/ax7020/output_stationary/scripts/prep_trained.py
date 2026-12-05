"""Build the 8-case vector folder for the output-stationary board test: the
branch's 7 generated cases plus the real trained Part 4 case (VGG16
features.27, validation sample 0) in the branch's output-stationary format.

Everything is taken from the pinned commit extracted to <src>: the export
(artifacts/vectors/part4_trained_validation_0000), the branch's converter
helpers (hardware/tb/prepare_trained_vectors.py, generate_vectors.py) and its
official conversion record (docs/results/part4/trained_vector_manifest.json).
The checkpoint is not in the repository, so its hash is not re-checked; every
other check of the branch's converter is repeated (export file hashes, recovery
gate, an independent integer convolution equal to psum_raw.txt / psum.txt, all
1152 kernel partials), and every generated course file must be byte-identical
to the one recorded by the official conversion, which verified the checkpoint.
"""
import importlib
import json
import math
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import os_common as c  # noqa: E402

EXPORT = "artifacts/vectors/part4_trained_validation_0000"
OFFICIAL = "docs/results/part4/trained_vector_manifest.json"


def build_trained(case_dir, src):
    sys.path.insert(0, str(src / "hardware/tb"))
    ptv = importlib.import_module("prepare_trained_vectors")
    gv = importlib.import_module("generate_vectors")
    export_dir = src / EXPORT
    export = json.loads((export_dir / "manifest.json").read_text(encoding="utf-8"))
    official = json.loads((src / OFFICIAL).read_text(encoding="utf-8"))
    case = ptv.CASE_NAME
    for name, meta in export["files"].items():
        ptv.require(c.sha256(export_dir / name) == meta["sha256"], f"export SHA-256 mismatch: {name}")
    ptv.require(c.sha256(export_dir / "manifest.json") == official["provenance"]["export_manifest_sha256"],
                "export manifest differs from the one used by the official conversion")
    rec = export["verification"]
    ptv.require(rec["passed"] and rec["fp32_numerical_gate_passed"]
                and math.isfinite(rec["maximum_absolute_error"]) and rec["maximum_absolute_error"] < 1e-5,
                "export did not pass the float32 recovery gate")
    specs = {"input.txt": (128, 0, 15), "weight.txt": (576, -7, 7),
             "psum_raw.txt": (128, -(1 << 31), (1 << 31) - 1), "psum.txt": (128, 0, (1 << 31) - 1),
             "kernel_psum.txt": (1152, -(1 << 31), (1 << 31) - 1)}
    d = {n: ptv.read_decimal(export_dir / n, *s) for n, s in specs.items()}
    act = [[[d["input.txt"][ch * 16 + y * 4 + x] for x in range(4)] for y in range(4)] for ch in range(8)]
    wgt = [[[[d["weight.txt"][((ch * 8 + r) * 3 + ky) * 3 + kx] for kx in range(3)] for ky in range(3)]
            for r in range(8)] for ch in range(8)]
    # Raises unless the independent computation equals the exported outputs.
    vectors = gv.course_vectors_from_tensors(act, wgt, expected_raw=ptv.channel_first_words(d["psum_raw.txt"]),
                                             expected_relu=ptv.channel_first_words(d["psum.txt"]))
    kernel = vectors["kernel_psum.txt"][0]
    for tap in range(9):                       # output-stationary layout: tap*16 + pixel
        for y in range(4):
            for x in range(4):
                lanes = [d["kernel_psum.txt"][(tap * 8 + ch) * 16 + y * 4 + x] for ch in range(8)]
                ptv.require(kernel[tap * 16 + y * 4 + x] == gv.pack(lanes, 32),
                            f"kernel partial mismatch tap={tap} y={y} x={x}")
    want = official["cases"][case]["files"]
    course = case_dir / "course"
    course.mkdir(parents=True, exist_ok=False)
    hashes = {}
    for name, (values, width) in vectors.items():
        p = course / name
        p.write_bytes((f"ECE284\nWIDTH_{width}\nDATA\n" + "".join(f"{v:0{width}b}\n" for v in values))
                      .encode("ascii"))
        hashes[name] = c.sha256(p)
        ptv.require(hashes[name] == want[f"course/{name}"]["sha256"],
                    f"course/{name} differs from the official trained conversion")
    ptv.require(len(hashes) == sum(k.startswith("course/") for k in want), "course file set differs")
    prov = official["provenance"]
    return {"case": case, "source_commit": c.COMMIT, "export_dir": EXPORT, "official_manifest": OFFICIAL,
            "export_files_verified": len(export["files"]), "course_files_match_official": len(hashes),
            "checkpoint_sha256_recorded": prov["checkpoint_sha256"],
            "test_accuracy_percent_recorded": prov["test_accuracy_percent"],
            "target_layer": prov["target_layer"], "course_sha256": hashes}


def build_vector_dir(out, src):
    """Copy the branch's generated cases and add the trained case; return (dir, record)."""
    vec = src / c.VECTOR_DIR
    names = c.read_cases(vec / "cases.txt")
    out.mkdir(parents=True, exist_ok=False)
    for n in names:
        shutil.copytree(vec / n, out / n)
    record = build_trained(out / "trained_validation_0000", src)
    (out / "cases.txt").write_text("".join(n + "\n" for n in names + [record["case"]]), encoding="ascii")
    return out, record
