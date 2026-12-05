"""Export a squeezed QAT layer and compare integer recovery with a real pre-hook.

Text vectors use one signed-decimal integer per line in C flattening order.
This is an explicit project format, not a claim of compatibility with HW7.
"""

from __future__ import annotations

import argparse
import copy
from datetime import datetime
import hashlib
import json
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import numpy as np
import torch
from torch import nn

from verification.golden.integer_conv2d import accumulation_bound, kernel_partial_sums, required_signed_width


class LayerVerificationError(RuntimeError):
    """Integer recovery did not meet the requested hook-comparison tolerance."""


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _jsonable(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [_jsonable(item) for item in value]
    if isinstance(value, (Path, torch.dtype)):
        return str(value)
    if isinstance(value, torch.Tensor):
        return value.detach().cpu().tolist()
    if isinstance(value, np.generic):
        return value.item()
    return value


def _scalar_scale(quantizer: nn.Module, name: str) -> float:
    scale = quantizer.scale.detach().cpu()
    if scale.numel() != 1:
        raise ValueError(f"{name} must use one per-tensor scale.")
    result = float(scale.item())
    if not np.isfinite(result) or result <= 0:
        raise ValueError(f"{name} scale must be finite and positive.")
    return result


def _codes(quantizer: nn.Module, values: torch.Tensor, name: str) -> np.ndarray:
    if int(quantizer.bits) != 4 or not bool(quantizer.enabled):
        raise ValueError(f"{name} must use enabled 4-bit quantization.")
    if int(quantizer.zero_point) != 0:
        raise ValueError(f"{name} must use zero point zero.")
    codes = quantizer.integer(values).detach().cpu().numpy()
    if not np.issubdtype(codes.dtype, np.integer):
        raise TypeError(f"{name} quantizer did not produce integer codes.")
    lower, upper = int(quantizer.qmin), int(quantizer.qmax)
    if int(codes.min()) < lower or int(codes.max()) > upper:
        raise ValueError(f"{name} codes exceed the quantizer range.")
    if lower < -8 or upper > 15 or upper - lower + 1 > 16:
        raise ValueError(f"{name} quantizer range does not fit four bits.")
    return codes.astype(np.int64, copy=False)


def _sample(
    checkpoint: dict[str, Any], *, data_root: str | Path, sample_index: int,
    split: str, download: bool, synthetic: bool,
) -> tuple[torch.Tensor, dict[str, Any]]:
    from software.training.common import CIFAR_MEAN, CIFAR_STD

    if sample_index < 0:
        raise ValueError("sample_index must be nonnegative.")
    if split not in ("train", "validation", "test"):
        raise ValueError("split must be 'train', 'validation', or 'test'.")
    if synthetic:
        config = checkpoint.get("config", {})
        base_seed = int(config.get("seed", 284)) if isinstance(config, dict) else 284
        seed = base_seed + sample_index
        generator = torch.Generator(device="cpu").manual_seed(seed)
        image = torch.rand((3, 32, 32), generator=generator)
        mean = torch.tensor(CIFAR_MEAN).view(3, 1, 1)
        std = torch.tensor(CIFAR_STD).view(3, 1, 1)
        image = (image - mean) / std
        metadata = {"kind": "synthetic", "seed": seed, "split": split, "index": sample_index, "label": None}
    else:
        from software.training.common import make_datasets

        config = copy.deepcopy(checkpoint.get("config", {}))
        if not isinstance(config, dict):
            raise ValueError("The checkpoint configuration must be a mapping.")
        data_config = config.setdefault("data", {})
        data_config["root"] = str(data_root)
        data_config["augment"] = False
        dataset = make_datasets(config, download=download, synthetic=False)[split]
        if sample_index >= len(dataset):
            raise IndexError(f"sample_index {sample_index} exceeds the {split} dataset size {len(dataset)}.")
        image, label = dataset[sample_index]
        metadata = {"kind": "CIFAR-10", "split": split, "index": sample_index, "label": int(label), "data_root": str(data_root)}
    metadata["normalization"] = {"mean": list(CIFAR_MEAN), "std": list(CIFAR_STD)}
    metadata["purpose"] = "Layer numerical verification, not classification-accuracy measurement."
    return image.unsqueeze(0).cpu(), metadata


def _capture(model: nn.Module, image: torch.Tensor) -> dict[str, Any]:
    model.eval()
    for module in model.modules():
        if callable(getattr(module, "set_observer", None)):
            module.set_observer(False)
    target = model.target_conv
    if target.in_channels != 8 or target.out_channels != 8:
        raise ValueError("The selected convolution must have exactly eight input and output channels.")
    if target.groups != 1 or target.bias is not None or target.padding_mode != "zeros":
        raise ValueError("The integer reference requires a bias-free, ungrouped convolution with zero padding.")
    if not hasattr(target, "input_quant") or not hasattr(target, "weight_quant"):
        raise ValueError("A quantization-aware model checkpoint is required.")
    captured: dict[str, torch.Tensor] = {}

    def target_pre_hook(module: nn.Module, args: tuple[torch.Tensor, ...]) -> None:
        captured["target_input"] = args[0].detach().clone()

    def next_pre_hook(module: nn.Module, args: tuple[torch.Tensor, ...]) -> None:
        captured["next_input"] = args[0].detach().clone()

    handles = [target.register_forward_pre_hook(target_pre_hook)]
    try:
        handles.append(model.get_submodule(model.next_layer_name).register_forward_pre_hook(next_pre_hook))
        with torch.no_grad():
            model(image)
    finally:
        for handle in handles:
            handle.remove()
    if set(captured) != {"target_input", "next_input"}:
        raise RuntimeError("The forward pass did not reach both comparison boundaries.")
    activation_codes = _codes(target.input_quant, captured["target_input"], "activation")
    weight_codes = _codes(target.weight_quant, target.weight.detach(), "weight")
    activation_scale = _scalar_scale(target.input_quant, "activation")
    weight_scale = _scalar_scale(target.weight_quant, "weight")
    partials = kernel_partial_sums(
        activation_codes, weight_codes, stride=target.stride,
        padding=target.padding, dilation=target.dilation,
    )
    raw_psum = partials.sum(axis=(0, 1), dtype=np.int64)
    relu_psum = np.maximum(raw_psum, 0)
    recovered = relu_psum.astype(np.float64) * activation_scale * weight_scale
    next_input = captured["next_input"].cpu().numpy()
    if recovered.shape != next_input.shape:
        raise ValueError(f"Recovered output shape {recovered.shape} does not match next-layer input {next_input.shape}.")
    if not np.isfinite(recovered).all() or not np.isfinite(next_input).all():
        raise ValueError("The recovered or hooked output contains non-finite values.")
    error = float(np.max(np.abs(recovered - next_input.astype(np.float64))))
    return {
        "activation_codes": activation_codes, "weight_codes": weight_codes,
        "partials": partials, "raw_psum": raw_psum, "relu_psum": relu_psum,
        "recovered": recovered, "next_input": next_input,
        "target_input": captured["target_input"].cpu().numpy(),
        "activation_scale": activation_scale, "weight_scale": weight_scale,
        "maximum_absolute_error": error,
    }


def export_layer(
    checkpoint_path: str | Path,
    output_dir: str | Path,
    *,
    data_root: str | Path = "data",
    sample_index: int = 0,
    split: str = "validation",
    download: bool = False,
    synthetic: bool = False,
    dtype: str = "float32",
    tolerance: float = 1e-5,
) -> dict[str, Any]:
    """Export one 8-to-8 layer sample and verify recovery against its next pre-hook.

    CPU float32 is the default numerical-verification mode, matching model
    evaluation precision. Float64 is an explicit diagnostic mode with a separate
    float32 replay. Numerical acceptance also requires matching integer codes;
    neither mode measures test accuracy. A failed primary comparison leaves
    diagnostic files and raises an error.
    """
    from software.training.common import load_checkpoint_model

    if dtype not in ("float64", "float32"):
        raise ValueError("dtype must be 'float64' or 'float32'.")
    if not np.isfinite(tolerance) or tolerance <= 0:
        raise ValueError("tolerance must be finite and positive.")
    checkpoint_path = Path(checkpoint_path)
    if not checkpoint_path.is_file():
        raise FileNotFoundError(f"Checkpoint not found: {checkpoint_path}")
    requested_dtype = torch.float64 if dtype == "float64" else torch.float32
    model, checkpoint = load_checkpoint_model(checkpoint_path, device="cpu", dtype=requested_dtype)
    image, sample_metadata = _sample(
        checkpoint, data_root=data_root, sample_index=sample_index, split=split,
        download=download, synthetic=synthetic,
    )
    result = _capture(model, image.to(dtype=requested_dtype))
    target = model.target_conv
    activation_range = (int(target.input_quant.qmin), int(target.input_quant.qmax))
    weight_range = (int(target.weight_quant.qmin), int(target.weight_quant.qmax))
    terms = int(np.prod(target.weight.shape[1:]))
    theoretical_bound = max(map(abs, activation_range)) * max(map(abs, weight_range)) * terms
    actual_bound = accumulation_bound(result["activation_codes"], result["weight_codes"])
    if theoretical_bound > np.iinfo(np.int32).max:
        raise OverflowError("The conservative full-range dot product does not fit a signed 32-bit accumulator.")
    float32_report: dict[str, Any]
    if dtype == "float32":
        float32_result = result
    else:
        float32_model, _ = load_checkpoint_model(checkpoint_path, device="cpu", dtype=torch.float32)
        float32_result = _capture(float32_model, image.to(dtype=torch.float32))
        del float32_model
    float32_report = {
        "device": "cpu", "model_dtype": "float32", "recovery_dtype": "float64",
        "maximum_absolute_error": float32_result["maximum_absolute_error"],
        "passed_tolerance": bool(float32_result["maximum_absolute_error"] < tolerance),
        "activation_codes_match_export": bool(np.array_equal(float32_result["activation_codes"], result["activation_codes"])),
        "weight_codes_match_export": bool(np.array_equal(float32_result["weight_codes"], result["weight_codes"])),
        "note": (
            "The primary comparison already uses the CPU float32 checkpoint model."
            if dtype == "float32" else
            "Separate checkpoint replay; a float32 failure is retained even when float64 passes."
        ),
    }
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    vectors = {
        "input.txt": result["activation_codes"], "weight.txt": result["weight_codes"],
        "psum.txt": result["relu_psum"], "psum_raw.txt": result["raw_psum"],
        "kernel_psum.txt": result["partials"],
    }
    file_metadata = {}
    for filename, array in vectors.items():
        path = output_dir / filename
        np.savetxt(path, array.reshape(-1, order="C"), fmt="%d")
        file_metadata[filename] = {"shape": list(array.shape), "elements": int(array.size), "sha256": _sha256(path)}
    for filename, key in (("target_input.npy", "target_input"), ("next_input.npy", "next_input"), ("psum_recovered.npy", "recovered")):
        path = output_dir / filename
        np.save(path, result[key], allow_pickle=False)
        file_metadata[filename] = {"shape": list(result[key].shape), "dtype": str(result[key].dtype), "sha256": _sha256(path)}
    passed = bool(result["maximum_absolute_error"] < tolerance)
    fp32_numerical_gate_passed = bool(
        passed and float32_report["passed_tolerance"]
        and float32_report["activation_codes_match_export"]
        and float32_report["weight_codes_match_export"]
    )
    manifest = {
        "schema_version": 1,
        "created_at": datetime.now(ZoneInfo("America/Los_Angeles")).isoformat(timespec="seconds"),
        "checkpoint": {"path": str(checkpoint_path), "sha256": _sha256(checkpoint_path)},
        "configuration_source": checkpoint.get("config_source", checkpoint.get("config_path", "Embedded checkpoint config field")),
        "checkpoint_config": checkpoint.get("config", {}),
        "architecture": model.architecture_config(),
        "target_layer": model.target_layer, "next_layer_pre_hook": model.next_layer_name,
        "sample": sample_metadata,
        "convolution": {
            "input_shape": list(result["activation_codes"].shape),
            "weight_shape": list(result["weight_codes"].shape),
            "output_shape": list(result["relu_psum"].shape),
            "kernel_size": list(target.kernel_size), "stride": list(target.stride),
            "padding": list(target.padding), "dilation": list(target.dilation),
            "groups": target.groups, "bias": False,
        },
        "quantization": {
            "activation": {"bits": 4, "signed": activation_range[0] < 0, "range": list(activation_range), "zero_point": 0, "scale": result["activation_scale"]},
            "weight": {"bits": 4, "signed": weight_range[0] < 0, "range": list(weight_range), "zero_point": 0, "scale": result["weight_scale"]},
        },
        "accumulator": {
            "reference_dtype": "int64", "hardware_width_bits": 32, "signed": True,
            "terms_per_output": terms, "full_code_range_absolute_bound": theoretical_bound,
            "observed_code_absolute_bound": actual_bound,
            "minimum_conservative_signed_width_bits": required_signed_width(theoretical_bound),
            "int32_bound_verified": True,
            "overflow_rule": "No overflow is permitted; full-range bound fits signed int32.",
        },
        "text_format": {
            "encoding": "UTF-8", "number_format": "signed decimal, one integer per line",
            "flattening": "C order: last dimension varies fastest",
            "input_layout": "NCHW", "weight_layout": "OIHW", "output_layout": "NCHW",
            "kernel_psum_layout": "KH,KW,N,O,OH,OW",
            "psum_semantics": "psum.txt is the final integer result after accumulation and ReLU; psum_raw.txt precedes ReLU.",
            "compatibility": "Project interchange format; adapt to the course HW7/testbench format when available.",
        },
        "verification": {
            "device": "cpu", "model_dtype": dtype, "recovery_dtype": "float64",
            "hook_boundary": "Cloned next-convolution input before its internal activation quantizer.",
            "recovery": "ReLU(integer convolution) * activation_scale * weight_scale",
            "maximum_absolute_error": result["maximum_absolute_error"],
            "tolerance": tolerance, "comparison": "maximum_absolute_error < tolerance",
            "passed": passed, "float32_replay": float32_report,
            "fp32_numerical_gate_passed": fp32_numerical_gate_passed,
            "fp32_numerical_gate_criterion": (
                "Primary comparison passes, CPU float32 hook error is below tolerance, "
                "and both activation and weight integer codes match the exported vectors."
            ),
            "mode": "float32_numerical_verification" if dtype == "float32" else "float64_diagnostic",
            "accuracy_claim": "None; the numerical gate does not establish Part 1 accuracy or overall completion.",
        },
        "files": file_metadata,
    }
    manifest = _jsonable(manifest)
    (output_dir / "manifest.json").write_text(json.dumps(manifest, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    if not passed:
        raise LayerVerificationError(
            f"Recovered output error {result['maximum_absolute_error']:.9g} is not below {tolerance:.9g}; "
            f"diagnostics were written to {output_dir}."
        )
    return manifest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkpoint", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--data-root", type=Path, default=Path("data"))
    parser.add_argument("--sample-index", type=int, default=0)
    parser.add_argument("--split", choices=("train", "validation", "test"), default="validation")
    parser.add_argument("--download", action="store_true", help="Explicitly allow CIFAR-10 download.")
    parser.add_argument("--synthetic", action="store_true", help="Use a seeded synthetic sample; does not measure accuracy.")
    parser.add_argument("--dtype", choices=("float32", "float64"), default="float32", help="Use float32 for the numerical gate; float64 is diagnostic.")
    parser.add_argument("--tolerance", type=float, default=1e-5)
    args = parser.parse_args(argv)
    try:
        manifest = export_layer(
            args.checkpoint, args.output_dir, data_root=args.data_root,
            sample_index=args.sample_index, split=args.split, download=args.download,
            synthetic=args.synthetic, dtype=args.dtype, tolerance=args.tolerance,
        )
    except (ValueError, RuntimeError, OSError, IndexError, TypeError, OverflowError) as error:
        parser.exit(1, f"Layer export failed: {error}\n")
    verification = manifest["verification"]
    print(f"Exported {manifest['target_layer']} to {args.output_dir}")
    print(f"CPU {args.dtype} recovery maximum absolute error: {verification['maximum_absolute_error']:.9g} < {args.tolerance:.9g}")
    replay = verification["float32_replay"]
    status = "PASS" if replay["passed_tolerance"] else "FAIL"
    print(f"CPU float32 hook comparison: {status}, maximum absolute error {replay['maximum_absolute_error']:.9g}")
    if not replay["activation_codes_match_export"] or not replay["weight_codes_match_export"]:
        print("Float32 replay produced different integer codes; see manifest.json for details.")
    if verification["fp32_numerical_gate_passed"]:
        print("PASS: CPU float32 numerical gate. Classification accuracy has not been assessed by this export.")
        return 0
    print("DIAGNOSTIC ONLY: the selected-dtype comparison passed, but the CPU float32 numerical gate did not. Classification accuracy has not been assessed.")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
