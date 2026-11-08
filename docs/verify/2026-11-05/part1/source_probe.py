"""Reproduce the notebook provenance gate without running notebook mutations."""
import ast
import difflib
import hashlib
import json
from pathlib import Path, PureWindowsPath
import sys

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[3] / "Part1_VGGnet"
OLD = Path(r"C:\Users\Admin\Downloads\ece284-final-project-main")
sys.path.insert(0, str(ROOT))
from software.training.common import file_sha256, read_checkpoint

checkpoint = read_checkpoint(ROOT / "artifacts/runs/vgg16_qat_w4a4_20261031_011045/best.pt")
notebook = json.loads((ROOT / "ECE284_Part1.ipynb").read_text(encoding="utf-8"))
nodes = ast.parse("".join(notebook["cells"][3]["source"])).body
function = next(node for node in nodes if isinstance(node, ast.FunctionDef) and node.name == "source_check")
scope = {"ROOT": ROOT, "PureWindowsPath": PureWindowsPath, "file_sha256": file_sha256}
exec(compile(ast.Module(body=[function], type_ignores=[]), str(ROOT / "ECE284_Part1.ipynb") + ":cell3", "exec"), scope)
try:
    count = scope["source_check"](checkpoint)
    notebook_result = {"passed": True, "count": count}
except Exception as error:
    notebook_result = {"passed": False, "exception_type": type(error).__name__, "exception_message": str(error)}

rows, diffs = [], []
for name, expected in checkpoint["provenance"]["source_sha256"].items():
    path = ROOT / name
    raw = path.read_bytes()
    lf = raw.replace(b"\r\n", b"\n")
    row = {"path": name, "checkpoint_recorded_sha256": expected, "raw_sha256": hashlib.sha256(raw).hexdigest(), "lf_normalized_sha256": hashlib.sha256(lf).hexdigest(), "raw_matches": hashlib.sha256(raw).hexdigest() == expected, "lf_normalized_matches": hashlib.sha256(lf).hexdigest() == expected}
    if not row["lf_normalized_matches"]:
        original = OLD / name
        original_bytes = original.read_bytes()
        old_text = original_bytes.decode("utf-8")
        current_text = lf.decode("utf-8")
        original_matches = hashlib.sha256(original_bytes).hexdigest() == expected
        row.update({"original_path": str(original), "original_sha256": hashlib.sha256(original_bytes).hexdigest(), "original_matches_recorded": original_matches, "python_ast_equal_to_hash_matched_original": original_matches and ast.dump(ast.parse(old_text), include_attributes=False) == ast.dump(ast.parse(current_text), include_attributes=False)})
        diffs.extend(difflib.unified_diff(old_text.splitlines(keepends=True), current_text.splitlines(keepends=True), fromfile=str(original), tofile=str(path)))
    rows.append(row)
result = {"notebook": str(ROOT / "ECE284_Part1.ipynb"), "cell_index": 3, "function": "source_check", "call_cell_index": 7, "notebook_probe": notebook_result, "raw_matches": sum(r["raw_matches"] for r in rows), "lf_normalized_matches": sum(r["lf_normalized_matches"] for r in rows), "all_source_semantically_linked_to_recorded_training": all(r["lf_normalized_matches"] or r.get("python_ast_equal_to_hash_matched_original", False) for r in rows), "files": rows}
(OUT / "source_provenance.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
(OUT / "source_provenance.diff").write_text("".join(diffs), encoding="utf-8")
print(json.dumps(result, indent=2))
