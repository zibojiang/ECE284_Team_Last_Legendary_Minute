"""Count AG News evaluation examples that also occur in the training set.

    python Part1_Models/bert_tiny/scripts/check_duplicates.py

Works on the tokenized tensors (64 tokens at most), so two examples count as
the same when their token sequences are identical. Also reports how many test
sentences reach the 64-token limit. Output: Part1_Models/bert_tiny/results/ag_news_duplicates.json
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("HF_DATASETS_OFFLINE", "1")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from nlpmap import data as D  # noqa: E402

REPO = Path(__file__).resolve().parents[3]


def rows(split):
    ids, labels = split.input_ids.cpu().numpy(), split.labels.cpu().numpy()
    return [(ids[i].tobytes(), int(labels[i])) for i in range(ids.shape[0])]


def main() -> int:
    task = D.load_task("ag_news", max_length=64)
    train = rows(task.train)
    train_sequences = {seq for seq, _ in train}
    train_pairs = set(train)
    out = {"max_length": 64, "train_examples": len(train),
           "train_unique_sequences": len(train_sequences)}
    for name, split in (("val", task.val), ("test", task.test)):
        items = rows(split)
        out[name] = {
            "examples": len(items),
            "token_identical_to_a_training_example": sum(seq in train_sequences for seq, _ in items),
            "of_these_with_the_same_label": sum(item in train_pairs for item in items),
            "at_the_64_token_limit": int((split.lengths == 64).sum()),
        }
    path = REPO / "Part1_Models/bert_tiny/results/ag_news_duplicates.json"
    path.write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(out, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
