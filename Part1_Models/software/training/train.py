"""Train W4A4 VGG16 from random weights using CIFAR-10 class labels."""

from __future__ import annotations

import argparse
from copy import deepcopy
from datetime import datetime
import json
import math
from pathlib import Path
import platform
import subprocess
import time
from zoneinfo import ZoneInfo

import torch
from torch import nn
from torch.nn import functional as F

from software.models.vgg import build_model
from software.quantization import LearnedStepQuantizer
from software.training.common import (
    capture_rng_state, checkpoint_state_dict, evaluate_loader, file_sha256,
    get_device, load_config, make_datasets, make_loader,
    read_checkpoint, restore_rng_state, save_checkpoint, seed_everything, write_json,
)


def _validate_config(config: dict) -> None:
    unknown = set(config) - {"experiment", "seed", "model", "data", "training"}
    if unknown:
        raise ValueError(f"Unknown configuration fields: {sorted(unknown)}")
    for section in ("model", "data", "training"):
        if not isinstance(config.get(section), dict):
            raise ValueError(f"Configuration requires a '{section}' object.")
    settings = config["training"]
    unknown = set(settings) - {
        "epochs", "batch_size", "lr", "momentum", "weight_decay",
        "warmup_epochs", "min_lr", "gradient_clip_norm", "observer_batches",
        "freeze_bn_epoch",
    }
    if unknown:
        raise ValueError(f"Unknown training configuration fields: {sorted(unknown)}")
    if int(settings["epochs"]) < 1 or int(settings["batch_size"]) < 1:
        raise ValueError("epochs and batch_size must be positive.")
    if float(settings["lr"]) <= 0 or float(settings.get("weight_decay", 0)) < 0:
        raise ValueError("lr must be positive and weight_decay nonnegative.")
    if not 0 <= int(settings.get("warmup_epochs", 0)) < int(settings["epochs"]):
        raise ValueError("warmup_epochs must be nonnegative and less than epochs.")
    if not 0 <= float(settings.get("min_lr", 0)) <= float(settings["lr"]):
        raise ValueError("min_lr must be between zero and lr.")
    if not 0 <= float(settings.get("momentum", 0.9)) < 1:
        raise ValueError("momentum must be in [0, 1).")
    if float(settings.get("gradient_clip_norm", 0)) < 0:
        raise ValueError("gradient_clip_norm cannot be negative.")
    if int(settings.get("observer_batches", 0)) < 0:
        raise ValueError("observer_batches cannot be negative.")
    if int(settings.get("freeze_bn_epoch", 0)) < 0:
        raise ValueError("freeze_bn_epoch cannot be negative.")
    if config["model"].get("num_classes", 10) != 10:
        raise ValueError("The CIFAR-10 experiment requires num_classes=10.")


def _optimizer(model: nn.Module, settings: dict) -> torch.optim.Optimizer:
    quantizer_ids = {
        id(parameter)
        for module in model.modules() if isinstance(module, LearnedStepQuantizer)
        for parameter in module.parameters(recurse=False)
    }
    weights, norms, quantizers = [], [], []
    for parameter in model.parameters():
        if not parameter.requires_grad:
            continue
        if id(parameter) in quantizer_ids:
            quantizers.append(parameter)
        elif parameter.ndim <= 1:
            norms.append(parameter)
        else:
            weights.append(parameter)
    lr = float(settings["lr"])
    groups = [
        {"params": weights, "lr": lr, "weight_decay": float(settings.get("weight_decay", 1e-4)), "name": "weights"},
        {"params": norms, "lr": lr, "weight_decay": 0.0, "name": "normalization_and_bias"},
    ]
    if quantizers:
        groups.append({
            "params": quantizers,
            "lr": lr,
            "weight_decay": 0.0,
            "name": "quantization_steps",
        })
    return torch.optim.SGD(
        groups, momentum=float(settings.get("momentum", 0.9)),
    )


def _scheduler(optimizer: torch.optim.Optimizer, settings: dict):
    epochs = int(settings["epochs"])
    warmup = int(settings.get("warmup_epochs", 0))
    minimum = float(settings.get("min_lr", 0)) / float(settings["lr"])

    def factor(epoch: int) -> float:
        if epoch < warmup:
            return (epoch + 1) / warmup
        progress = min(max((epoch - warmup) / max(epochs - warmup - 1, 1), 0), 1)
        return minimum + (1 - minimum) * (1 + math.cos(math.pi * progress)) / 2

    return torch.optim.lr_scheduler.LambdaLR(optimizer, lr_lambda=factor)


