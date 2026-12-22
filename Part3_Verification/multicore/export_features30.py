"""CPU-only features.30 probe. Run python -B Part3_Verification/multicore/export_features30.py --root PATH.
Print JSON. Add --vectors DIRECTORY to export sample 0 for the fused testbench.
The fixture's relu.hex checks the current accelerator, before any BatchNorm.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True
import numpy as np
import torch

EXPECTED = "cff2ffd760d19baa81150bf85ad7c92f4207938f6af36553b16fb323e1f61160"
TOL = 1e-5


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def emit(directory, a, w, raw, pack):
    """Same tile/ky/kx/oc and tile/pixel order as run_perf.generate_fixture."""
    directory.mkdir(parents=True, exist_ok=True)
    padded = torch.nn.functional.pad(a, (1, 1, 1, 1)).permute(1, 2, 0).reshape(-1, 8)
    weights = w.reshape(64, 8, 8, 3, 3).permute(0, 3, 4, 1, 2).reshape(-1, 8)
    outputs = raw.reshape(64, 8, 4, 4).permute(0, 2, 3, 1).reshape(-1, 8)
    info = {}
    for name, rows, bits in (("input", padded, 4), ("weight", weights, 4),
                             ("raw", outputs, 32), ("relu", outputs.relu(), 32)):
        path = directory / (name + ".hex")
        data = "".join(f"{pack(lanes, bits):0{2 * bits}x}\n" for lanes in rows.tolist())
        path.write_bytes(data.encode("ascii"))
        info[path.name] = dict(words=len(rows), width_bits=8 * bits, sha256=sha(path))
    return info


@torch.inference_mode()
def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--vectors", type=Path)
    args = parser.parse_args()
    root = args.root.resolve(strict=True)
    if args.vectors and args.vectors.exists():
        parser.error("Choose a new vector directory to preserve existing data.")
    sys.path[:0] = [str(root / "Part1_Models"), str(root)]
    from software.models.vgg import build_model
    from Part3_Verification.multicore.run_perf import direct_convolution, pack
    from Part3_Verification.dataflow.vectors import os_layout, check_os_layout

    torch.set_num_threads(4)
    artifacts = root / "Part1_Models/artifacts"
    path = artifacts / "runs/vgg16_qat_w4a4_20261031_011045/best.pt"
    if sha(path) != EXPECTED:
        raise ValueError("Unrecognized checkpoint digest")
    checkpoint = torch.load(path, map_location="cpu", weights_only=True)
    model = build_model(checkpoint["model_config"])
    model.load_state_dict(checkpoint["state_dict"], strict=True)
    model.eval()
    layer, bn = model.features[30], model.features[31]
    w = layer.weight_quant.integer(layer.weight)
    if tuple(w.shape) != (512, 8, 3, 3) or w.min() < -7 or w.max() > 7:
        raise ValueError("Unexpected features.30 weight layout or codes")
    report = dict(scope="Software only. Raw conv vs PyTorch, OS layout, BN ordering.",
                  checkpoint_sha256=EXPECTED, torch_version=str(torch.__version__),
                  layer="features.30", weight_oihw=list(w.shape), tiles=64,
                  input_scale=layer.input_quant.scale.item(),
                  weight_scale=layer.weight_quant.scale.item(), tolerance=TOL,
                  comparison="ReLU(BN(ReLU(dequantized_raw))) vs ReLU(BN(dequantized_raw))",
                  samples=[])
    for i in range(3):
        folder = artifacts / f"notebook_runs/20261031/sample_{i:05d}"
        source = folder / "next_input.npy"
        manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
        if (manifest["checkpoint"]["sha256"] != EXPECTED or
                manifest["next_layer_pre_hook"] != "features.30" or
                manifest["files"][source.name]["sha256"] != sha(source)):
            raise ValueError(f"Unexpected source for {source}")
        x = torch.from_numpy(np.load(source, allow_pickle=False))
        a = layer.input_quant.integer(x)[0]
        if tuple(a.shape) != (8, 4, 4) or a.min() < 0 or a.max() > 15:
            raise ValueError("Unexpected features.30 input layout or codes")
        raw = torch.tensor(direct_convolution(a.tolist(), w.tolist()))
        words = [pack(row, 32) for row in
                 raw.reshape(64, 8, 16).transpose(1, 2).reshape(-1, 8).tolist()]
        check_os_layout(*os_layout(a.tolist(), w.tolist()), words, 64)
        recovered = raw.double() * layer.input_quant.scale * layer.weight_quant.scale
        error = (recovered - layer(x)[0]).abs().max().item()
        if not error < TOL:
            raise ValueError(f"Unexpected recovery error {error}")
        z = recovered.float().unsqueeze(0)
        diff = (bn(z.relu()).relu() - bn(z).relu()).abs()
        report["samples"].append(dict(sample=i, source_sha256=sha(source),
            raw_range=[raw.min().item(), raw.max().item()], os_layout_match=True,
            max_abs_recovery_error=error, values=raw.numel(),
            premature_relu_differences_gt_tol=int((diff > TOL).sum())))
        if i == 0 and args.vectors:
            report["sample_00000_vectors"] = emit(args.vectors, a, w, raw, pack)
    samples = report["samples"]
    report["values"] = sum(r["values"] for r in samples)
    report["max_abs_recovery_error"] = max(r["max_abs_recovery_error"] for r in samples)
    report["premature_relu_differences_gt_tol"] = sum(
        r["premature_relu_differences_gt_tol"] for r in samples)
    print(json.dumps(report, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()

