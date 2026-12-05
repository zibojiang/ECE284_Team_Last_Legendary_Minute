#!/usr/bin/env python3
"""Generate deterministic W4A4 convolution fixtures using scalar Python only.

This is an independent numerical oracle: it imports neither the training model
nor the RTL model. The supplemental hexadecimal fixtures preselect an
activation vector for each kernel tap/output pixel. The course-template binary
fixtures instead scan the same 6x6 padded tile for each kernel tap and provide
explicit SRAM addresses for gathering the convolution windows. Both formats
put lane zero in the least significant bits.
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
    """Build the course template's padded-tile and address-gather fixtures.

    Args:
        activation: Integer nested lists with shape [8][4][4], codes 0..15.
        weight: Integer nested lists with shape [8][8][3][3], codes -7..7.
        expected_raw: Optional 16 packed 256-bit words, pixel order y*4+x.
        expected_relu: Optional 16 packed 256-bit words, pixel order y*4+x.

    Returns a dictionary mapping filename to (packed integer words, width).
    Each output word has eight signed 32-bit lanes, channel zero in low bits.
    The function is pure: it performs no file access and never mutates inputs.

    A 32-bit activation word contains all eight input channels at one padded
    position. For each kernel tap, the array scans all 36 words and produces
    36 partial-sum vectors. PMEM therefore stores nine contiguous 36-word
    regions. The accumulator selects nine addresses for each output pixel;
    these addresses differ across taps because each tap uses a different
    position within the padded activation tile.

    The gather result is checked against direct scalar convolution and supplied
    expected outputs. A mismatch raises ValueError even when Python is run
    with assertions disabled.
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
    padded_height = HEIGHT + 2 * PADDING
    padded_width = WIDTH + 2 * PADDING
    padded_pixels = padded_height * padded_width
    padded_lanes = []
    for py in range(padded_height):
        for px in range(padded_width):
            iy, ix = py - PADDING, px - PADDING
            padded_lanes.append([
                activation[r][iy][ix] if 0 <= iy < HEIGHT and 0 <= ix < WIDTH else 0
                for r in range(CHANNELS)
            ])

    vectors = {
        "activation_tile0.txt": ([pack(lanes, 4) for lanes in padded_lanes], 32),
    }
    kernel_partials = []
    for ky in range(KERNEL):
        for kx in range(KERNEL):
            tap = ky * KERNEL + kx
            vectors[f"weight_itile0_otile0_kij{tap}.txt"] = ([
                pack([weight[c][r][ky][kx] for r in range(CHANNELS)], 4)
                for c in range(CHANNELS)
            ], 32)
            for lanes in padded_lanes:
                kernel_partials.append([
                    sum(lanes[r] * weight[c][r][ky][kx] for r in range(CHANNELS))
                    for c in range(CHANNELS)
                ])
    vectors["kernel_psum.txt"] = ([pack(lanes, 32) for lanes in kernel_partials], 256)

    gather_addresses, raw, relu = [], [], []
    for y in range(HEIGHT):
        for x in range(WIDTH):
            addresses = [
                (ky * KERNEL + kx) * padded_pixels + (y + ky) * padded_width + x + kx
                for ky in range(KERNEL)
                for kx in range(KERNEL)
            ]
            assert all(0 <= address < len(kernel_partials) for address in addresses)
            gather_addresses.extend(addresses)
            result = []
            for c in range(CHANNELS):
                gathered = sum(kernel_partials[address][c] for address in addresses)
                direct = 0
                for r in range(CHANNELS):
                    for ky in range(KERNEL):
                        for kx in range(KERNEL):
                            iy, ix = y + ky - PADDING, x + kx - PADDING
                            if 0 <= iy < HEIGHT and 0 <= ix < WIDTH:
                                direct += activation[r][iy][ix] * weight[c][r][ky][kx]
                if gathered != direct:
                    raise ValueError(f"Gather/direct mismatch at output[{c}][{y}][{x}]")
                result.append(gathered)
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
            "format": "three one-token header lines, then one fixed-width binary word per line",
            "headers": ["ECE284", "WIDTH_<width_bits>", "DATA"],
            "lane_order": "lane zero in least significant bits",
            "padded_input_shape": [8, 6, 6],
            "xmem_activation_base": 0,
            "xmem_weight_base": 1024,
            "pmem_kernel_base": 0,
            "kernel_region_words": 36,
            "ordering": {
                "activation_tile0.txt": "padded pixel=6*py+px; eight input-channel lanes",
                "weight_itile0_otile0_kij<tap>.txt":
                    "tap=3*ky+kx; output channels 0..7, each with eight input-channel lanes",
                "kernel_psum.txt":
                    "tap=3*ky+kx, then padded pixel=6*py+px; eight signed output-channel lanes",
                "acc_addr.txt":
                    "output pixel=4*y+x, then tap=3*ky+kx; address=36*tap+6*(y+ky)+(x+kx)",
                "out.txt": "output pixel=4*y+x; eight signed output-channel lanes before ReLU",
                "relu.txt": "output pixel=4*y+x; eight output-channel lanes after ReLU",
            },
            "reference_check": "address-gather output equals independent direct scalar convolution",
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
