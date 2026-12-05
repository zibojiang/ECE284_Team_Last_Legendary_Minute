#!/usr/bin/env python3
"""Generate deterministic W4A4 convolution fixtures using scalar Python only.

This is an independent numerical oracle: it imports neither the training model
nor the RTL model. The supplemental hexadecimal fixtures preselect an
activation vector for each kernel tap/output pixel and serve the preserved
weight-stationary command core. The course-template binary fixtures feed the
output-stationary core: every word is one operand vector of one token, i.e.
of one (kernel tap, input channel) term, with a lane per output pixel for
activations and a lane per output channel for weights. Both formats put lane
zero in the least significant bits.
"""

import argparse
import hashlib
import json
import random
from pathlib import Path


CHANNELS = 8
HEIGHT = WIDTH = 4
KERNEL = 3
PADDING = 1
CASES = ("random_7", "random_23", "random_284", "extrema", "negative", "zero", "impulse")
ARRAY_ROWS = 8  # Output pixels whose partial sums the array holds at once.
PIXEL_TILES = HEIGHT * WIDTH // ARRAY_ROWS


def pack(values, lane_width):
    """Represent signed lanes as two's complement without cross-lane carry."""
    mask = (1 << lane_width) - 1
    return sum((value & mask) << (lane * lane_width) for lane, value in enumerate(values))


