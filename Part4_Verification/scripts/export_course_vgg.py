"""Export same-forward QAT capture to independently verified full-layer vectors."""

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys

import torch

from Part4_Verification.model.course_integer import direct_conv2d, relu_tensor, spatial_words, kernel_words, write_hex_words


SCHEMA = "course-vgg-vectors-v1"


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write_json(path, value):
    Path(path).write_text(json.dumps(value, indent=2, ensure_ascii=False)+"\n", encoding="utf-8")


def error_metrics(recovered, observed):
    if recovered.shape != observed.shape:
        return {"shape_match": False, "recovered_shape": list(recovered.shape),
                "observed_shape": list(observed.shape), "below_1e_5": False, "below_1e_3": False}
    observed = observed.to(torch.float64)
    if not torch.isfinite(recovered).all() or not torch.isfinite(observed).all():
        raise ValueError("nonfinite recovery or observed prehook")
    error = (recovered-observed).abs()
    flat = int(error.argmax())
    coord = []
    for size in reversed(error.shape):
        coord.append(flat % size)
        flat //= size
    coord.reverse()
    key = tuple(coord)
    maximum = float(error.max())
    return {"shape_match": True, "shape": list(observed.shape),
            "max_absolute_error": maximum, "mean_absolute_error": float(error.mean()),
            "max_error_coordinate_nchw": coord, "recovered_value": float(recovered[key]),
            "observed_value": float(observed[key]), "below_1e_5": maximum < 1e-5,
            "below_1e_3": maximum < 1e-3, "comparison_dtype": "float64; original observed values preserved"}


