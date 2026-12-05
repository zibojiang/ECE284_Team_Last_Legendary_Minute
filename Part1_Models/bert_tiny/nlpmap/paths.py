"""Resolve imported checkpoint references without rewriting archived evidence."""

from pathlib import Path

NLP = Path(__file__).resolve().parents[1]
REPO = NLP.parents[1]


def checkpoint_path(value):
    """Accept current paths and source-repository alpha/nlp metadata paths."""
    text = str(value).replace("\\", "/")
    if text.startswith("alpha/nlp/"):
        return NLP / text.removeprefix("alpha/nlp/")
    path = Path(value)
    return path if path.is_absolute() else REPO / path
