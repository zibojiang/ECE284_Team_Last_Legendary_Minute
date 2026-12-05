"""Resolve and verify integrated design inputs without a team Git checkout.

The source manifests preserve original Git blob IDs and separately identify
Python integration adapters. Board work trees use verified bytes with LF text,
without fetching commits or checking out branches. RTL must match its original
blob; only explicitly recorded Python helpers may use adapted bytes.
"""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PROJECT_ROOT = ROOT.parents[1]
DESIGNS = PROJECT_ROOT / "Part2_RTL/designs"


def design_root(name):
    path = (DESIGNS / name).resolve()
    if path.parent != DESIGNS.resolve() or not (path / "provenance.json").is_file():
        raise ValueError(f"Unknown integrated design: {name}")
    return path


def manifest(name):
    return json.loads((design_root(name) / "provenance.json").read_text(encoding="utf-8"))


def blob_id(data):
    return hashlib.sha1(b"blob " + str(len(data)).encode("ascii") + b"\0" + data).hexdigest()


def _files(record):
    files = dict(record["files"])
    for source in record.get("supplemental_sources", {}).values():
        files.update(source["files"])
    return files


def canonical_bytes(name, relative, record=None):
    """Return a verified Git blob or explicitly recorded Python adapter."""
    record = manifest(name) if record is None else record
    expected = _files(record).get(relative)
    if expected is None:
        raise ValueError(f"Unrecorded design input: {name}/{relative}")
    path = (design_root(name) / relative).resolve()
    if not path.is_relative_to(design_root(name)):
        raise ValueError(f"Design path escapes its root: {relative}")
    data = path.read_bytes()
    if blob_id(data) == expected:
        return data
    normalized = data.replace(b"\r\n", b"\n")
    if blob_id(normalized) == expected:
        return normalized
    adapted = record.get("adapted_sha256", {}).get(relative)
    if path.suffix == ".py" and adapted in (
        hashlib.sha256(data).hexdigest(), hashlib.sha256(normalized).hexdigest()
    ):
        return normalized
    raise ValueError(f"Source differs from recorded team blob: {name}/{relative}")


def copy_design_sources(name, paths, dest, *, prefix=""):
    """Copy selected recorded inputs to an existing staging tree, verifying each.

    prefix="supplemental/" overlays the separately recorded multicore testbench
    at its original hardware/tb and docs/results locations in the staging tree.
    No source files or original snapshots are changed.
    """
    record = manifest(name)
    all_files = _files(record)
    selected = {}
    for requested in paths:
        key = prefix + requested
        found = [p for p in all_files if p == key or p.startswith(key.rstrip("/") + "/")]
        if not found:
            raise ValueError(f"Input missing from integrated manifest: {name}/{key}")
        selected.update({p: all_files[p] for p in found})
    dest = Path(dest).resolve()
    staged, adapters = {}, {}
    for original in sorted(selected):
        relative = original[len(prefix):]
        target = (dest / relative).resolve()
        if not target.is_relative_to(dest):
            raise ValueError(f"Staged path escapes its root: {relative}")
        data = canonical_bytes(name, original, record)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        staged[relative] = hashlib.sha256(data).hexdigest()
        if blob_id(data) != selected[original]:
            adapters[relative] = {"original_git_blob": selected[original],
                                  "adapted_sha256": staged[relative]}
    source = record["source"] if not prefix else record["supplemental_sources"]["multicore_tb"]
    return {
        "repository": source["repository"], "commit": source["commit"],
        "design": name, "manifest": str((design_root(name) / "provenance.json").relative_to(PROJECT_ROOT)).replace("\\", "/"),
        "source_prefix": prefix, "paths": paths, "sha256": staged,
        "python_adapters": adapters,
        "verification": "Each file matches its recorded Git blob or an explicitly recorded Python adapter; RTL always matches its original blob. Staged text uses LF.",
    }
