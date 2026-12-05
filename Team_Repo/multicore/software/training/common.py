"""Shared checkpoint, reproducibility, device, and dataset utilities."""

from __future__ import annotations

from collections.abc import Mapping
import hashlib
import json
import random
from pathlib import Path
from typing import Any

import numpy as np
import torch
from torch import nn
from torch.utils.data import DataLoader

from software.models.vgg import build_model
from software.training.data import CIFAR_MEAN, CIFAR_STD, make_datasets


def load_config(path: str | Path) -> dict[str, Any]:
    """Read a JSON experiment configuration without introducing YAML dependencies."""
    with Path(path).expanduser().open(encoding="utf-8") as stream:
        config = json.load(stream)
    if not isinstance(config, dict):
        raise ValueError("The experiment configuration must be a JSON object.")
    return config


def write_json(path: str | Path, value: Any) -> None:
    """Atomically write portable, finite JSON results."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(
        json.dumps(value, indent=2, ensure_ascii=True, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def file_sha256(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def get_device(name: str = "auto") -> torch.device:
    if name == "auto":
        if torch.cuda.is_available():
            name = "cuda"
        elif torch.backends.mps.is_available():
            name = "mps"
        else:
            name = "cpu"
    device = torch.device(name)
    if device.type not in {"cpu", "cuda", "mps"}:
        raise ValueError("Choose cpu, cuda, mps, or auto.")
    if device.type == "cuda" and not torch.cuda.is_available():
        raise RuntimeError("CUDA is unavailable in this Python environment.")
    if device.type == "mps" and not torch.backends.mps.is_available():
        raise RuntimeError(
            "MPS is unavailable. Run in a regular local terminal with GPU access "
            "or explicitly select --device cpu."
        )
    return device


def seed_everything(seed: int) -> None:
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(seed)
        torch.backends.cudnn.benchmark = False
        torch.backends.cudnn.deterministic = True
    if torch.backends.mps.is_available():
        torch.mps.manual_seed(seed)


def seed_worker(worker_id: int) -> None:
    """Seed Python/NumPy from the per-worker seed assigned by DataLoader."""
    del worker_id
    worker_seed = torch.initial_seed() % (2**32)
    np.random.seed(worker_seed)
    random.seed(worker_seed)


def make_loader(
    dataset,
    *,
    batch_size: int,
    shuffle: bool,
    workers: int,
    device: torch.device,
    generator: torch.Generator | None = None,
) -> DataLoader:
    if batch_size <= 0 or workers < 0:
        raise ValueError("batch_size must be positive and num_workers nonnegative.")
    return DataLoader(
        dataset,
        batch_size=batch_size,
        shuffle=shuffle,
        num_workers=workers,
        pin_memory=device.type == "cuda",
        worker_init_fn=seed_worker,
        generator=generator,
        persistent_workers=False,
        drop_last=False,
    )


def capture_rng_state() -> dict[str, Any]:
    """Store only tensors and primitive types, compatible with weights_only=True."""
    state = np.random.get_state()
    result = {
        "python": random.getstate(),
        "numpy": [state[0], state[1].tolist(), state[2], state[3], state[4]],
        "torch": torch.get_rng_state(),
    }
    if torch.cuda.is_available():
        result["cuda"] = torch.cuda.get_rng_state_all()
    if torch.backends.mps.is_available():
        result["mps"] = torch.mps.get_rng_state()
    return result


def restore_rng_state(state: Mapping[str, Any]) -> None:
    random.setstate(state["python"])
    numpy_state = state["numpy"]
    np.random.set_state(
        (
            numpy_state[0],
            np.asarray(numpy_state[1], dtype=np.uint32),
            numpy_state[2],
            numpy_state[3],
            numpy_state[4],
        )
    )
    torch.set_rng_state(state["torch"].cpu())
    if "cuda" in state and torch.cuda.is_available():
        torch.cuda.set_rng_state_all(state["cuda"])
    if "mps" in state and torch.backends.mps.is_available():
        torch.mps.set_rng_state(state["mps"].cpu())


def read_checkpoint(path: str | Path) -> dict[str, Any]:
    path = Path(path).expanduser()
    if not path.is_file():
        raise FileNotFoundError(f"Checkpoint not found: {path}")
    value = torch.load(path, map_location="cpu", weights_only=True)
    if not isinstance(value, Mapping):
        raise ValueError("Expected a native project QAT checkpoint dictionary.")
    return dict(value)


def checkpoint_state_dict(checkpoint: Mapping[str, Any]) -> dict[str, torch.Tensor]:
    state = checkpoint.get("state_dict")
    if not isinstance(state, Mapping) or not state:
        raise ValueError("Checkpoint does not contain a nonempty model state_dict.")
    if not all(isinstance(value, torch.Tensor) for value in state.values()):
        raise ValueError("Model state_dict must contain tensors only.")
    return dict(state)


def load_checkpoint_model(
    path: str | Path,
    device: str | torch.device = "cpu",
    dtype: torch.dtype | str | None = None,
) -> tuple[nn.Module, dict[str, Any]]:
    """Load the fixed W4A4 architecture from a native project checkpoint."""
    checkpoint = read_checkpoint(path)
    if not isinstance(checkpoint.get("model_config"), Mapping):
        raise ValueError("A native QAT checkpoint must include model_config metadata.")
    model = build_model(checkpoint["model_config"])
    model.load_state_dict(checkpoint_state_dict(checkpoint), strict=True)
    if isinstance(dtype, str):
        if dtype not in {"float32", "float64"}:
            raise ValueError("dtype must be float32 or float64.")
        dtype = getattr(torch, dtype)
    selected_device = get_device(str(device))
    model = model.to(device=selected_device, dtype=dtype)
    model.eval()
    return model, checkpoint


def save_checkpoint(path: Path, value: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    torch.save(dict(value), temporary)
    temporary.replace(path)


@torch.no_grad()
def evaluate_loader(
    model: nn.Module,
    loader: DataLoader,
    device: torch.device,
    *,
    max_batches: int | None = None,
) -> dict[str, Any]:
    if max_batches is not None and max_batches <= 0:
        raise ValueError("max_batches must be positive when supplied.")
    model.eval()
    loss_sum, correct, samples = 0.0, 0, 0
    for index, (inputs, targets) in enumerate(loader):
        if max_batches is not None and index >= max_batches:
            break
        inputs = inputs.to(device, non_blocking=device.type == "cuda")
        targets = targets.to(device, non_blocking=device.type == "cuda")
        logits = model(inputs)
        loss = nn.functional.cross_entropy(logits, targets, reduction="sum")
        if not torch.isfinite(loss):
            raise FloatingPointError("Evaluation loss is not finite.")
        loss_sum += loss.item()
        correct += int((logits.argmax(1) == targets).sum().item())
        samples += int(targets.numel())
    if samples == 0:
        raise ValueError("Evaluation did not process any samples.")
    return {
        "loss": loss_sum / samples,
        "accuracy": 100.0 * correct / samples,
        "correct": correct,
        "samples": samples,
        "full_dataset": samples == len(loader.dataset),
    }