@torch.no_grad()
def _calibrate(model, loader, device: torch.device, batches: int) -> int:
    if batches == 0:
        return 0
    # Fresh BatchNorm running statistics are not yet representative.
    # Observe the same training-mode activation distribution used by QAT.
    was_training = model.training
    model.train()
    model.set_observers(True)
    observed = 0
    try:
        for inputs, _ in loader:
            model(inputs.to(device))
            observed += 1
            if observed >= batches:
                break
    finally:
        model.set_observers(False)
        model.train(was_training)
    return observed


def _train_epoch(model, loader, optimizer, device, settings, epoch, max_batches):
    model.train()
    freeze_at = settings.get("freeze_bn_epoch")
    if freeze_at is not None and epoch >= int(freeze_at):
        for module in model.modules():
            if isinstance(module, nn.BatchNorm2d):
                module.eval()
    samples, correct = 0, 0
    total_loss = 0.0
    started = time.perf_counter()
    for batch, (inputs, targets) in enumerate(loader):
        if max_batches is not None and batch >= max_batches:
            break
        inputs = inputs.to(device, non_blocking=device.type == "cuda")
        targets = targets.to(device, non_blocking=device.type == "cuda")
        optimizer.zero_grad(set_to_none=True)
        logits = model(inputs)
        loss = F.cross_entropy(logits, targets)
        if not torch.isfinite(loss):
            raise FloatingPointError("Training loss is not finite.")
        loss.backward()
        clip = float(settings.get("gradient_clip_norm", 0))
        # A single norm check avoids one GPU-to-host synchronization per tensor.
        nn.utils.clip_grad_norm_(
            model.parameters(), clip if clip > 0 else float("inf"),
            error_if_nonfinite=True,
        )
        optimizer.step()
        count = int(targets.numel())
        samples += count
        correct += int((logits.detach().argmax(1) == targets).sum().item())
        total_loss += float(loss.item()) * count
    if samples == 0:
        raise ValueError("Training did not process any samples.")
    return {
        "loss": total_loss / samples,
        "accuracy": 100 * correct / samples, "samples": samples,
        "full_dataset": samples == len(loader.dataset),
        "seconds": time.perf_counter() - started,
    }


def _provenance() -> dict:
    try:
        revision = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], text=True, stderr=subprocess.DEVNULL,
        ).strip()
        dirty = bool(subprocess.check_output(["git", "status", "--porcelain"], text=True).strip())
    except (FileNotFoundError, subprocess.CalledProcessError):
        revision, dirty = None, None
    return {
        "created_at": datetime.now(ZoneInfo("America/Los_Angeles")).isoformat(timespec="seconds"),
        "python": platform.python_version(), "torch": str(torch.__version__),
        "git_revision": revision, "git_dirty": dirty,
        "source_sha256": {
            str(path): file_sha256(path) for path in sorted(Path("software").rglob("*.py"))
        },
    }