def tensors(case_name):
    """Return activation[channel][y][x] and weight[out][in][ky][kx]."""
    rng = random.Random(int(case_name.split("_")[1]) if case_name.startswith("random_") else 0)
    activation = [[[0 for _ in range(WIDTH)] for _ in range(HEIGHT)] for _ in range(CHANNELS)]
    weight = [[[[0 for _ in range(KERNEL)] for _ in range(KERNEL)]
               for _ in range(CHANNELS)] for _ in range(CHANNELS)]
    for channel in range(CHANNELS):
        for y in range(HEIGHT):
            for x in range(WIDTH):
                if case_name.startswith("random_"):
                    value = rng.randrange(16)
                elif case_name in ("extrema", "negative"):
                    value = 15
                elif case_name == "impulse":
                    value = channel + 8 if (y, x) == (channel // 4, channel % 4) else 0
                else:
                    value = 0
                activation[channel][y][x] = value
    for output_channel in range(CHANNELS):
        for input_channel in range(CHANNELS):
            for ky in range(KERNEL):
                for kx in range(KERNEL):
                    if case_name.startswith("random_"):
                        value = rng.randrange(-7, 8)
                    elif case_name == "extrema":
                        value = 7 if output_channel % 2 == 0 else -7
                    elif case_name == "negative":
                        value = -(input_channel % 7 + 1)
                    elif case_name == "impulse":
                        value = (3 * output_channel + 5 * input_channel + 3 * ky + kx) % 15 - 7
                    else:
                        # Nonzero weights ensure the zero test checks the datapath.
                        value = (output_channel + input_channel + ky + kx) % 15 - 7
                    weight[output_channel][input_channel][ky][kx] = value
    return activation, weight


def vectors_for(case_name):
    activation, weight = tensors(case_name)
    inputs, weights, taps = [], [], []
    partials = []
    for ky in range(KERNEL):
        for kx in range(KERNEL):
            for output_channel in range(CHANNELS):
                weights.append(pack([weight[output_channel][r][ky][kx] for r in range(CHANNELS)], 4))
            for y in range(HEIGHT):
                for x in range(WIDTH):
                    iy, ix = y + ky - PADDING, x + kx - PADDING
                    lanes = [activation[r][iy][ix] if 0 <= iy < HEIGHT and 0 <= ix < WIDTH else 0
                             for r in range(CHANNELS)]
                    inputs.append(pack(lanes, 4))
                    result = [sum(lanes[r] * weight[c][r][ky][kx] for r in range(CHANNELS))
                              for c in range(CHANNELS)]
                    partials.append(result)
                    taps.append(pack(result, 32))
    # Compute the final result directly from the tensors, independently from
    # the tap-generation loop; then cross-check the decomposition used by RTL.
    raw, relu, signed_raw = [], [], []
    for y in range(HEIGHT):
        for x in range(WIDTH):
            result = []
            for c in range(CHANNELS):
                total = 0
                for r in range(CHANNELS):
                    for ky in range(KERNEL):
                        for kx in range(KERNEL):
                            iy, ix = y + ky - PADDING, x + kx - PADDING
                            if 0 <= iy < HEIGHT and 0 <= ix < WIDTH:
                                total += activation[r][iy][ix] * weight[c][r][ky][kx]
                assert total == sum(partials[tap * HEIGHT * WIDTH + y * WIDTH + x][c]
                                    for tap in range(KERNEL * KERNEL))
                result.append(total)
            signed_raw.extend(result)
            raw.append(pack(result, 32))
            relu.append(pack([max(0, value) for value in result], 32))
    return {"input.hex": (inputs, 32), "weight.hex": (weights, 32),
            "tap.hex": (taps, 256), "raw.hex": (raw, 256), "relu.hex": (relu, 256)}, {
                "raw_min": min(signed_raw), "raw_max": max(signed_raw),
                "positive_outputs": sum(value > 0 for value in signed_raw),
                "negative_outputs": sum(value < 0 for value in signed_raw),
                "zero_outputs": sum(value == 0 for value in signed_raw),
            }


def course_vectors_from_tensors(activation, weight, expected_raw=None, expected_relu=None):
    """Build the output-stationary course-template fixtures.

    Args:
        activation: Integer nested lists with shape [8][4][4], codes 0..15.
        weight: Integer nested lists with shape [8][8][3][3], codes -7..7.
        expected_raw: Optional 16 packed 256-bit words, pixel order y*4+x.
        expected_relu: Optional 16 packed 256-bit words, pixel order y*4+x.

    Returns a dictionary mapping filename to (packed integer words, width).
    Each output word has eight signed 32-bit lanes, channel zero in low bits.
    The function is pure: it performs no file access and never mutates inputs.

    The array holds eight output pixels (rows) by eight output channels
    (columns), so the 16 output pixels form two pixel tiles. One token is one
    term (kernel tap, input channel) of the convolution sum. Its activation
    word carries, for each of the tile's eight output pixels, the padded input
    value that pixel needs for that term. Its weight word carries the weight
    of that term for each of the eight output channels. A tile therefore
    needs 72 activation words; the 72 weight words serve both tiles.

    The packed words are decoded again and replayed token by token, the way
    the array accumulates them. The replay is checked against direct scalar
    convolution and supplied expected outputs. A mismatch raises ValueError
    even when Python is run with assertions disabled.
    """
    def validate_tensor(value, shape, lower, upper, name):
        if shape:
            if not isinstance(value, (list, tuple)) or len(value) != shape[0]:
                raise ValueError(f"{name}: expected dimension {shape[0]}")
            for index, child in enumerate(value):
                validate_tensor(child, shape[1:], lower, upper, f"{name}[{index}]")
        elif type(value) is not int or not lower <= value <= upper:
            raise ValueError(f"{name}: expected integer in [{lower}, {upper}], got {value!r}")

    validate_tensor(activation, [CHANNELS, HEIGHT, WIDTH], 0, 15, "activation")
    validate_tensor(weight, [CHANNELS, CHANNELS, KERNEL, KERNEL], -7, 7, "weight")
    for name, expected in (("expected_raw", expected_raw), ("expected_relu", expected_relu)):
        if expected is not None:
            validate_tensor(expected, [HEIGHT * WIDTH], 0, (1 << 256) - 1, name)
    pixels = HEIGHT * WIDTH
    taps = [(ky, kx) for ky in range(KERNEL) for kx in range(KERNEL)]

    def window(pixel, ky, kx, channel):
        """Return the padded input value one output pixel needs for one term."""
        y, x = divmod(pixel, WIDTH)
        iy, ix = y + ky - PADDING, x + kx - PADDING
        return activation[channel][iy][ix] if 0 <= iy < HEIGHT and 0 <= ix < WIDTH else 0

    vectors = {}
    for tile in range(PIXEL_TILES):
        vectors[f"activation_tile{tile}.txt"] = ([
            pack([window(tile * ARRAY_ROWS + lane, ky, kx, r) for lane in range(ARRAY_ROWS)], 4)
            for ky, kx in taps
            for r in range(CHANNELS)
        ], 32)
    for tap, (ky, kx) in enumerate(taps):
        vectors[f"weight_itile0_otile0_kij{tap}.txt"] = ([
            pack([weight[c][r][ky][kx] for c in range(CHANNELS)], 4)
            for r in range(CHANNELS)
        ], 32)

    def unpack(word, count, signed):
        """Decode nibble lanes independently from the packing expressions."""
        values = [(word >> (4 * lane)) & 15 for lane in range(count)]
        return [value - 16 if signed and value >= 8 else value for value in values]

    # kernel_partials[tap][pixel][channel]: the sum the array holds if it is
    # unloaded after the eight tokens of one tap (the tap-wise schedule).
    kernel_partials = [[[0] * CHANNELS for _ in range(pixels)] for _ in taps]
    for tile in range(PIXEL_TILES):
        activation_words = vectors[f"activation_tile{tile}.txt"][0]
        for tap in range(len(taps)):
            weight_words = vectors[f"weight_itile0_otile0_kij{tap}.txt"][0]
            for r in range(CHANNELS):
                west = unpack(activation_words[tap * CHANNELS + r], ARRAY_ROWS, signed=False)
                north = unpack(weight_words[r], CHANNELS, signed=True)
                for lane in range(ARRAY_ROWS):
                    for c in range(CHANNELS):
                        kernel_partials[tap][tile * ARRAY_ROWS + lane][c] += west[lane] * north[c]
    vectors["kernel_psum.txt"] = ([
        pack(kernel_partials[tap][pixel], 32)
        for tap in range(len(taps))
        for pixel in range(pixels)
    ], 256)

    gather_addresses, raw, relu = [], [], []
    for pixel in range(pixels):
        y, x = divmod(pixel, WIDTH)
        # Windows are already aligned per output pixel, so the nine tap
        # results of one pixel sit at the same offset in every tap region.
        gather_addresses.extend(tap * pixels + pixel for tap in range(len(taps)))
        result = []
        for c in range(CHANNELS):
            replayed = sum(kernel_partials[tap][pixel][c] for tap in range(len(taps)))
            direct = 0
            for r in range(CHANNELS):
                for ky in range(KERNEL):
                    for kx in range(KERNEL):
                        iy, ix = y + ky - PADDING, x + kx - PADDING
                        if 0 <= iy < HEIGHT and 0 <= ix < WIDTH:
                            direct += activation[r][iy][ix] * weight[c][r][ky][kx]
            if replayed != direct:
                raise ValueError(f"Token replay/direct mismatch at output[{c}][{y}][{x}]")
            result.append(replayed)
        raw.append(pack(result, 32))
        relu.append(pack([max(0, value) for value in result], 32))
    if expected_raw is not None and raw != list(expected_raw):
        raise ValueError("Course scalar convolution does not match supplied pre-ReLU golden outputs")
    if expected_relu is not None and relu != list(expected_relu):
        raise ValueError("Course scalar convolution does not match supplied post-ReLU golden outputs")
    vectors["acc_addr.txt"] = (gather_addresses, 11)
    vectors["out.txt"] = (raw, 256)
    vectors["relu.txt"] = (relu, 256)
    return vectors


def course_vectors_for(case_name, reference_vectors):
    """Adapt deterministic synthetic tensors to the reusable course converter."""
    activation, weight = tensors(case_name)
    return course_vectors_from_tensors(
        activation, weight,
        expected_raw=reference_vectors["raw.hex"][0],
        expected_relu=reference_vectors["relu.hex"][0],
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=Path(__file__).resolve().parent / "vectors")
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    metadata = {
        "format": "packed hexadecimal, lane zero in least significant bits",
        "activation": "unsigned 4-bit, [0, 15]", "weight": "signed 4-bit, [-7, 7]",
        "psum": "signed 32-bit, two's complement",
        "shape": {"input": [8, 4, 4], "weight": [8, 8, 3, 3], "output": [8, 4, 4]},
        "padding": 1, "stride": 1,
        "ordering": {
            "input.hex": "tap=3*ky+kx, then pixel=4*y+x; eight input-channel lanes",
            "weight.hex": "tap=3*ky+kx, then output channel; eight input-channel lanes",
            "tap.hex": "tap=3*ky+kx, then pixel=4*y+x; eight output-channel lanes",
            "raw.hex": "pixel=4*y+x; eight output-channel lanes, all taps summed",
            "relu.hex": "pixel=4*y+x; eight output-channel lanes after ReLU",
        },
        "course_template": {
            "directory": "<case>/course",
            "dataflow": "output stationary; array rows are output pixels, columns are output channels",
            "format": "three one-token header lines, then one fixed-width binary word per line",
            "headers": ["ECE284", "WIDTH_<width_bits>", "DATA"],
            "lane_order": "lane zero in least significant bits",
            "pixel_tiles": PIXEL_TILES,
            "tokens_per_tile": KERNEL * KERNEL * CHANNELS,
            "xmem_activation_base": 0,
            "xmem_activation_tile_words": KERNEL * KERNEL * CHANNELS,
            "xmem_weight_base": 1024,
            "pmem_kernel_base": 0,
            "kernel_region_words": HEIGHT * WIDTH,
            "pmem_result_base": 512,
            "ordering": {
                "activation_tile<t>.txt":
                    "token=8*tap+input channel, tap=3*ky+kx; lane r is the padded input "
                    "that output pixel 8*t+r needs for that token",
                "weight_itile0_otile0_kij<tap>.txt":
                    "tap=3*ky+kx; input channels 0..7, each with eight output-channel lanes",
                "kernel_psum.txt":
                    "tap=3*ky+kx, then output pixel=4*y+x; eight signed output-channel lanes",
                "acc_addr.txt":
                    "output pixel=4*y+x, then tap=3*ky+kx; address=16*tap+pixel",
                "out.txt": "output pixel=4*y+x; eight signed output-channel lanes before ReLU",
                "relu.txt": "output pixel=4*y+x; eight output-channel lanes after ReLU",
            },
            "reference_check": "replay of the packed token stream equals independent direct scalar convolution",
        },
        "cases": {},
    }
    for case_name in CASES:
        directory = args.output_dir / case_name
        directory.mkdir(parents=True, exist_ok=True)
        vectors, stats = vectors_for(case_name)
        stats["files"] = {}
        for filename, (values, width) in vectors.items():
            contents = "".join(f"{value:0{width // 4}x}\n" for value in values)
            (directory / filename).write_text(contents, encoding="ascii")
            stats["files"][filename] = {
                "words": len(values), "width_bits": width,
                "sha256": hashlib.sha256(contents.encode("ascii")).hexdigest(),
            }
        course_directory = directory / "course"
        course_directory.mkdir(parents=True, exist_ok=True)
        course_vectors = course_vectors_for(case_name, vectors)
        for filename, (values, width) in course_vectors.items():
            assert all(0 <= value < (1 << width) for value in values)
            contents = f"ECE284\nWIDTH_{width}\nDATA\n"
            contents += "".join(f"{value:0{width}b}\n" for value in values)
            (course_directory / filename).write_text(contents, encoding="ascii")
            stats["files"][f"course/{filename}"] = {
                "words": len(values), "width_bits": width,
                "sha256": hashlib.sha256(contents.encode("ascii")).hexdigest(),
            }
        metadata["cases"][case_name] = stats
        print(f"Generated {case_name}: raw range [{stats['raw_min']}, {stats['raw_max']}]")
    (args.output_dir / "cases.txt").write_text("".join(case + "\n" for case in CASES), encoding="ascii")
    (args.output_dir / "manifest.json").write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
