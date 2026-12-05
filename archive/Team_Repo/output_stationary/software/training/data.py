"""Reproducible CIFAR-10 splits and small synthetic datasets for smoke checks."""

from __future__ import annotations

import argparse
import json
from collections.abc import Mapping
from numbers import Integral
from pathlib import Path
from typing import Any

import torch
from torch.utils.data import Dataset, Subset
from torchvision import datasets, transforms


CIFAR_MEAN = (0.491, 0.482, 0.447)
CIFAR_STD = (0.247, 0.243, 0.262)


def _integer(value: Any, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, Integral):
        raise ValueError(f"{name} must be an integer.")
    return int(value)


def make_datasets(
    config: Mapping[str, Any],
    download: bool = False,
    synthetic: bool = False,
) -> dict[str, Dataset]:
    """Return separate train, validation, and test datasets.

    Accept either a complete experiment config containing ``data`` or the data
    mapping itself. Validation uses an independent dataset instance without
    random augmentation, while its indices share the training split's seed.
    The official test set is never used to construct the training/validation
    split. Downloads require an explicit ``download=True``.

    Synthetic mode uses a 64-image FakeData pool split into 48 training and
    16 validation examples, plus a separate 16-image test dataset. It exercises
    the input pipeline and cannot establish CIFAR-10 classification accuracy.
    """
    if not isinstance(config, Mapping):
        raise TypeError("Dataset configuration must be a mapping.")
    options = config.get("data", config)
    if not isinstance(options, Mapping):
        raise TypeError("The data configuration must be a mapping.")
    validation_size = _integer(options.get("validation_size", 5000), "validation_size")
    if not 0 < validation_size < 50000:
        raise ValueError("validation_size must be greater than zero and less than 50000.")
    split_seed = _integer(options.get("split_seed", config.get("seed", 284)), "split_seed")
    augment = options.get("augment", True)
    if not isinstance(augment, bool):
        raise ValueError("augment must be a boolean.")

    eval_transform = transforms.Compose([
        transforms.ToTensor(),
        transforms.Normalize(CIFAR_MEAN, CIFAR_STD),
    ])
    train_transform = transforms.Compose([
        transforms.RandomCrop(32, padding=4),
        transforms.RandomHorizontalFlip(),
        transforms.ToTensor(),
        transforms.Normalize(CIFAR_MEAN, CIFAR_STD),
    ]) if augment else eval_transform

    if synthetic:
        pool_size = 64
        validation_size = 16
        train_source = datasets.FakeData(
            size=pool_size, image_size=(3, 32, 32), num_classes=10,
            transform=train_transform, random_offset=0,
        )
        validation_source = datasets.FakeData(
            size=pool_size, image_size=(3, 32, 32), num_classes=10,
            transform=eval_transform, random_offset=0,
        )
        test_dataset = datasets.FakeData(
            size=16, image_size=(3, 32, 32), num_classes=10,
            transform=eval_transform, random_offset=100000,
        )
    else:
        root = str(Path(options.get("root", "data")).expanduser())
        train_source = datasets.CIFAR10(
            root=root, train=True, transform=train_transform, download=download,
        )
        validation_source = datasets.CIFAR10(
            root=root, train=True, transform=eval_transform, download=False,
        )
        test_dataset = datasets.CIFAR10(
            root=root, train=False, transform=eval_transform, download=download,
        )
        pool_size = len(train_source)
        if pool_size != 50000 or len(validation_source) != 50000 or len(test_dataset) != 10000:
            raise RuntimeError("CIFAR-10 must contain 50000 training and 10000 test images.")

    generator = torch.Generator().manual_seed(split_seed)
    permutation = torch.randperm(pool_size, generator=generator).tolist()
    validation_indices = permutation[:validation_size]
    train_indices = permutation[validation_size:]
    return {
        "train": Subset(train_source, train_indices),
        "validation": Subset(validation_source, validation_indices),
        "test": test_dataset,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Verify CIFAR-10 data and its held-out split.")
    parser.add_argument("--data-root", default="data", help="Directory containing CIFAR-10 data.")
    parser.add_argument("--download", action="store_true", help="Explicitly allow CIFAR-10 download.")
    parser.add_argument("--synthetic", action="store_true", help="Check generated data without downloading.")
    args = parser.parse_args()
    config = {
        "seed": 284,
        "data": {"root": args.data_root, "validation_size": 5000, "split_seed": 284, "augment": True},
    }
    split = make_datasets(config, download=args.download, synthetic=args.synthetic)
    print(json.dumps({
        "dataset": "FakeData smoke check" if args.synthetic else "CIFAR-10",
        "data_root": args.data_root,
        "split_seed": 284,
        "sizes": {name: len(dataset) for name, dataset in split.items()},
        "normalization": {"mean": CIFAR_MEAN, "std": CIFAR_STD},
        "download_allowed": args.download,
    }, indent=2))


if __name__ == "__main__":
    main()