def run_training(args: argparse.Namespace) -> dict:
    if args.resume and Path(args.resume).name != "last.pt":
        raise ValueError("--resume requires the latest native last.pt from the same QAT experiment.")
    resume = read_checkpoint(args.resume) if args.resume else None
    if resume is not None:
        required = {"model_config", "config", "optimizer", "scheduler", "rng_state", "loader_generator_state", "run_metadata"}
        if not required.issubset(resume):
            raise ValueError("--resume requires a native full QAT training checkpoint.")
        if resume["run_metadata"].get("training_mode") != "from_scratch_qat":
            raise ValueError("Resume requires a checkpoint from the current from-scratch QAT workflow.")
        config = deepcopy(resume["config"])
        if args.config and load_config(args.config) != config:
            raise ValueError("Resume must use the saved configuration. Omit --config to use the embedded configuration.")
        if args.epochs is not None and args.epochs != config["training"]["epochs"]:
            raise ValueError("Resume preserves the planned epoch schedule.")
        if args.batch_size is not None and args.batch_size != config["training"]["batch_size"]:
            raise ValueError("Resume preserves batch size.")
        run_dir = Path(args.resume).expanduser().resolve().parent
        if args.run_dir and Path(args.run_dir).expanduser().resolve() != run_dir:
            raise ValueError("Resume in the checkpoint's existing run directory.")
    else:
        if not args.config:
            raise ValueError("A fresh experiment requires --config.")
        config = load_config(args.config)
        if args.epochs is not None:
            config["training"]["epochs"] = args.epochs
            config["training"]["warmup_epochs"] = min(
                config["training"].get("warmup_epochs", 0), max(args.epochs - 1, 0),
            )
        if args.batch_size is not None:
            config["training"]["batch_size"] = args.batch_size
        stamp = datetime.now(ZoneInfo("America/Los_Angeles")).strftime("%Y%m%d_%H%M%S")
        run_dir = Path(args.run_dir or f"artifacts/runs/{config.get('experiment', 'vgg16')}_{stamp}").expanduser().resolve()
        if any((run_dir / name).exists() for name in ("last.pt", "best.pt", "metrics.jsonl")):
            raise FileExistsError("Run outputs already exist. Choose another --run-dir or use --resume.")
    if args.data_root:
        config["data"]["root"] = args.data_root
    _validate_config(config)
    settings = config["training"]
    saved_run = resume.get("run_metadata", {}) if resume else {}
    synthetic = bool(saved_run.get("synthetic", False)) if resume else bool(args.synthetic)
    if resume and args.synthetic and not synthetic:
        raise ValueError("Cannot resume a real-data run with synthetic data.")
    max_train = args.max_train_batches if args.max_train_batches is not None else saved_run.get("max_train_batches")
    max_eval = args.max_eval_batches if args.max_eval_batches is not None else saved_run.get("max_eval_batches")
    if resume:
        if max_train != saved_run.get("max_train_batches") or max_eval != saved_run.get("max_eval_batches"):
            raise ValueError("Resume preserves training/validation batch limits.")
    for value in (max_train, max_eval, args.stop_after_epochs):
        if value is not None and value <= 0:
            raise ValueError("Batch limits and --stop-after-epochs must be positive.")
    seed = int(config.get("seed", 284))
    seed_everything(seed)
    device = get_device(args.device)
    datasets = make_datasets(config, download=args.download, synthetic=synthetic)
    loader_generator = torch.Generator().manual_seed(seed)
    loader_options = {
        "batch_size": int(settings["batch_size"]),
        "workers": int(config["data"].get("num_workers", 0)), "device": device,
    }
    train_loader = make_loader(datasets["train"], shuffle=True, generator=loader_generator, **loader_options)
    val_loader = make_loader(datasets["validation"], shuffle=False, **loader_options)

    # Build the VGG16 model
    model = build_model(config["model"])
    if resume:
        if model.architecture_config() != resume["model_config"]:
            raise ValueError("Resume architecture metadata does not match the saved experiment configuration.")
        model.load_state_dict(checkpoint_state_dict(resume), strict=True)
    model.to(device)
    optimizer = _optimizer(model, settings)
    scheduler = _scheduler(optimizer, settings)
    start_epoch, best, best_epoch = 0, -1.0, 0
    history = []
    calibrated = 0
    if resume:
        optimizer.load_state_dict(resume["optimizer"])
        scheduler.load_state_dict(resume["scheduler"])
        loader_generator.set_state(resume["loader_generator_state"].cpu())
        restore_rng_state(resume["rng_state"])
        start_epoch = int(resume["epoch"])
        best = float(resume["best_val_accuracy"])
        best_epoch = int(resume["best_epoch"])
        history = list(resume.get("history", []))
        calibrated = int(saved_run.get("calibration_batches", 0))
    else:
        calibration_batches = int(settings.get("observer_batches", 16)) #校准
        if max_train is not None:
            calibration_batches = min(calibration_batches, max_train)
        calibrated = _calibrate(model, train_loader, device, calibration_batches)
    epochs = int(settings["epochs"])
    if resume and start_epoch == best_epoch:
        # A crash can occur after last.pt is saved but before best.pt is saved.
        # In this case last.pt contains the complete best model and repairs it.
        save_checkpoint(run_dir / "best.pt", resume)
    if start_epoch >= epochs:
        raise ValueError("This run already completed its planned epochs.")
    stop_epoch = min(epochs, start_epoch + args.stop_after_epochs) if args.stop_after_epochs else epochs
    run_dir.mkdir(parents=True, exist_ok=True)
    metadata = {
        "synthetic": synthetic, "device": str(device),
        "training_mode": "from_scratch_qat", "initialization": "random",
        "objective": "cross_entropy_labels_only",
        "max_train_batches": max_train, "max_eval_batches": max_eval,
        "dataset_sizes": {name: len(dataset) for name, dataset in datasets.items()},
        "calibration_batches": calibrated,
        "note": "Synthetic or limited-batch runs verify execution only; they do not establish the course accuracy target.",
    }
    provenance = _provenance()
    write_json(run_dir / "config.json", config)
    write_json(run_dir / "run.json", {
        "metadata": metadata, "provenance": provenance,
        "resume_checkpoint": str(args.resume) if args.resume else None,
    })
    if resume:
        # A crash may have appended a metric before last.pt was persisted.
        # The atomic checkpoint, not an ahead/duplicated log, is authoritative.
        metrics_path = run_dir / "metrics.jsonl"
        temporary = metrics_path.with_name(metrics_path.name + ".tmp")
        temporary.write_text(
            "".join(json.dumps(record, allow_nan=False) + "\n" for record in history),
            encoding="utf-8",
        )
        temporary.replace(metrics_path)
    print(f"Device: {device}; run directory: {run_dir}", flush=True)
    print(f"Model: {json.dumps(model.architecture_config())}", flush=True)
    print(f"Dataset sizes: {metadata['dataset_sizes']}; calibration batches: {calibrated}", flush=True)
    if synthetic:
        print("SYNTHETIC SMOKE RUN: accuracy is not a CIFAR-10 result.", flush=True)
    for epoch in range(start_epoch, stop_epoch):
        rates = [group["lr"] for group in optimizer.param_groups]
        train_metrics = _train_epoch(
            model, train_loader, optimizer, device, settings, epoch, max_train,
        )
        val_metrics = evaluate_loader(model, val_loader, device, max_batches=max_eval)
        improved = val_metrics["accuracy"] > best
        if improved:
            best, best_epoch = val_metrics["accuracy"], epoch + 1
        scheduler.step()
        record = {
            "epoch": epoch + 1, "learning_rates": rates,
            "train": train_metrics, "validation": val_metrics,
            "best_val_accuracy": best, "best_epoch": best_epoch,
        }
        history.append(record)
        with (run_dir / "metrics.jsonl").open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(record, allow_nan=False) + "\n")
        checkpoint = {
            "format_version": 1, "model_config": model.architecture_config(),
            "state_dict": model.state_dict(), "config": config,
            "config_source": str(args.config or "Resumed embedded configuration"),
            "epoch": epoch + 1, "best_val_accuracy": best, "best_epoch": best_epoch,
            "optimizer": optimizer.state_dict(), "scheduler": scheduler.state_dict(),
            "rng_state": capture_rng_state(), "loader_generator_state": loader_generator.get_state(),
            "run_metadata": metadata, "history": history,
            "provenance": provenance,
        }
        save_checkpoint(run_dir / "last.pt", checkpoint)
        if improved:
            save_checkpoint(run_dir / "best.pt", checkpoint)
        print(
            f"Epoch {epoch + 1}/{epochs}: lr={rates[0]:.6g}, "
            f"train loss={train_metrics['loss']:.5f}, train acc={train_metrics['accuracy']:.3f}%, "
            f"validation acc={val_metrics['accuracy']:.3f}%, best={best:.3f}%",
            flush=True,
        )
    summary = {
        "run_dir": str(run_dir), "completed_epochs": stop_epoch,
        "planned_epochs": epochs, "best_val_accuracy": best,
        "best_epoch": best_epoch, "synthetic": synthetic,
        "test_accuracy_measured": False,
        "next_step": "Evaluate best.pt on the complete held-out test set only after selecting the experiment.",
    }
    write_json(run_dir / "summary.json", summary)
    print(json.dumps(summary, indent=2), flush=True)
    return summary


