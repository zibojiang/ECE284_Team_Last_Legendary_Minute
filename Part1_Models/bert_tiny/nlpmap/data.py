"""Datasets of the NLP +alpha: SST-2 and AG News as padded token tensors.

Each split is tokenized once with the tokenizer of the pretrained checkpoint
and kept as tensors (no DataLoader worker processes, which are slow to start
on Windows). Batches are slices that are trimmed to their longest sentence.

    sst2      nyu-mll/glue, config sst2: train 67,349; "val" = the 872 labelled
              dev sentences (all reported accuracies); no labelled test split.
    ag_news   fancyzhx/ag_news: 120,000 training texts, of which a fixed,
              seeded subset of 5,000 is held out as "val" (model selection);
              "test" = the 7,600 test texts.

Everything is read from the local Hugging Face cache. Set HF_HUB_OFFLINE=1 and
HF_DATASETS_OFFLINE=1 to make sure nothing is downloaded.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterator, List, Optional, Tuple

import numpy as np
import torch

from .model import PRETRAINED_NAME

TASKS = {
    "sst2": {"n_classes": 2, "labels": ["negative", "positive"]},
    "ag_news": {"n_classes": 4, "labels": ["World", "Sports", "Business", "Sci/Tech"]},
}
DEFAULT_MAX_LENGTH = 64            # = primitive.MAX_POSITIONS (FIFO depth of the core)
AG_NEWS_HOLDOUT = 5000
AG_NEWS_HOLDOUT_SEED = 20261202    # fixed: the held-out subset never depends on the run seed
CACHE_DIR = Path(__file__).resolve().parents[1] / "work" / "cache"


@dataclass
class Split:
    """Token ids padded with 0 to the longest sentence of the split."""

    input_ids: torch.Tensor        # int64 [N, L]
    lengths: torch.Tensor          # int64 [N] number of real tokens (with [CLS] and [SEP])
    labels: torch.Tensor           # int64 [N]

    def __len__(self) -> int:
        return int(self.labels.shape[0])

    def to(self, device) -> "Split":
        return Split(self.input_ids.to(device), self.lengths.to(device), self.labels.to(device))

    def subset(self, index: torch.Tensor) -> "Split":
        index = index.to(self.labels.device)
        return Split(self.input_ids[index], self.lengths[index], self.labels[index])

    def sentence(self, i: int) -> torch.Tensor:
        """Sentence i without padding: int64 [1, T] (the input of model.capture)."""
        n = int(self.lengths[i])
        return self.input_ids[i:i + 1, :n]


@dataclass
class TaskData:
    name: str
    n_classes: int
    max_length: int
    train: Split
    val: Split                     # model selection and (SST-2) the reported accuracy
    test: Optional[Split]          # labelled test split, None for SST-2

    def eval_splits(self) -> Dict[str, Split]:
        splits = {"val": self.val}
        if self.test is not None:
            splits["test"] = self.test
        return splits


def get_tokenizer():
    """Tokenizer of the pretrained checkpoint (uncased WordPiece)."""
    from transformers import AutoTokenizer

    return AutoTokenizer.from_pretrained(PRETRAINED_NAME)


def encode_texts(tokenizer, texts: List[str], max_length: int = DEFAULT_MAX_LENGTH):
    """Token ids of single sentences: (int64 [N, L] zero padded, int64 [N] lengths).

    Each row is [CLS] tokens [SEP], truncated to max_length tokens in total.
    """
    encoded = tokenizer(list(texts), truncation=True, max_length=max_length,
                        padding=False, add_special_tokens=True)["input_ids"]
    lengths = torch.tensor([len(ids) for ids in encoded], dtype=torch.long)
    width = int(lengths.max())
    input_ids = torch.zeros((len(encoded), width), dtype=torch.long)
    for row, ids in enumerate(encoded):
        input_ids[row, :len(ids)] = torch.tensor(ids, dtype=torch.long)
    return input_ids, lengths


def encode_sentence(tokenizer, text: str, max_length: int = DEFAULT_MAX_LENGTH) -> torch.Tensor:
    """One sentence as unpadded token ids, int64 [1, T]."""
    input_ids, _ = encode_texts(tokenizer, [text], max_length)
    return input_ids


def _make_split(tokenizer, texts, labels, max_length) -> Split:
    input_ids, lengths = encode_texts(tokenizer, texts, max_length)
    return Split(input_ids, lengths, torch.tensor(list(labels), dtype=torch.long))


def _split_to_dict(split: Optional[Split]):
    if split is None:
        return None
    return {"input_ids": split.input_ids, "lengths": split.lengths, "labels": split.labels}


def _split_from_dict(data) -> Optional[Split]:
    if data is None:
        return None
    return Split(data["input_ids"], data["lengths"], data["labels"])


def ag_news_holdout_indices(n_train: int = 120000, holdout: int = AG_NEWS_HOLDOUT):
    """(train indices, validation indices) of the fixed AG News hold-out."""
    order = np.random.RandomState(AG_NEWS_HOLDOUT_SEED).permutation(n_train)
    return np.sort(order[holdout:]), np.sort(order[:holdout])


def load_task(name: str, max_length: int = DEFAULT_MAX_LENGTH, use_cache: bool = True) -> TaskData:
    """Tokenized task on the CPU. The token tensors are cached under work/cache."""
    if name not in TASKS:
        raise ValueError("unknown task %r (choose from %s)" % (name, sorted(TASKS)))
    cache_file = CACHE_DIR / ("%s_len%d.pt" % (name, max_length))
    if use_cache and cache_file.exists():
        payload = torch.load(str(cache_file), map_location="cpu", weights_only=True)
        return TaskData(name, TASKS[name]["n_classes"], max_length,
                        _split_from_dict(payload["train"]), _split_from_dict(payload["val"]),
                        _split_from_dict(payload["test"]))

    import datasets

    tokenizer = get_tokenizer()
    if name == "sst2":
        raw = datasets.load_dataset("nyu-mll/glue", "sst2")
        train = _make_split(tokenizer, raw["train"]["sentence"], raw["train"]["label"], max_length)
        val = _make_split(tokenizer, raw["validation"]["sentence"], raw["validation"]["label"],
                          max_length)
        test = None
    else:
        raw = datasets.load_dataset("fancyzhx/ag_news")
        full = _make_split(tokenizer, raw["train"]["text"], raw["train"]["label"], max_length)
        train_index, val_index = ag_news_holdout_indices(len(full))
        train = full.subset(torch.from_numpy(train_index))
        val = full.subset(torch.from_numpy(val_index))
        test = _make_split(tokenizer, raw["test"]["text"], raw["test"]["label"], max_length)
    task = TaskData(name, TASKS[name]["n_classes"], max_length, train, val, test)
    if use_cache:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        torch.save({"train": _split_to_dict(train), "val": _split_to_dict(val),
                    "test": _split_to_dict(test)}, str(cache_file))
    return task


def raw_texts(name: str, split: str) -> List[str]:
    """Texts of a split in the order of load_task (split: "val" or "test").

    Used to show the sentence behind an exported example.
    """
    import datasets

    if name == "sst2":
        if split != "val":
            raise ValueError("SST-2 has only the labelled 'val' split besides training")
        return list(datasets.load_dataset("nyu-mll/glue", "sst2")["validation"]["sentence"])
    raw = datasets.load_dataset("fancyzhx/ag_news")
    if split == "test":
        return list(raw["test"]["text"])
    _, val_index = ag_news_holdout_indices(len(raw["train"]))
    texts = raw["train"]["text"]
    return [texts[int(i)] for i in val_index]


def batches(split: Split, batch_size: int, shuffle: bool = False,
            generator: Optional[torch.Generator] = None
            ) -> Iterator[Tuple[torch.Tensor, torch.Tensor, torch.Tensor]]:
    """Yield (input_ids [B, T], attention_mask [B, T], labels [B]).

    Each batch is trimmed to its longest sentence. The tensors stay on the
    device of the split. Shuffling uses the given CPU generator.
    """
    n = len(split)
    device = split.labels.device
    if shuffle:
        order = torch.randperm(n, generator=generator).to(device)
    else:
        order = torch.arange(n, device=device)
    for start in range(0, n, batch_size):
        index = order[start:start + batch_size]
        lengths = split.lengths[index]
        width = int(lengths.max())
        input_ids = split.input_ids[index, :width]
        mask = (torch.arange(width, device=device)[None, :] < lengths[:, None]).long()
        yield input_ids, mask, split.labels[index]
