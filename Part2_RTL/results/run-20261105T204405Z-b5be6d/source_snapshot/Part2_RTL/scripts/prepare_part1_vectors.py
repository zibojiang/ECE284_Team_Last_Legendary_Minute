"""Validate three fixed Part1 exports, then pack them for the local RTL TB.

This does not train, load a Torch model, recapture tensors, or run RTL. It uses
the saved native float32 captures from the current accepted checkpoint and the
independent Part4 Python-integer convolution. Existing sources are read-only.
The output is explicitly NOT the older course-vgg-vectors-v1 manifest schema.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import re
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from Part4_Verification.model.course_integer import (
    direct_conv2d, kernel_words, relu_tensor, spatial_words, write_hex_words,
)

EXPECTED_CHECKPOINT_SHA = "cff2ffd760d19baa81150bf85ad7c92f4207938f6af36553b16fb323e1f61160"
CHECKPOINT = ROOT / "Part1_VGGnet/artifacts/runs/vgg16_qat_w4a4_20261031_011045/best.pt"
# Folder was renamed from notebook_runs/20261031T181043Z_a20b237b (same bytes; manifest/input/weight
# SHA256 equal those recorded by Part2_RTL/results/run-20261101T010213Z-0a8af2).
DEFAULT_SOURCE = ROOT / "Part1_VGGnet/artifacts/notebook_runs/20261031"
NATIVE_FILES = {
    "input.txt", "weight.txt", "psum.txt", "psum_raw.txt", "kernel_psum.txt",
    "target_input.npy", "next_input.npy", "psum_recovered.npy",
}


def digest(path: Path) -> str:
    value = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            value.update(block)
    return value.hexdigest()


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def strict_decimal(path: Path, shape: list[int], metadata: dict) -> np.ndarray:
    """Reject noninteger records; never recover an integer by float rounding."""
    count = math.prod(shape)
    require(metadata.get("shape") == shape and metadata.get("elements") == count,
            f"native shape/count metadata mismatch: {path.name}")
    lines = path.read_text(encoding="ascii").splitlines()
    require(len(lines) == count, f"native record count mismatch: {path.name}")
    require(all(re.fullmatch(r"-?(?:0|[1-9][0-9]*)", line) for line in lines),
            f"invalid decimal record: {path.name}")
    values = [int(line, 10) for line in lines]
    require(all(-(1 << 31) <= v < (1 << 31) for v in values),
            f"value outside signed32 transport contract: {path.name}")
    return np.asarray(values, dtype=np.int64).reshape(shape)


def validate_native(folder: Path, index: int) -> tuple[dict, dict, dict]:
    manifest_path = folder / "manifest.json"
    original_hashes = {str(manifest_path): digest(manifest_path)}
    native = json.loads(manifest_path.read_text(encoding="utf-8"))
    require(native.get("schema_version") == 1, "unsupported native schema")
    require(native["checkpoint"]["sha256"] == EXPECTED_CHECKPOINT_SHA,
            "native export is from a different checkpoint")
    require(native.get("target_layer") == "features.27" and
            native.get("next_layer_pre_hook") == "features.30", "hook boundary mismatch")
    sample = native["sample"]
    require(sample.get("kind") == "CIFAR-10" and sample.get("split") == "validation"
            and type(sample.get("index")) is int and sample["index"] == index,
            "expected fixed real validation subset positions 0, 1, 2")
    require(sample.get("normalization") == {
        "mean": [0.491, 0.482, 0.447], "std": [0.247, 0.243, 0.262]},
        "unexpected CIFAR preprocessing")
    require(native["checkpoint_config"]["data"].get("split_seed") == 284 and
            native["checkpoint_config"]["data"].get("validation_size") == 5000,
            "unexpected training/validation split")
    conv = native["convolution"]
    shape = conv["input_shape"]
    require(isinstance(shape, list) and len(shape) == 4 and shape[:2] == [1, 8]
            and all(type(v) is int and v > 0 for v in shape), "invalid NCHW input shape")
    require(shape[2] * shape[3] <= 182, "input exceeds local layer-TB capacity")
    require(conv.get("output_shape") == shape and conv.get("weight_shape") == [8, 8, 3, 3],
            "invalid convolution output/weight shape")
    require(conv.get("kernel_size") == [3, 3] and conv.get("padding") == [1, 1]
            and conv.get("stride") == [1, 1] and conv.get("dilation") == [1, 1]
            and conv.get("groups") == 1 and conv.get("bias") is False,
            "unsupported convolution contract")
    quant = native["quantization"]
    for name, signed, limits in (("activation", False, [0, 15]), ("weight", True, [-7, 7])):
        q = quant[name]
        require(q.get("bits") == 4 and q.get("signed") is signed and q.get("range") == limits
                and q.get("zero_point") == 0, f"invalid {name} quantization contract")
        require(type(q.get("scale")) in (int, float) and math.isfinite(q["scale"])
                and q["scale"] > 0, f"invalid {name} scale")
    fmt = native["text_format"]
    require(fmt.get("number_format") == "signed decimal, one integer per line"
            and fmt.get("flattening") == "C order: last dimension varies fastest"
            and fmt.get("input_layout") == "NCHW" and fmt.get("weight_layout") == "OIHW"
            and fmt.get("output_layout") == "NCHW" and fmt.get("kernel_psum_layout") == "KH,KW,N,O,OH,OW",
            "unsupported native text layout")
    verification = native["verification"]
    replay = verification["float32_replay"]
    require(verification.get("device") == "cpu" and verification.get("model_dtype") == "float32"
            and verification.get("mode") == "float32_numerical_verification"
            and verification.get("tolerance") == 1e-5 and verification.get("passed") is True
            and verification.get("fp32_numerical_gate_passed") is True,
            "native strict FP32 numerical gate not satisfied")
    require(replay.get("model_dtype") == "float32" and replay.get("passed_tolerance") is True
            and replay.get("activation_codes_match_export") is True
            and replay.get("weight_codes_match_export") is True,
            "native FP32 replay did not confirm exported codes")
    require(set(native["files"]) == NATIVE_FILES, "missing or unexpected native export files")
    for name in sorted(NATIVE_FILES):
        path = folder / name
        actual = digest(path)
        require(actual == native["files"][name]["sha256"], f"native file hash mismatch: {name}")
        original_hashes[str(path)] = actual
    read = lambda name, dims: strict_decimal(folder / name, dims, native["files"][name])
    activation = read("input.txt", shape)
    weight = read("weight.txt", [8, 8, 3, 3])
    raw = read("psum_raw.txt", shape)
    relu = read("psum.txt", shape)
    partials = read("kernel_psum.txt", [3, 3, *shape])
    require(bool(np.all((activation >= 0) & (activation <= 15))), "activation codes outside uint4")
    require(bool(np.all((weight >= -7) & (weight <= 7))), "weight codes outside trained signed4 range")
    require(np.array_equal(partials.sum(axis=(0, 1), dtype=np.int64), raw),
            "native kernel partial sums do not reproduce native raw sums")
    # This oracle is independent of Part1's kernel-partial implementation and RTL.
    oracle_raw = direct_conv2d(activation[0].tolist(), weight.tolist(), padding=1)
    oracle_relu = relu_tensor(oracle_raw)
    require(np.array_equal(raw[0], np.asarray(oracle_raw, dtype=np.int64)),
            "independent integer raw convolution differs from native export")
    require(np.array_equal(relu[0], np.asarray(oracle_relu, dtype=np.int64)),
            "independent integer ReLU convolution differs from native export")
    arrays = {}
    for name, expected_dtype in (("target_input.npy", "float32"), ("next_input.npy", "float32"),
                                 ("psum_recovered.npy", "float64")):
        array = np.load(folder / name, allow_pickle=False)
        meta = native["files"][name]
        require(list(array.shape) == shape and meta.get("shape") == shape
                and str(array.dtype) == expected_dtype and meta.get("dtype") == expected_dtype,
                f"native array shape/dtype mismatch: {name}")
        require(bool(np.isfinite(array).all()), f"nonfinite native array: {name}")
        arrays[name] = array
    recovered = np.asarray(oracle_relu, dtype=np.float64)[None] * quant["activation"]["scale"] * quant["weight"]["scale"]
    require(np.array_equal(recovered, arrays["psum_recovered.npy"]),
            "saved recovery differs from independently verified integer output and scales")
    error = np.abs(recovered - arrays["next_input.npy"].astype(np.float64))
    maximum = float(error.max())
    require(maximum < 1e-5 and maximum == verification["maximum_absolute_error"]
            and maximum == replay["maximum_absolute_error"], "actual saved-prehook recovery gate failed")
    packed = {
        "input.txt": (spatial_words(activation[0].tolist(), 4), 32),
        "weight.txt": (kernel_words(weight.tolist()), 32),
        "raw_psum.txt": (spatial_words(oracle_raw, 32), 256),
        "psum.txt": (spatial_words(oracle_relu, 32), 256),
    }
    record = {
        "index": index, "index_kind": "validation_subset_position", "sample": sample,
        "input_shape": shape, "output_shape": shape, "weight_shape": [8, 8, 3, 3],
        "checkpoint_sha256": EXPECTED_CHECKPOINT_SHA,
        "source_manifest": str(manifest_path), "source_manifest_sha256": original_hashes[str(manifest_path)],
        "native_files_sha256": {name: native["files"][name]["sha256"] for name in sorted(NATIVE_FILES)},
        "integer_comparison": {"raw_values": int(raw.size), "relu_values": int(relu.size),
                               "raw_mismatches": 0, "relu_mismatches": 0},
        "software_numerical": {
            "model_dtype": "float32", "comparison_source": "Saved actual next-layer prehook; no new model execution",
            "maximum_absolute_error": maximum, "mean_absolute_error": float(error.mean()),
            "worst_coordinate_nchw": [int(v) for v in np.unravel_index(error.argmax(), error.shape)],
            "strict_1e_5_pass": True, "measure_1e_3_pass": True,
        },
        "quantization": quant,
    }
    return record, packed, original_hashes


def prepare(source_dir: str | Path, output_dir: str | Path) -> dict:
    """Validate all inputs first, then create fresh packed sample directories."""
    source_dir, output_dir = Path(source_dir).resolve(), Path(output_dir).resolve()
    require(source_dir.is_dir(), f"source directory not found: {source_dir}")
    require(not output_dir.exists(), f"output already exists; refusing overwrite: {output_dir}")
    require(not output_dir.is_relative_to(source_dir), "output must not be inside source captures")
    require(digest(CHECKPOINT) == EXPECTED_CHECKPOINT_SHA, "current bundled best checkpoint hash mismatch")
    snapshots = {str(CHECKPOINT): EXPECTED_CHECKPOINT_SHA}
    validated = []
    for index in (0, 1, 2):
        record, packed, original_hashes = validate_native(source_dir / f"sample_{index:05d}", index)
        snapshots.update(original_hashes)
        validated.append((record, packed))
    # One model must use one target-weight tensor and one pair of quantization scales.
    require(len({r["native_files_sha256"]["weight.txt"] for r, _ in validated}) == 1,
            "samples contain different target weights")
    require(all(r["quantization"] == validated[0][0]["quantization"] for r, _ in validated),
            "samples contain different target quantization scales")
    output_dir.mkdir(parents=True, exist_ok=False)
    samples = []
    for record, packed in validated:
        directory = output_dir / f"sample_{record['index']:05d}"
        directory.mkdir(exist_ok=False)
        files = {}
        for name, (words, width) in packed.items():
            path = directory / name
            write_hex_words(path, words, width)
            files[name] = {"sha256": digest(path), "word_bits": width, "records": len(words)}
        record.update(directory=str(directory), relative_directory=directory.name, files=files)
        samples.append(record)
    require(all(Path(path).is_file() and digest(Path(path)) == sha for path, sha in snapshots.items()),
            "native source/checkpoint changed while preparing vectors")
    result = {
        "schema": "part2-current-part1-packed-v1", "status": "READY_FOR_RTL_NOT_SIMULATED",
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "source_directory": str(source_dir), "output_directory": str(output_dir),
        "checkpoint": {"path": str(CHECKPOINT), "sha256": EXPECTED_CHECKPOINT_SHA},
        "fixed_validation_positions": [0, 1, 2],
        "converter_sha256": digest(Path(__file__)),
        "integer_oracle_sha256": digest(ROOT / "Part4_Verification/model/course_integer.py"),
        "source_files_unchanged": True, "protected_source_files": len(snapshots),
        "packed_format": {
            "input": "Spatial y,x order; input channel 0 is the least-significant 4-bit lane",
            "weight": "Kernel ky,kx then slot; slot0 carries output channel7, slot7 carries channel0",
            "raw_and_relu": "Spatial y,x order; output channel0 is the least-significant signed32 lane",
            "encoding": "Fixed-width hexadecimal, one word per line, no headers",
        },
        "independent_raw_values_checked": sum(s["integer_comparison"]["raw_values"] for s in samples),
        "independent_relu_values_checked": sum(s["integer_comparison"]["relu_values"] for s in samples),
        "samples": samples, "rtl_verified": False,
    }
    (output_dir / "manifest.json").write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-dir", type=Path, default=DEFAULT_SOURCE)
    parser.add_argument("--output-dir", type=Path, required=True, help="Fresh directory; never overwrites existing files")
    args = parser.parse_args()
    try:
        result = prepare(args.source_dir, args.output_dir)
    except (ValueError, KeyError, OSError, TypeError, OverflowError) as error:
        print(f"PART2_VECTOR_PREPARATION_FAILED: {error}", file=sys.stderr)
        return 1
    print(json.dumps({"status": result["status"], "manifest": str(args.output_dir.resolve() / "manifest.json"),
                      "samples": len(result["samples"]),
                      "raw_values_checked": result["independent_raw_values_checked"],
                      "relu_values_checked": result["independent_relu_values_checked"]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
