#!/usr/bin/env python3
"""Convert verified Part 1 decimal exports into course-template RTL fixtures.

This bridge uses only the Python standard library. It does not load or run the
neural network: it verifies the supplied checkpoint's SHA256 against the export
and classification evaluation, checks every exported artifact's hash, and
recomputes the layer's integer convolution independently before writing files.

The original decimal input/weight/psum files remain next to the generated
binary course files so the RTL comparison can be traced to the Part 1 export.
"""

import argparse
import hashlib
import json
import math
import shutil
from pathlib import Path

from generate_vectors import course_vectors_from_tensors, pack


REPOSITORY = Path(__file__).resolve().parents[2]
CASE_NAME = "trained_validation_0000"


def sha256(path):
    """Hash large checkpoints without holding their complete contents in RAM."""
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def matches_export_sha256(path, expected):
    """Keep binary hashes exact; allow checkout newlines only for text vectors."""
    if sha256(path) == expected:
        return True
    return (path.suffix == ".txt" and
            hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest() == expected)


def require(condition, message):
    """Use explicit checks so running Python with -O cannot bypass verification."""
    if not condition:
        raise ValueError(message)


def display_path(path):
    """Prefer repository-relative provenance paths for reproducible metadata."""
    resolved = path.resolve()
    return str(resolved.relative_to(REPOSITORY) if resolved.is_relative_to(REPOSITORY) else resolved)


def read_decimal(path, elements, lower, upper):
    lines = path.read_text(encoding="utf-8").splitlines()
    require(len(lines) == elements, f"{path}: expected {elements} decimal integers")
    require(all(line.strip() and len(line.split()) == 1 for line in lines),
            f"{path}: expected exactly one decimal integer on each line")
    values = [int(line, 10) for line in lines]
    require(all(lower <= value <= upper for value in values), f"{path}: integer code outside range")
    return values


def channel_first_words(values):
    """Repack 128 NCHW scalars as 16 pixels, each holding eight channel lanes."""
    return [pack([values[c * 16 + pixel] for c in range(8)], 32) for pixel in range(16)]