def export_capture(capture_path, output):
    capture_path, output = Path(capture_path).resolve(), Path(output).resolve()
    capture = torch.load(capture_path, map_location="cpu", weights_only=True)
    if capture.get("schema") != "course-vgg-w4a4-v1":
        raise ValueError("unsupported capture schema")
    metadata = capture["metadata"]
    target = metadata["target"]
    for field, expected in {"kernel_size": [3, 3], "padding": [1, 1], "stride": [1, 1],
                            "dilation": [1, 1], "groups": 1, "bias": None,
                            "in_channels": 8, "out_channels": 8}.items():
        if target[field] != expected:
            raise ValueError(f"RTL contract does not support {field}={target[field]}")
    output.mkdir(parents=True, exist_ok=False)
    manifest = {"schema": SCHEMA, "created_utc": datetime.now(timezone.utc).isoformat(),
                "capture_path": str(capture_path), "capture_sha256": digest(capture_path),
                "model_metadata": metadata, "scope": "full target layer, not full network RTL",
                "contract": {"activation": "uint4", "weight": "signed4, -8 unused by this QAT",
                             "psum": "signed32 two's complement; exact target sums fit",
                             "lane0": "least significant bits", "input_order": "y,x,packed ic",
                             "weight_order": "ky,kx,slot=7-oc,packed ic",
                             "output_order": "y,x,packed oc", "file_header": None,
                             "encoding": "ASCII lowercase hex, one fixed-width word per line",
                             "psum_stage": "after full 72-term accumulation and RTL SFU ReLU",
                             "raw_psum_stage": "after full accumulation, before ReLU",
                             "bias": None, "za": 0, "zw": 0, "padding_integer": 0,
                             "hardware_core_parameter": {"ACT_UNSIGNED": 1}},
                "exporter_sha256": digest(__file__),
                "oracle_sha256": digest(Path(__file__).resolve().parents[1]/"model/course_integer.py"),
                "samples": []}
    seen = set()
    for sample in capture["samples"]:
        index = int(sample["index"])
        if index in seen:
            raise ValueError("duplicate capture sample index")
        seen.add(index)
        if not sample["capture_eval"] or not sample["quantizer_parameters_frozen"]:
            raise ValueError("capture not immutable eval forward")
        if sample["za"] != 0 or sample["zw"] != 0:
            raise ValueError("nonzero zero point needs explicit hardware compensation")
        qa, qw = sample["qa"], sample["qw"]
        if qa.ndim != 4 or qa.shape[0] != 1 or qa.shape[1] != 8 or qw.shape != (8, 8, 3, 3):
            raise ValueError("incorrect target tensor shapes")
        if not torch.equal(qa, qa.to(torch.int64).to(qa.dtype)) or not torch.equal(qw, qw.to(torch.int64).to(qw.dtype)):
            raise ValueError("capture integer operands contain fractions")
        if int(qa.min()) < 0 or int(qa.max()) > 15 or int(qw.min()) < -7 or int(qw.max()) > 7:
            raise ValueError("QAT operands outside declared integer range")
        h, w = qa.shape[2:]
        if h*w > 182:
            raise ValueError("layer does not fit this explicit SRAM mapping; no silent truncation")
        sa, sw = float(sample["sa"]), float(sample["sw"])
        if not (sa > 0 and sw > 0):
            raise ValueError("invalid quantization scale")
        a, weights = qa[0].to(torch.int64).tolist(), qw.to(torch.int64).tolist()
        # Deliberately independent of vector order, PE timing and memory addresses.
        raw = direct_conv2d(a, weights, padding=1)
        relu = relu_tensor(raw)
        raw_tensor = torch.tensor(raw, dtype=torch.float64).unsqueeze(0)
        recovered_raw = raw_tensor * (sa*sw)
        recovered = torch.relu(recovered_raw)
        metrics = error_metrics(recovered, sample["next_prehook"])
        raw_metrics = error_metrics(recovered_raw, sample["target_raw"])
        if not torch.equal(sample["target_output"], sample["next_prehook"]):
            raise ValueError("target ReLU output differs from actual next prehook")
        name = f"sample-{index:05d}"
        directory = output/name
        directory.mkdir()
        words = {"input.txt": (spatial_words(a, 4), 32), "weight.txt": (kernel_words(weights), 32),
                 "raw_psum.txt": (spatial_words(raw, 32), 256), "psum.txt": (spatial_words(relu, 32), 256)}
        files = {}
        for filename, (values, bits) in words.items():
            path = directory/filename
            write_hex_words(path, values, bits)
            files[filename] = {"sha256": digest(path), "records": len(values), "word_bits": bits}
        raw_flat = [v for channel in raw for row in channel for v in row]
        entry = {"directory": name, "index": index, "label": int(sample["label"]),
                 "split": metadata["dataset"]["capture_split"], "input_shape": list(qa.shape),
                 "weight_shape": list(qw.shape), "output_shape": list(sample["next_prehook"].shape),
                 "output_values": 8*h*w, "sa": sa, "sw": sw, "za": 0, "zw": 0,
                 "integer_range_observed": {"activation": [int(qa.min()), int(qa.max())],
                                            "weight": [int(qw.min()), int(qw.max())],
                                            "raw_psum": [min(raw_flat), max(raw_flat)]},
                 "raw_sign_counts": {"negative": sum(v < 0 for v in raw_flat),
                                     "zero": sum(v == 0 for v in raw_flat), "positive": sum(v > 0 for v in raw_flat)},
                 "software_error": metrics, "raw_software_error": raw_metrics,
                 "next_internal_quantization_error": error_metrics(sample["next_prehook"].double(),
                                                                     sample["next_quantized_input"]),
                 "files": files}
        write_json(directory/"oracle.json", {"activation_chw": a, "weight_oihw": weights,
                                            "raw_chw": raw, "relu_chw": relu})
        files["oracle.json"] = {"sha256": digest(directory/"oracle.json"), "kind": "independent oracle evidence"}
        manifest["samples"].append(entry)
        print(f"sample={index} outputs={8*h*w} max_abs={metrics['max_absolute_error']:.12g} "
              f"strict={metrics['below_1e_5']} raw_range={min(raw_flat)}/{max(raw_flat)}", flush=True)
    if len(seen) < 3:
        raise ValueError("export requires at least three distinct prespecified samples")
    if sorted(seen) != sorted(metadata["dataset"]["capture_indices"]):
        raise ValueError("capture selection differs from metadata")
    manifest["software_strict_pass"] = all(s["software_error"]["below_1e_5"] for s in manifest["samples"])
    manifest["total_output_values"] = sum(s["output_values"] for s in manifest["samples"])
    write_json(output/"manifest.json", manifest)
    return manifest


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--capture", required=True, type=Path)
    p.add_argument("--output", required=True, type=Path)
    a = p.parse_args(argv)
    try:
        manifest = export_capture(a.capture, a.output)
    except (ValueError, KeyError, OSError, RuntimeError, TypeError) as error:
        print(f"EXPORT_FAIL {error}", file=sys.stderr)
        return 2
    # Still retain all unrounded results when strict recovery fails.
    return 0 if manifest["software_strict_pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
