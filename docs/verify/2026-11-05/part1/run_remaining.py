"""Continue after sandbox Temp failure, preserving initial failed logs."""
from pathlib import Path
import json
import subprocess
import sys
import time
import hashlib
from datetime import datetime, timezone

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[3]
PART = ROOT / "Part1_VGGnet"
BEST = PART / "artifacts/runs/vgg16_qat_w4a4_20261031_011045/best.pt"
commands = json.loads((OUT / "commands.json").read_text())

def command(name, args):
    print(f"START {name}", flush=True)
    start = time.monotonic()
    with (OUT / f"{name}.log").open("w", encoding="utf-8") as log:
        proc = subprocess.run(args, cwd=PART, stdout=log, stderr=subprocess.STDOUT)
    commands.append({"name": name, "args": args, "cwd": str(PART), "log": str(OUT / f"{name}.log"), "returncode": proc.returncode, "elapsed_seconds": time.monotonic() - start})
    (OUT / "commands.json").write_text(json.dumps(commands, indent=2) + "\n")
    print(f"END {name} rc={proc.returncode}", flush=True)

temp_root = OUT / "temporary_test_files"
temp_root.mkdir(exist_ok=False)
assert temp_root.resolve().is_relative_to(OUT)
unit_code = "import torch,unittest,tempfile,sys; tempfile.tempdir=sys.argv[1]; torch.set_num_threads(2); names=['verification.tests.test_qat.QuantizationTests.test_native_checkpoint_export_and_vector_replay','verification.tests.test_qat.QuantizationTests.test_float64_diagnostic_cannot_hide_float32_failure_or_different_codes']; result=unittest.TextTestRunner(verbosity=2).run(unittest.TestLoader().loadTestsFromNames(names)); raise SystemExit(not result.wasSuccessful())"
command("unittest_temp_retry", [sys.executable, "-B", "-c", unit_code, str(temp_root)])
command("validation", [sys.executable, "-B", "-m", "software.training.evaluate", "--checkpoint", str(BEST), "--data-root", str(PART / "data"), "--split", "validation", "--device", "cuda", "--output", str(OUT / "validation.json")])
for index in range(3):
    command(f"export_sample{index}", [sys.executable, "-B", "-m", "software.export.export_layer", "--checkpoint", str(BEST), "--data-root", str(PART / "data"), "--split", "validation", "--sample-index", str(index), "--output-dir", str(OUT / f"sample_{index:05d}")])

def sha(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda:f.read(1024*1024), b""):
            h.update(chunk)
    return h.hexdigest()

before = json.loads((OUT / "hashes_before.json").read_text())
after = {name: sha(ROOT / name) for name in before}
(OUT / "hashes_after.json").write_text(json.dumps(after, indent=2) + "\n")
completion = {"finished_utc": datetime.now(timezone.utc).isoformat(), "source_checkpoint_log_notebook_hashes_unchanged": before == after, "changed_files": [name for name in before if before[name] != after[name]], "commands_completed": len(commands), "remaining_commands_pass": all(r["returncode"] == 0 for r in commands[1:]), "initial_unit_error": "2 errors caused by torch.save access denied in sandbox-managed Temp; retried only those tests in audit-local directory", "training_invoked": False, "optimizer_steps": 0, "test_inference_invoked": False}
(OUT / "completion.json").write_text(json.dumps(completion, indent=2) + "\n")
print("COMPLETE", flush=True)