def prepare(export_dir, checkpoint, output_dir, evaluation):
    export_path = export_dir / "manifest.json"
    export = json.loads(export_path.read_text(encoding="utf-8"))
    evaluation_result = json.loads(evaluation.read_text(encoding="utf-8"))
    checkpoint_hash = sha256(checkpoint)
    require(checkpoint_hash == export["checkpoint"]["sha256"],
            "Checkpoint SHA256 does not match the Part 1 export manifest")
    require(checkpoint_hash == evaluation_result["checkpoint_sha256"],
            "Checkpoint SHA256 does not match the final test evaluation")
    metrics = evaluation_result["metrics"]
    require(evaluation_result["split"] == "test" and not evaluation_result["synthetic"]
            and metrics["full_dataset"] and metrics["samples"] == 10000
            and metrics["accuracy"] > 90
            and evaluation_result["acceptance"]["accuracy_pass"],
            "Checkpoint evaluation does not establish the required full-test accuracy >90%")

    # Validate every artifact listed by the exporter, including the NumPy
    # float references, without requiring NumPy or deserializing the arrays.
    for filename, metadata in export["files"].items():
        require(Path(filename).name == filename, f"Unexpected export artifact path: {filename}")
        require(matches_export_sha256(export_dir / filename, metadata["sha256"]),
                f"Export SHA256 mismatch: {filename}")

    convolution = export["convolution"]
    for name, expected in {
        "input_shape": [1, 8, 4, 4], "weight_shape": [8, 8, 3, 3],
        "output_shape": [1, 8, 4, 4], "kernel_size": [3, 3], "stride": [1, 1],
        "padding": [1, 1], "dilation": [1, 1], "groups": 1, "bias": False,
    }.items():
        require(convolution[name] == expected, f"Unsupported convolution {name}: {convolution[name]}")
    text_format = export["text_format"]
    require(text_format["input_layout"] == "NCHW" and text_format["weight_layout"] == "OIHW"
            and text_format["output_layout"] == "NCHW", "Unsupported export tensor layout")
    for name, signed, bounds in (("activation", False, [0, 15]), ("weight", True, [-7, 7])):
        quantization = export["quantization"][name]
        require(quantization["bits"] == 4 and quantization["signed"] == signed
                and quantization["range"] == bounds and quantization["zero_point"] == 0,
                f"Unsupported {name} quantization")
    recovery = export["verification"]
    recovery_error = recovery["maximum_absolute_error"]
    require(recovery["device"] == "cpu" and recovery["model_dtype"] == "float32"
            and recovery["passed"] and recovery["fp32_numerical_gate_passed"]
            and math.isfinite(recovery_error) and recovery_error < 1e-5,
            "Export did not pass the CPU float32 recovery gate (<1e-5)")

    decimal_specs = {
        "input.txt": (128, 0, 15), "weight.txt": (576, -7, 7),
        "psum_raw.txt": (128, -(1 << 31), (1 << 31) - 1),
        "psum.txt": (128, 0, (1 << 31) - 1),
        "kernel_psum.txt": (1152, -(1 << 31), (1 << 31) - 1),
    }
    decimals = {}
    for name, (elements, lower, upper) in decimal_specs.items():
        require(export["files"][name]["elements"] == elements,
                f"Unexpected exported element count: {name}")
        decimals[name] = read_decimal(export_dir / name, elements, lower, upper)
    activation = [[[decimals["input.txt"][c * 16 + y * 4 + x]
                    for x in range(4)] for y in range(4)] for c in range(8)]
    weight = [[[[decimals["weight.txt"][((c * 8 + r) * 3 + ky) * 3 + kx]
                 for kx in range(3)] for ky in range(3)] for r in range(8)] for c in range(8)]
    vectors = course_vectors_from_tensors(
        activation, weight,
        expected_raw=channel_first_words(decimals["psum_raw.txt"]),
        expected_relu=channel_first_words(decimals["psum.txt"]),
    )
    # Also compare all 9x8x4x4 exported tap partials against the independently
    # replayed token stream: one 16-word region per tap, one word per pixel.
    kernel_words = vectors["kernel_psum.txt"][0]
    for tap in range(9):
        for y in range(4):
            for x in range(4):
                source_lanes = [decimals["kernel_psum.txt"][(tap * 8 + c) * 16 + y * 4 + x]
                                for c in range(8)]
                address = tap * 16 + y * 4 + x
                require(kernel_words[address] == pack(source_lanes, 32),
                        f"Exported kernel psum disagrees with scalar oracle at tap={tap}, y={y}, x={x}")

    # All provenance and numerical checks above finish before any output write.
    case_dir = output_dir / CASE_NAME
    course_dir = case_dir / "course"
    course_dir.mkdir(parents=True, exist_ok=True)
    files = {}
    for name, (values, width) in vectors.items():
        contents = f"ECE284\nWIDTH_{width}\nDATA\n" + "".join(f"{value:0{width}b}\n" for value in values)
        path = course_dir / name
        path.write_text(contents, encoding="ascii")
        files[f"course/{name}"] = {"words": len(values), "width_bits": width, "sha256": sha256(path)}
    for name, (elements, _, _) in decimal_specs.items():
        shutil.copyfile(export_dir / name, case_dir / name)
        files[name] = {"elements": elements, "format": "signed decimal, one integer per line",
                       "sha256": sha256(case_dir / name)}
    for source, name in ((export_path, "export_manifest.json"), (evaluation, "final_test.json")):
        shutil.copyfile(source, case_dir / name)
        files[name] = {"sha256": sha256(case_dir / name)}
    raw = decimals["psum_raw.txt"]
    metadata = {
        "schema_version": 1,
        "format": "course binary files: three one-token header lines, then packed binary words",
        "dataflow": "output stationary; array rows are output pixels, columns are output channels",
        "activation": "unsigned 4-bit, [0, 15]",
        "weight": "signed 4-bit, [-7, 7]",
        "psum": "signed 32-bit, two's complement",
        "shape": {"input": [8, 4, 4], "weight": [8, 8, 3, 3], "output": [8, 4, 4]},
        "padding": 1,
        "stride": 1,
        "provenance": {
            "source": "real trained Part 1 checkpoint export; no synthetic tensors",
            "export_directory": display_path(export_dir),
            "export_manifest_sha256": sha256(export_path),
            "checkpoint": display_path(checkpoint),
            "checkpoint_sha256": checkpoint_hash,
            "evaluation": display_path(evaluation),
            "evaluation_sha256": sha256(evaluation),
            "test_accuracy_percent": metrics["accuracy"],
            "test_samples": metrics["samples"],
            "sample": export["sample"],
            "target_layer": export["target_layer"],
            "exported_artifact_hashes_verified": len(export["files"]),
            "source_text_format": text_format,
            "recovery_gate": recovery,
            "source_decimal_counts": {name: spec[0] for name, spec in decimal_specs.items()},
            "source_decimal_sha256": {name: export["files"][name]["sha256"] for name in decimal_specs},
            "independent_scalar_convolution_matches_export": True,
            "independent_kernel_partials_match_export": True,
        },
        "ordering": {
            "source_input": "NCHW C order: input[c*16+y*4+x]",
            "source_weight": "OIHW C order: weight[((c*8+r)*3+ky)*3+kx]",
            "source_output": "NCHW C order: psum[c*16+y*4+x]",
            "activation_tile<t>.txt": "72 tokens, 8*tap+input channel; output pixel 8*t+r at bits [4*r+:4]",
            "weight_itile0_otile0_kij<tap>.txt": "tap=3*ky+kx; input channels 0..7; output channel c at bits [4*c+:4]",
            "kernel_psum.txt": "tap*16+y*4+x; output channel c at bits [32*c+:32]",
            "acc_addr.txt": "pixel=y*4+x then tap=3*ky+kx; PMEM address=16*tap+pixel",
            "out.txt": "16 pixels y*4+x; eight signed channel lanes before ReLU",
            "relu.txt": "16 pixels y*4+x; eight channel lanes after ReLU",
            "hardware_output": "convert packed pixel words back to NCHW before comparing decimal psum.txt",
        },
        "cases": {CASE_NAME: {
            "raw_min": min(raw), "raw_max": max(raw),
            "positive_outputs": sum(value > 0 for value in raw),
            "negative_outputs": sum(value < 0 for value in raw),
            "zero_outputs": sum(value == 0 for value in raw),
            "files": files,
        }},
    }
    (output_dir / "cases.txt").write_text(CASE_NAME + "\n", encoding="ascii")
    (output_dir / "manifest.json").write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    print(f"PASS: checkpoint {checkpoint_hash}, test accuracy {metrics['accuracy']}%")
    print(f"PASS: all {len(export['files'])} source artifact hashes and CPU float32 recovery gate")
    print("PASS: 128 raw + 128 ReLU + 1152 kernel partial scalars match independent convolution")
    print(f"Prepared {len(vectors)} course files in {display_path(course_dir)}")
    return metadata


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--export-dir", type=Path,
                        default=REPOSITORY / "artifacts/vectors/part4_trained_validation_0000")
    parser.add_argument("--checkpoint", type=Path, default=REPOSITORY / "artifacts/runs/qat_w4a4/best.pt")
    parser.add_argument("--output-dir", type=Path, default=REPOSITORY / "artifacts/sim/part4/vectors")
    parser.add_argument("--evaluation", type=Path,
                        help="Defaults to final_test.json beside the selected checkpoint")
    args = parser.parse_args()
    try:
        prepare(args.export_dir, args.checkpoint, args.output_dir,
                args.evaluation or args.checkpoint.parent / "final_test.json")
    except (OSError, ValueError, KeyError) as error:
        parser.exit(1, f"ERROR: {error}\n")


if __name__ == "__main__":
    main()
