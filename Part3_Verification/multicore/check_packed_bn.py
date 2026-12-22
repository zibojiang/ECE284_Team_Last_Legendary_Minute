"""Export sample 1, or pass signed host readbacks through features.31 and the VGG16 suffix.

Uses the original trained checkpoint. Only the convolution runs on the RTL.
This checks network integration, not end-to-end hardware latency or accuracy.
"""
import argparse
import json
from pathlib import Path
import sys

import numpy as np
import torch

import export_features30 as source
import run_packed as bench

base = bench.base
sys.path.insert(0, str(bench.ROOT / "Part1_Models"))
from software.models.vgg import build_model


def host_values(path):
    values = torch.empty((1, 512, 4, 4), dtype=torch.float64)
    for line in path.read_text(encoding="ascii").splitlines():
        tile, pixel, word = line.split()
        low, pos, packed = 8 * (int(tile) - 1), int(pixel), int(word, 16)
        for lane in range(8):
            code = (packed >> (32 * lane)) & 0xffffffff
            values[0, low + lane, pos // 4, pos % 4] = code - (1 << 32) if code >= (1 << 31) else code
    return values


@torch.inference_mode()
def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--export", type=Path, help="create an additional sample 1 fixture")
    modes.add_argument("--results", type=Path, help="verify two RAW_OUTPUT jobs from run_packed.py")
    args = parser.parse_args()
    torch.set_num_threads(4)
    artifacts = bench.ROOT / "Part1_Models/artifacts"
    path = artifacts / "runs/vgg16_qat_w4a4_20261031_011045/best.pt"
    if source.sha(path) != source.EXPECTED:
        raise ValueError("Unexpected checkpoint")
    ckpt = torch.load(path, map_location="cpu", weights_only=True)
    model = build_model(ckpt["model_config"])
    model.load_state_dict(ckpt["state_dict"], strict=True)
    model.eval()
    layer, bn = model.features[30:32]
    weights = layer.weight_quant.integer(layer.weight)
    scale = float(layer.input_quant.scale.item()) * float(layer.weight_quant.scale.item())

    def sample(index):
        folder = artifacts / f"notebook_runs/20261031/sample_{index:05d}"
        meta = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
        digest = source.sha(folder / "next_input.npy")
        if (meta["checkpoint"]["sha256"] != source.EXPECTED or meta["next_layer_pre_hook"] != "features.30"
                or meta["files"]["next_input.npy"]["sha256"] != digest):
            raise ValueError("Unexpected activation source")
        return torch.from_numpy(np.load(folder / "next_input.npy", allow_pickle=False)), digest

    if args.export:
        if args.export.exists():
            parser.error("Use a fresh directory")
        x, digest = sample(1)
        a = layer.input_quant.integer(x)[0]
        ref = torch.tensor(base.direct_convolution(a.tolist(), weights.tolist()))
        files = source.emit(args.export, a, weights, ref, base.pack)
        if files["weight.hex"]["sha256"] != source.sha(bench.prev.FIXED / "weight.hex"):
            raise ValueError("Weights do not match sample 0")
        base.write_json(args.export / "manifest.json", dict(files=files, layer="features.30", sample=1,
                        source_sha256=digest, checkpoint_sha256=source.EXPECTED))
        return
    data = json.loads((args.results / "summary.json").read_text(encoding="utf-8"))
    if not (data["ok"] and data["args"]["raw_output"] and data["args"]["alternate"]):
        raise ValueError("Expected two different features.30 inputs and RAW_OUTPUT=1")
    run = next(r for r in data["runs"] if r["channels"] == 512 and r["cores"] == 4)
    report = dict(checkpoint=source.EXPECTED, torch=str(torch.__version__), samples=[],
                  scope="RTL convolution raw host response, CPU BN, ReLU and remaining classifier")
    for index, fixture in enumerate((bench.prev.FIXED, bench.SECOND)):
        x, digest = sample(index)
        meta = json.loads((fixture / "manifest.json").read_text(encoding="utf-8"))
        base.verify_fixture(fixture, meta)
        if digest != (meta["sample"]["source_sha256"] if index == 0 else meta["source_sha256"]):
            raise ValueError("Wrong input source")
        for name in ("input.hex", "raw.hex", "weight.hex"):
            if data["fixtures"]["512"][f"{index}/{name}"] != base.sha256(fixture / name):
                raise ValueError("Different simulation fixture")
        host = args.results / "cout512_c4" / str(index) / "host_readback.txt"
        checked = base.check_readback(host, fixture / "raw.hex", 64)
        if checked != run[("cold", "warm")[index]]["checks"]["host"]:
            raise ValueError("Unmatched host response")
        raw = (host_values(host) * scale).float()
        reference = layer(x)
        actual_bn = bn(raw).relu()
        expected_bn = bn(reference).relu()

        def classify(value):
            return model.classifier(model.features[33:](value).flatten(1))

        logits, target = classify(actual_bn), classify(expected_bn)
        for actual, expected in ((raw, reference), (actual_bn, expected_bn), (logits, target)):
            torch.testing.assert_close(actual, expected, rtol=1e-5, atol=1e-5)
        report["samples"].append(dict(index=index, host_sha256=checked["readback_sha256"],
            raw_max_abs=float((raw-reference).abs().max()), bn_relu_max_abs=float((actual_bn-expected_bn).abs().max()),
            logits_max_abs=float((logits-target).abs().max()), top1=int(logits.argmax()), expected_top1=int(target.argmax())))
    print(json.dumps(report, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
