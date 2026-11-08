"""Read-only Part1 audit; all persistent outputs stay beside this script."""
from __future__ import annotations

import ast
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import platform
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from zipfile import ZipFile

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[3]
PART = ROOT / "Part1_VGGnet"
RUN = PART / "artifacts/runs/vgg16_qat_w4a4_20261031_011045"
sys.path.insert(0, str(PART))


def sha(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def dump(name, value):
    (OUT / name).write_text(json.dumps(value, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def command(name, args, cwd=PART):
    started = time.monotonic()
    print(f"START {name}", flush=True)
    with (OUT / f"{name}.log").open("w", encoding="utf-8") as f:
        proc = subprocess.run(args, cwd=cwd, stdout=f, stderr=subprocess.STDOUT, text=True)
    row = {"name": name, "args": list(map(str, args)), "cwd": str(cwd), "log": str(OUT / f"{name}.log"), "returncode": proc.returncode, "elapsed_seconds": time.monotonic() - started}
    commands.append(row)
    dump("commands.json", commands)
    print(f"END {name} rc={proc.returncode} seconds={row['elapsed_seconds']:.2f}", flush=True)
    if proc.returncode:
        raise RuntimeError(f"{name} failed; inspect {name}.log")


commands = []
dump("started.json", {"utc": datetime.now(timezone.utc).isoformat(), "python": sys.executable, "platform": platform.platform(), "scope": "Read-only Part1 audit; no training, no optimizer steps, no test inference"})

import numpy as np
import torch
import torchvision
from torch import nn
from software.quantization import LearnedStepQuantizer, QuantConv2d, QuantLinear
from software.training.common import load_checkpoint_model, read_checkpoint, make_datasets

torch.set_num_threads(2)
best_path, last_path = RUN / "best.pt", RUN / "last.pt"
before = {str(p.relative_to(ROOT)): sha(p) for p in list(PART.rglob("*.py")) + list(PART.rglob("*.ipynb")) + list(RUN.glob("*")) if p.is_file()}
dump("hashes_before.json", before)
head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
model, ckpt = load_checkpoint_model(best_path, device="cpu")
last = read_checkpoint(last_path)
recorded = json.loads((RUN / "run.json").read_text())
metrics = [json.loads(line) for line in (RUN / "metrics.jsonl").read_text().splitlines() if line.strip()]
old_test_path = RUN / "evaluation_test.json"
old_test = json.loads(old_test_path.read_text())
source_hashes = []
for name, expected in recorded["provenance"]["source_sha256"].items():
    actual = sha(PART / name)
    source_hashes.append({"path": name, "recorded": expected, "current": actual, "match": expected == actual})

config = deepcopy(ckpt["config"])
config["data"]["root"] = str(PART / "data")
datasets = make_datasets(config, download=False, synthetic=False)
train_idx, val_idx = set(datasets["train"].indices), set(datasets["validation"].indices)
docx = ROOT / "ECE 284 Final Project要求.docx"
with ZipFile(docx) as z:
    doc = ET.fromstring(z.read("word/document.xml"))
ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
paragraphs = ["".join(p.itertext()) for p in doc.findall(".//w:p", ns)]
relevant = [{"paragraph": i, "text": text} for i, text in enumerate(paragraphs) if any(k in text.lower() for k in ["part 1", "90%", "quant", "1e-", "batch", "8 to 8", "8 input", "pre-hook", "prehook", "recovered"])]
dump("requirements_excerpt.json", {"docx": str(docx), "sha256": sha(docx), "paragraphs": relevant})

quant_rows = []
handles = []
for name, quant in model.named_modules():
    if isinstance(quant, LearnedStepQuantizer):
        def hook(module, args, output, name=name):
            codes = module.integer(args[0])
            expected = codes.to(output.dtype) * module.scale.detach()
            quant_rows.append({"name": name, "bits": module.bits, "enabled": module.enabled, "observer_enabled": module.observer_enabled, "initialized": bool(module.initialized), "signed": module.signed, "qmin": module.qmin, "qmax": module.qmax, "observed_min": int(codes.min()), "observed_max": int(codes.max()), "distinct_codes": int(torch.unique(codes).numel()), "forward_equals_integer_codes_times_scale": bool(torch.equal(output, expected)), "max_forward_grid_error": float((output - expected).abs().max()), "max_change_from_unquantized_input": float((output - args[0]).abs().max()), "scale": float(module.scale.detach())})
        handles.append(quant.register_forward_hook(hook))
state_before = {k: v.clone() for k, v in model.state_dict().items()}
with torch.inference_mode():
    logits = model(datasets["validation"][0][0].unsqueeze(0))
for handle in handles:
    handle.remove()
state_unchanged = all(torch.equal(v, model.state_dict()[k]) for k, v in state_before.items())

audit = {
    "head": head,
    "environment": {"python": sys.version, "torch": torch.__version__, "torchvision": torchvision.__version__, "numpy": np.__version__, "cuda_available": torch.cuda.is_available(), "cuda_device": torch.cuda.get_device_name(0) if torch.cuda.is_available() else None},
    "checkpoint": {"path": str(best_path), "sha256": sha(best_path), "expected_hash_matches": sha(best_path) == "cff2ffd760d19baa81150bf85ad7c92f4207938f6af36553b16fb323e1f61160", "best_epoch": ckpt["epoch"], "best_val_accuracy": ckpt["best_val_accuracy"], "last_path": str(last_path), "last_sha256": sha(last_path), "last_epoch": last["epoch"]},
    "training_log": {"path": str(RUN / "metrics.jsonl"), "sha256": sha(RUN / "metrics.jsonl"), "records": len(metrics), "epochs_contiguous_1_to_200": [r["epoch"] for r in metrics] == list(range(1, 201)), "best_epoch_by_validation": max(metrics, key=lambda r: r["validation"]["accuracy"])["epoch"], "max_validation_accuracy": max(r["validation"]["accuracy"] for r in metrics), "last_validation_accuracy": metrics[-1]["validation"]["accuracy"], "all_train_sample_counts": sorted({r["train"]["samples"] for r in metrics}), "all_validation_sample_counts": sorted({r["validation"]["samples"] for r in metrics}), "test_metric_keys": sorted({key for r in metrics for key in r if "test" in key.lower()}), "run_metadata": recorded["metadata"]},
    "source_provenance": source_hashes,
    "splits": {"sizes": {k: len(v) for k,v in datasets.items()}, "train_validation_overlap": len(train_idx & val_idx), "train_validation_union": len(train_idx | val_idx), "validation_global_indices_first_three": datasets["validation"].indices[:3], "train_transform": repr(datasets["train"].dataset.transform), "validation_transform": repr(datasets["validation"].dataset.transform), "test_source_train_flag": datasets["test"].train},
    "model": {"target": model.target_layer, "next": model.next_layer_name, "target_weight_shape": list(model.target_conv.weight.shape), "target_bias": model.target_conv.bias is not None, "target_stride": list(model.target_conv.stride), "target_padding": list(model.target_conv.padding), "after_target": type(model.features[28]).__name__, "after_identity": type(model.features[29]).__name__, "convolution_count": sum(isinstance(m, QuantConv2d) for m in model.modules()), "linear_count": sum(isinstance(m, QuantLinear) for m in model.modules()), "quantizers_called": len(quant_rows), "all_28_forward_quantizers_w4a4": len(quant_rows) == 28 and all(q["bits"] == 4 and q["enabled"] and q["forward_equals_integer_codes_times_scale"] for q in quant_rows), "all_28_actually_change_values": all(q["max_change_from_unquantized_input"] > 0 for q in quant_rows), "state_unchanged_by_forward": state_unchanged, "logit_shape": list(logits.shape)},
    "forward_quantizers": quant_rows,
    "historical_test": {"path": str(old_test_path), "report_sha256": sha(old_test_path), "checkpoint_hash_matches_current": old_test["checkpoint_sha256"] == sha(best_path), "metrics": old_test["metrics"], "acceptance": old_test["acceptance"], "fresh_test_inference_run": False},
}
dump("audit.json", audit)
print("AUDIT metadata and real forward hooks complete", flush=True)

unit_code = "import torch, unittest; torch.set_num_threads(2); names=['verification.tests.test_qat','verification.tests.test_training.CalibrationTests.test_fresh_qat_uses_training_batchnorm_distribution','verification.tests.test_training.CalibrationTests.test_calibration_failure_disables_observers_and_restores_mode']; suite=unittest.TestLoader().loadTestsFromNames(names); result=unittest.TextTestRunner(verbosity=2).run(suite); raise SystemExit(not result.wasSuccessful())"
command("unittest", [sys.executable, "-B", "-c", unit_code])
device = "cuda" if torch.cuda.is_available() else "cpu"
command("validation", [sys.executable, "-B", "-m", "software.training.evaluate", "--checkpoint", str(best_path), "--data-root", str(PART / "data"), "--split", "validation", "--device", device, "--output", str(OUT / "validation.json")])
for index in range(3):
    command(f"export_sample{index}", [sys.executable, "-B", "-m", "software.export.export_layer", "--checkpoint", str(best_path), "--data-root", str(PART / "data"), "--split", "validation", "--sample-index", str(index), "--output-dir", str(OUT / f"sample_{index:05d}")])

after = {name: sha(ROOT / name) for name in before}
dump("hashes_after.json", after)
dump("completion.json", {"finished_utc": datetime.now(timezone.utc).isoformat(), "source_checkpoint_log_notebook_hashes_unchanged": before == after, "changed_files": [name for name in before if before[name] != after[name]], "commands_completed": len(commands), "all_commands_pass": all(row["returncode"] == 0 for row in commands), "training_invoked": False, "optimizer_steps": 0, "test_inference_invoked": False})
print("COMPLETE: Part1 audit, units, full validation, and three exports finished", flush=True)
