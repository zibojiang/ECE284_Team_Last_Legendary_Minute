"""Two physical layouts of identical convolution tensors and integer outputs."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from Part3_Verification.multicore import run_perf as base


def os_layout(activation: list, weight: list) -> tuple[list[int], list[int]]:
    """OS rows are output pixels, columns are output channels, tokens reduce K."""
    inputs, weights = [], []
    for pixel_tile in range(2):
        for ky in range(3):
            for kx in range(3):
                for ic in range(8):
                    lanes = []
                    for row in range(8):
                        y, x = divmod(pixel_tile * 8 + row, 4)
                        iy, ix = y + ky - 1, x + kx - 1
                        lanes.append(activation[ic][iy][ix] if 0 <= iy < 4 and 0 <= ix < 4 else 0)
                    inputs.append(base.pack(lanes, 4))
    for tile in range(len(weight) // 8):
        for ky in range(3):
            for kx in range(3):
                for ic in range(8):
                    weights.append(base.pack([weight[tile * 8 + c][ic][ky][kx] for c in range(8)], 4))
    return inputs, weights


def check_os_layout(inputs: list[int], weights: list[int], raw: list[int], tiles: int) -> None:
    """Decode the OS memory image and crosscheck against the spatial oracle."""
    if len(inputs) != 144 or len(weights) != tiles * 72 or len(raw) != tiles * 16:
        raise ValueError("Unexpected OS image dimensions")
    for tile in range(tiles):
        for pixel in range(16):
            pixel_tile, row = divmod(pixel, 8)
            lanes = [0] * 8
            for term in range(72):
                a = (inputs[pixel_tile * 72 + term] >> (4 * row)) & 15
                w = weights[tile * 72 + term]
                for c in range(8):
                    value = (w >> (4 * c)) & 15
                    lanes[c] += a * (value - 16 if value & 8 else value)
            if base.pack(lanes, 32) != raw[tile * 16 + pixel]:
                raise ValueError(f"OS layout disagrees with convolution at tile={tile}, pixel={pixel}")


def generate(directory: Path, channels: int, seed: int) -> dict:
    canonical = base.generate_fixture(directory, channels, seed)
    tensors = json.loads((directory / "tensors.json").read_text(encoding="utf-8"))
    inputs, weights = os_layout(tensors["activation_nchw_without_batch"], tensors["weight_oihw"])
    raw = [int(x, 16) for x in (directory / "raw.hex").read_text().splitlines()]
    check_os_layout(inputs, weights, raw, channels // 8)
    files = dict(canonical["files"])
    for name, words in (("os_input.hex", inputs), ("os_weight.hex", weights)):
        path = directory / name
        path.write_text("".join(f"{w:08x}\n" for w in words), encoding="ascii", newline="\n")
        files[name] = {"words": len(words), "width_bits": 32, "sha256": base.sha256(path)}
    record = {
        "shape": canonical["shape"], "seed": seed, "tiles": canonical["tiles"],
        "canonical_fixture_sha256": canonical["fixture_sha256"],
        "fixture_sha256": hashlib.sha256(json.dumps(files, sort_keys=True).encode("ascii")).hexdigest(),
        "files": files, "os_layout_crosscheck": True,
        "dense_convolution_macs": canonical["dense_convolution_macs"],
        "nonpadding_convolution_macs": canonical["nonpadding_convolution_macs"],
        "issued_array_macs": canonical["tiles"] * 144 * 64,
        "input_words_per_tile": {"ws": 36, "os": 144},
        "weight_words_per_tile": 72,
        "layout": "WS lanes=input channels; OS activation lanes=output pixels, weight lanes=output channels",
        "scope": "Each channel tile reloads inputs and weights; all transfers counted. CPU packing time excluded for both.",
    }
    base.write_json(directory / "dataflow_fixture.json", record)
    return record
