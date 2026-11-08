"""Audit the exact committed byte stream without changing checkout line endings."""
from pathlib import Path
import hashlib
import json
import subprocess
import sys

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[3]
sys.path.insert(0, str(ROOT))
from Part4_Verification.scripts.verify_course_vgg import preflight


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


snapshot = OUT / "git-raw-blob-snapshot"
snapshot.mkdir()
paths = ["Part1_VGGnet/artifacts/notebook_runs/20261031", "Part4_Verification/vectors/vgg-one-epoch",
         "Part4_Verification/vectors/course-template-best"]
files = subprocess.check_output(["git", "ls-tree", "-r", "--name-only", "HEAD", "--", *paths], cwd=ROOT, text=True).splitlines()
for filename in files:
    target = (snapshot / filename).resolve()
    assert target.is_relative_to(snapshot.resolve())
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(subprocess.check_output(["git", "cat-file", "blob", "HEAD:" + filename], cwd=ROOT))

source = snapshot / paths[0]
cmd = [sys.executable, "-B", str(ROOT / "Part4_Verification/scripts/gen_template_vectors.py"),
       "--source-dir", str(source), "--out", str(OUT / "git-raw-blob-regenerated")]
generated = subprocess.run(cmd, cwd=ROOT, text=True, capture_output=True)
(OUT / "git-blob-generator.log").write_text("COMMAND " + json.dumps(cmd) + "\n" + generated.stdout + generated.stderr, encoding="utf-8")
try:
    preflight(snapshot / paths[1] / "manifest.json")
    old_preflight = {"status": "PASS"}
except Exception as error:
    old_preflight = {"status": "FAIL", "error_type": type(error).__name__, "error": str(error)}

original = ROOT / paths[2]
regenerated = OUT / "regenerated-vectors"
original_manifest = json.loads((original / "manifest.json").read_text())
template_blob_mismatches = []
regeneration_mismatches = []
count = 0
for name, sample in original_manifest["samples"].items():
    for filename, expected in sample["files_sha256"].items():
        count += 1
        if sha(snapshot / paths[2] / name / filename) != expected:
            template_blob_mismatches.append(f"{name}/{filename}")
        if sha(regenerated / name / filename) != expected:
            regeneration_mismatches.append(f"{name}/{filename}")

sample = "sample_00000"
source_manifest = json.loads((source / sample / "manifest.json").read_text())
file_info = {}
for filename in ("input.txt", "weight.txt", "psum.txt", "psum_raw.txt", "kernel_psum.txt"):
    disk = ROOT / paths[0] / sample / filename
    blob = source / sample / filename
    file_info[filename] = {"manifest_sha": source_manifest["files"][filename]["sha256"],
                           "working_tree_sha": sha(disk), "committed_blob_sha": sha(blob),
                           "working_crlf": disk.read_bytes().count(b"\r\n"), "blob_crlf": blob.read_bytes().count(b"\r\n"),
                           "equal_after_lf_normalization": disk.read_bytes().replace(b"\r\n", b"\n") == blob.read_bytes()}

result = {"current_working_tree_regeneration": {"files": count, "byte_mismatches": regeneration_mismatches},
          "committed_template_vectors": {"files": count, "byte_mismatches": template_blob_mismatches},
          "committed_native_generator": {"exit": generated.returncode, "stdout": generated.stdout, "stderr": generated.stderr},
          "committed_historical_vector_preflight": old_preflight, "native_sample_0_line_endings": file_info,
          "method": "git cat-file blob HEAD:path: exact committed blobs; simulates an LF checkout without changing source or Git config"}
(OUT / "audit-portability.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
print(json.dumps(result, indent=2))
