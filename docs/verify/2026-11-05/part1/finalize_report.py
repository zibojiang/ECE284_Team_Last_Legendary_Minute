"""Aggregate evidence without changing any project inputs."""
from pathlib import Path
from datetime import datetime, timezone
import hashlib
import json
import sys

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[3]
PART = ROOT / "Part1_VGGnet"
sys.path.insert(0, str(PART))
import numpy as np
from software.training.common import read_checkpoint

def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))

def sha(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda:f.read(1024*1024), b""):
            h.update(chunk)
    return h.hexdigest()

audit = load(OUT / "audit.json")
source = load(OUT / "source_provenance.json")
validation = load(OUT / "validation.json")
completion = load(OUT / "completion.json")
run = PART / "artifacts/runs/vgg16_qat_w4a4_20261031_011045"
history = [json.loads(line) for line in (run / "metrics.jsonl").read_text().splitlines()]
best, last = read_checkpoint(run / "best.pt"), read_checkpoint(run / "last.pt")
history_checks = {"best_embedded_history_matches_first_178_log_records": best["history"] == history[:178], "last_embedded_history_matches_all_200_log_records": last["history"] == history, "best_metadata_is_log_selected_best": best["epoch"] == best["best_epoch"] == last["best_epoch"] == 178 and best["best_val_accuracy"] == last["best_val_accuracy"] == 91.96, "all_training_and_validation_records_full_dataset": all(r[s]["full_dataset"] for r in history for s in ("train", "validation"))}
samples = []
for index in range(3):
    sample = OUT / f"sample_{index:05d}"
    manifest = load(sample / "manifest.json")
    recovered = np.load(sample / "psum_recovered.npy", allow_pickle=False)
    hooked = np.load(sample / "next_input.npy", allow_pickle=False)
    samples.append({"validation_position": index, "cifar_train_global_index": audit["splits"]["validation_global_indices_first_three"][index], "manifest": str(sample / "manifest.json"), "manifest_sha256": sha(sample / "manifest.json"), "checkpoint_hash_matches": manifest["checkpoint"]["sha256"] == audit["checkpoint"]["sha256"], "all_export_file_hashes_match": all(sha(sample / p) == item["sha256"] for p,item in manifest["files"].items()), "output_values": int(hooked.size), "maximum_absolute_error": float(np.max(np.abs(recovered - hooked.astype(np.float64)))), "fp32_numerical_gate_passed": manifest["verification"]["fp32_numerical_gate_passed"], "strict_less_than_1e_5": float(np.max(np.abs(recovered - hooked.astype(np.float64)))) < 1e-5})
