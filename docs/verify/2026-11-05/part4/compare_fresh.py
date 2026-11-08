"""Tie fresh CPU checkpoint exports to the exact stimuli audited/simulated today."""
from pathlib import Path
import hashlib
import json
import subprocess
import sys
import numpy as np

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[3]
fresh = OUT.parent / "part1"
old = ROOT / "Part1_VGGnet/artifacts/notebook_runs/20261031"
sha = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
samples = []
for i in range(3):
    name = f"sample_{i:05d}"
    current = fresh / name
    source = old / name
    fm = json.loads((current / "manifest.json").read_text())
    sm = json.loads((source / "manifest.json").read_text())
    assert fm["checkpoint"]["sha256"] == sm["checkpoint"]["sha256"]
    files = {}
    for filename in ("input.txt", "weight.txt", "psum.txt", "psum_raw.txt", "kernel_psum.txt",
                     "target_input.npy", "next_input.npy", "psum_recovered.npy"):
        a, b = current / filename, source / filename
        if filename.endswith(".npy"):
            first, second = np.load(a, allow_pickle=False), np.load(b, allow_pickle=False)
        else:
            first, second = np.loadtxt(a, dtype=np.int64), np.loadtxt(b, dtype=np.int64)
        equal = np.array_equal(first, second)
        same_bytes = a.read_bytes() == b.read_bytes()
        assert equal, f"{name}/{filename}: fresh tensor changed"
        assert same_bytes, f"{name}/{filename}: fresh bytes changed"
        files[filename] = {"tensor_equal": equal, "byte_equal": same_bytes, "sha256": sha(a), "values": int(first.size)}
    samples.append({"sample": name, "files": files,
                    "fresh_manifest_differs_expected": (current / "manifest.json").read_bytes() != (source / "manifest.json").read_bytes(),
                    "checkpoint_sha256": fm["checkpoint"]["sha256"],
                    "fresh_error": fm["verification"]["maximum_absolute_error"]})

target = OUT / "fresh-template-vectors"
cmd = [sys.executable, "-B", str(ROOT / "Part4_Verification/scripts/gen_template_vectors.py"),
       "--source-dir", str(fresh), "--out", str(target)]
p = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
(OUT / "fresh-generator.log").write_text("COMMAND " + json.dumps(cmd) + "\n" + p.stdout + p.stderr, encoding="utf-8")
assert p.returncode == 0, p.stdout + p.stderr
vectors = ROOT / "Part4_Verification/vectors/course-template-best"
vm = json.loads((vectors / "manifest.json").read_text())
matches = []
for name, sample in vm["samples"].items():
    for filename, expected_sha in sample["files_sha256"].items():
        assert sha(target / name / filename) == expected_sha
        matches.append(name + "/" + filename)
result = {"status": "PASS", "samples": samples, "fresh_template_files_byte_equal": len(matches),
          "fresh_generator_exit": p.returncode,
          "scope": "Part1 agent freshly exported CPU model outputs; all 24 source data files byte-identical and 60 freshly generated template files byte-identical to current RTL stimuli. Manifests differ due run metadata."}
(OUT / "fresh-linkage.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
print(json.dumps(result, indent=2))