def make_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", help="JSON experiment configuration for a fresh run.")
    parser.add_argument("--resume", help="Resume the same QAT experiment from its latest last.pt.")
    parser.add_argument("--run-dir", help="Fresh output directory; default: a timestamped artifacts/runs directory.")
    parser.add_argument("--data-root", help="Directory containing cifar-10-batches-py.")
    parser.add_argument("--download", action="store_true", help="Explicitly allow downloading CIFAR-10.")
    parser.add_argument("--device", default="auto", help="auto, cpu, mps, or cuda.")
    parser.add_argument("--epochs", type=int, help="Override the planned epochs for a fresh run.")
    parser.add_argument("--batch-size", type=int, help="Override the batch size for a fresh run.")
    parser.add_argument("--stop-after-epochs", type=int, help="Stop after this many additional epochs; preserve the full planned schedule.")
    parser.add_argument("--max-train-batches", type=int, help="Limit batches for execution checks; not a full experiment.")
    parser.add_argument("--max-eval-batches", type=int, help="Limit validation batches for execution checks.")
    parser.add_argument("--synthetic", action="store_true", help="Use generated data; never a CIFAR-10 accuracy claim.")
    return parser


def main() -> None:
    parser = make_parser()
    args = parser.parse_args()
    try:
        run_training(args)
    except (ValueError, FileNotFoundError, FileExistsError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