dataset_hashes = {str(p.relative_to(ROOT)): sha(p) for p in (PART / "data/cifar-10-batches-py").glob("*") if p.is_file()}
(OUT / "dataset_hashes.json").write_text(json.dumps(dataset_hashes, indent=2) + "\n")
findings = [{"id": "P1-NOTEBOOK-001", "priority": 1, "title": "Default notebook verify stops at byte-sensitive provenance check", "file": str(PART / "ECE284_Part1.ipynb"), "line": 164, "end_line": 165, "call_line": 311, "evidence": source["notebook_probe"], "impact": "Documented Run All entrypoint cannot reach its model checks, accuracy evaluation, exports, or final verdict on this checked-out tree.", "cause": "All 12 files are CRLF while checkpoint hashes use LF. After normalizing line endings, 10 match; uniform.py and train.py additionally contain only comments/formatting changes, with ASTs identical to original files whose raw hashes match checkpoint provenance.", "source_semantic_change_detected": False, "reproduction_script": str(OUT / "source_probe.py"), "evidence_json": str(OUT / "source_provenance.json"), "fix_applied": False}]
result = {
    "part": "Part1", "status": "NUMERICAL_AND_MODEL_PASS_NOTEBOOK_ENTRYPOINT_FAIL", "finished_utc": datetime.now(timezone.utc).isoformat(), "head": audit["head"],
    "checkpoint": audit["checkpoint"], "model": audit["model"], "validation_fresh": validation["metrics"], "validation_runs": 1,
    "test_historical_only": audit["historical_test"], "test_runs_this_audit": 0,
    "unit_tests": {"distinct_tests": 13, "passed": 13, "initial_passed": 11, "initial_environment_errors": 2, "retry_passed": 2, "initial_log": str(OUT / "unittest.log"), "retry_log": str(OUT / "unittest_temp_retry.log"), "skipped": [{"test": "CalibrationTests.test_resume_repairs_best_checkpoint_after_interrupted_save", "reason": "Calls run_training and optimizer steps; excluded by no-training instruction."}]},
    "splits": audit["splits"], "training_log": audit["training_log"], "checkpoint_history_checks": history_checks,
    "samples": samples, "maximum_absolute_error": max(r["maximum_absolute_error"] for r in samples), "recovery_values_checked": sum(r["output_values"] for r in samples),
    "source_provenance": {"raw_matches": source["raw_matches"], "lf_normalized_matches": source["lf_normalized_matches"], "all_12_semantically_linked": source["all_source_semantically_linked_to_recorded_training"], "evidence": str(OUT / "source_provenance.json")},
    "findings": findings, "commands": load(OUT / "commands.json"), "completion": completion,
    "limitations": ["Full test accuracy 91.79% is historical evidence linked to the unchanged checkpoint and semantically unchanged source; test inference was not repeated.", "Notebook Run All was not executed because the exact source_check function deterministically fails; direct CLI validation and exports were independently run.", "No training or resume execution was performed, including the unit test that trains synthetic batches.", "Three fixed validation samples establish sampled layer recovery only, not all possible inputs or RTL behavior.", "Initial sandbox-managed Temp rejected torch.save; only affected tests were repeated using an audit-local temp directory.", "No fixes, commits, pushes, latest reports, existing weights, existing vectors, or source changes were made."],
    "evidence": {"requirements": str(OUT / "requirements_excerpt.json"), "dataset_hashes": str(OUT / "dataset_hashes.json"), "input_hashes_before": str(OUT / "hashes_before.json"), "input_hashes_after": str(OUT / "hashes_after.json")},
}
(OUT / "result.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
report = """# Part1 audit — 2026-11-05

Model/numerical checks pass; the documented notebook **Run All fails** on this checkout.

## Finding

- **P1 — Notebook provenance gate rejects the current checkout** (`Part1_VGGnet/ECE284_Part1.ipynb:164–165`, invoked at line 311). Executing its exact `source_check` function raises `ValueError: Source does not match the checkpoint: software\\__init__.py`. All 12 byte hashes differ because checkout uses CRLF; after LF normalization 10 match. The other two (`uniform.py`, `train.py`) differ only in comments/formatting: both ASTs equal original files whose SHA256 matches the checkpoint. This blocks the default notebook before model checks/evaluation/export even though direct commands pass. No fix applied. Evidence: `source_provenance.json`, `source_provenance.diff`, `source_probe.log`.

## Measured results

- HEAD `01907130f849d750bd48e9973ed78ad3b3737d19`; best SHA256 `cff2ffd760d19baa81150bf85ad7c92f4207938f6af36553b16fb323e1f61160` unchanged.
- Fresh full validation, one CUDA run: **4598/5000 = 91.96%**. `accuracy_pass=false` in the native validation JSON is intentional: that flag applies only to full test.
- Actual forward hooks: **28/28** enabled W4A4 quantizers execute, each changes its input and exactly equals integer codes × scale. Target `features.27` is `[8,8,3,3]`, bias-free; `features.28=Identity`, `features.29=ReLU`; forward leaves model state unchanged.
- Three fresh fixed validation positions 0/1/2 (CIFAR training indices 16780/11584/32934), real next-layer prehook: errors **3.148572318e-7 / 5.681421271e-7 / 2.143024744e-7**, all strictly <1e-5; 384 output values. All exported file hashes verified.
- **13/13 distinct unit tests pass**. First pass: 11 pass and 2 environment errors from denied `torch.save` in sandbox Temp; only those 2 reran and passed in an audit-local temp directory. The synthetic resume/training test was excluded.
- Training evidence: 200 contiguous full-data epochs, 45,000/5,000 disjoint train/validation images, best epoch 178 at 91.96%, last epoch 200 at 91.50%; best/last embedded histories exactly match logs. No test-set metric enters model selection.
- Test **9179/10000 = 91.79%** is **historical**, linked by current checkpoint hash and verified source semantic equivalence; no test inference was repeated.

## Scope and evidence

`result.json` contains all findings, command arguments, log paths, counts and limits. `audit.json` includes per-quantizer forward observations. `validation.json` and `sample_00000`–`sample_00002` are fresh outputs. Source/checkpoint/log/notebook before/after hashes match. All audit sessions ended; no training, optimizer steps, fixes, commits or pushes were performed. Initial process inventory was sandbox-limited; process completion here refers to this audit's own recorded sessions.

The current requirements DOCX SHA256 is `e8b5eb5404286c6039ba96db8bde6ca7ec27c8ecfa6eec93944a1ec03ff9e893`; Part1 requires W4A4, >90%, 8→8/no following BN and true next-prehook comparison. Body error threshold is <1e-5; success text also lists <1e-3. This audit applies the stricter threshold. No claims about RTL or final packaging are made here.
"""
(OUT / "findings.md").write_text(report, encoding="utf-8")
print(json.dumps({"result": str(OUT / "result.json"), "findings": str(OUT / "findings.md"), "history_checks": history_checks, "max_error": result["maximum_absolute_error"], "outputs_checked": result["recovery_values_checked"]}, indent=2))
