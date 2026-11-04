"""Evaluate a selected checkpoint without using the test set for model selection."""

from __future__ import annotations

import argparse
from copy import deepcopy
from datetime import datetime
import json
from pathlib import Path
from zoneinfo import ZoneInfo

from software.quantization import LearnedStepQuantizer
from software.training.common import (
    evaluate_loader, file_sha256, get_device, load_checkpoint_model,
    make_datasets, make_loader, seed_everything, write_json,
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkpoint", required=True)
    parser.add_argument("--data-root", help="Override the checkpoint's dataset root.")
    parser.add_argument("--download", action="store_true")
    parser.add_argument("--split", choices=("validation", "test"), default="validation")
    parser.add_argument("--batch-size", type=int, default=128)
    parser.add_argument("--device", default="auto")
    parser.add_argument("--max-batches", type=int, help="Execution check only; report if the split is incomplete.")
    parser.add_argument("--synthetic", action="store_true", help="Generated samples, not a real accuracy measurement.")
    parser.add_argument("--output", help="JSON result path; default: checkpoint directory/evaluation_SPLIT.json.")
    parser.add_argument("--require-accuracy", action="store_true", help="Exit nonzero unless the full real-test QAT accuracy is strictly greater than 90%%.")
    args = parser.parse_args()
    device = get_device(args.device)
    model, checkpoint = load_checkpoint_model(args.checkpoint, device=device)
    config = deepcopy(checkpoint.get("config", {}))
    config.setdefault("data", {})
    if args.data_root:
        config["data"]["root"] = args.data_root
    seed_everything(int(config.get("seed", 284)))
    datasets = make_datasets(config, download=args.download, synthetic=args.synthetic)
    loader = make_loader(
        datasets[args.split], batch_size=args.batch_size, shuffle=False,
        workers=int(config["data"].get("num_workers", 0)), device=device,
    )
    metrics = evaluate_loader(model, loader, device, max_batches=args.max_batches)
    quantizers = [module for module in model.modules() if isinstance(module, LearnedStepQuantizer)]
    quantized = bool(quantizers) and all(module.bits == 4 and module.enabled for module in quantizers)
    shape_ok = model.target_conv.in_channels == model.target_conv.out_channels == 8
    real_test = not args.synthetic and args.split == "test" and metrics["full_dataset"] and metrics["samples"] == 10000
    eligible = bool(real_test and model.squeezed and model.qat and quantized and shape_ok)
    result = {
        "created_at": datetime.now(ZoneInfo("America/Los_Angeles")).isoformat(timespec="seconds"),
        "checkpoint": str(args.checkpoint), "checkpoint_sha256": file_sha256(args.checkpoint),
        "device": str(device), "model_dtype": "float32", "split": args.split,
        "synthetic": args.synthetic, "architecture": model.architecture_config(),
        "metrics": metrics,
        "acceptance": {
            "eligible_full_real_test_w4a4_squeezed_model": eligible,
            "required_accuracy_percent_strictly_greater_than": 90.0,
            "accuracy_pass": bool(eligible and metrics["accuracy"] > 90.0),
            "layer_recovery_verified": False,
            "note": "Part 1 also requires a separate integer-recovery pre-hook comparison below 1e-5.",
        },
    }
    output = Path(args.output) if args.output else Path(args.checkpoint).parent / f"evaluation_{args.split}.json"
    write_json(output, result)
    print(json.dumps(result, indent=2), flush=True)
    if args.require_accuracy and not result["acceptance"]["accuracy_pass"]:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
