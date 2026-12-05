#!/usr/bin/env python3
"""Build stimulus and expected outputs for differential video-frame processing.

Four consecutive 8-bit frames X0..X3 of shape [8, 16, 16] go through the
project's 8-input/8-output 3x3 convolution W (stride 1, padding 1):

    reference    Y0 = 16 * (W x X0_high) + (W x X0_low)   two 4-bit passes
    differential dXi = clamp(Xi - X0, -8, 7)              signed 4 bits
                 Yi = Y0 + (W x dXi)                      one pass each, i=1..3
    conventional Yi = 16 * (W x Xi_high) + (W x Xi_low)   two passes per frame

The delta is generated HERE, by the host that also feeds the scratchpad, and
not in RTL. Only the Python standard library is used, and every convolution is
an independent scalar loop: the script imports neither the model nor the RTL.

Two cases are written. "provided" uses the course frames and the trained
layer's exported weights. "saturating" is synthetic: its frames include deltas
of exactly -8 and 7 and deltas beyond the 4-bit range, so the clamp and the
resulting reconstruction error are exercised as well.
"""

import argparse
import hashlib
import json
import math
import random
from pathlib import Path

from generate_vectors import pack


REPOSITORY = Path(__file__).resolve().parents[2]
CHANNELS = 8
SIZE = 16
KERNEL = 3
PADDING = 1
PIXELS = SIZE * SIZE
PADDED = SIZE + 2 * PADDING
FRAMES = 4
DELTA_MIN, DELTA_MAX = -8, 7
CASES = ("provided", "saturating")


def require(condition, message):
    """Use explicit checks so running Python with -O cannot bypass verification."""
    if not condition:
        raise ValueError(message)


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def display_path(path):
    resolved = path.resolve()
    return str(resolved.relative_to(REPOSITORY) if resolved.is_relative_to(REPOSITORY) else resolved)


def read_decimal(path, elements, lower, upper):
    lines = path.read_text(encoding="utf-8").splitlines()
    require(len(lines) == elements, f"{path}: expected {elements} decimal integers, found {len(lines)}")
    require(all(line.strip() and len(line.split()) == 1 for line in lines),
            f"{path}: expected exactly one decimal integer on each line")
    values = [int(line, 10) for line in lines]
    require(all(lower <= value <= upper for value in values), f"{path}: value outside [{lower}, {upper}]")
    return values


def to_tensor(values):
    """Channel-first, row-major list -> tensor[channel][y][x]."""
    return [[[values[(c * SIZE + y) * SIZE + x] for x in range(SIZE)]
             for y in range(SIZE)] for c in range(CHANNELS)]


def flatten(tensor):
    return [tensor[c][y][x] for c in range(CHANNELS) for y in range(SIZE) for x in range(SIZE)]


def elementwise(function, *tensors):
    return [[[function(*(tensor[c][y][x] for tensor in tensors)) for x in range(SIZE)]
             for y in range(SIZE)] for c in range(CHANNELS)]


def convolve(weight, tensor):
    """Raw integer convolution; returns output[channel][y][x] without ReLU."""
    output = [[[0] * SIZE for _ in range(SIZE)] for _ in range(CHANNELS)]
    for y in range(SIZE):
        for x in range(SIZE):
            window = []
            for r in range(CHANNELS):
                for ky in range(KERNEL):
                    iy = y + ky - PADDING
                    for kx in range(KERNEL):
                        ix = x + kx - PADDING
                        if 0 <= iy < SIZE and 0 <= ix < SIZE and tensor[r][iy][ix]:
                            window.append((r, ky, kx, tensor[r][iy][ix]))
            for c in range(CHANNELS):
                kernel = weight[c]
                output[c][y][x] = sum(value * kernel[r][ky][kx] for r, ky, kx, value in window)
    return output


def error_metrics(actual, reference):
    """Error of `actual` against `reference`, both flat integer lists."""
    require(len(actual) == len(reference) and reference, "metric inputs differ in length")
    errors = [a - b for a, b in zip(actual, reference)]
    squared_error = sum(error * error for error in errors)
    signal = sum(value * value for value in reference)
    return {
        "elements": len(reference),
        "mismatches": sum(error != 0 for error in errors),
        "max_abs_error": max(abs(error) for error in errors),
        "mse": squared_error / len(errors),
        # Infinite when the reconstruction is exact; JSON has no infinity.
        "sqnr_db": None if squared_error == 0 else 10 * math.log10(signal / squared_error),
        "sqnr_note": "infinite: zero error" if squared_error == 0 else "10*log10(sum(ref^2)/sum(err^2))",
    }


def activation_words(tensor):
    """One 32-bit word per PADDED position py*18+px; lane r is input channel r.

    Halo positions are zero. Signed deltas are stored as two's-complement
    nibbles; the PE's mode bit, not the memory, decides how they are read.
    """
    words = []
    for py in range(PADDED):
        for px in range(PADDED):
            y, x = py - PADDING, px - PADDING
            inside = 0 <= y < SIZE and 0 <= x < SIZE
            words.append(pack([tensor[r][y][x] if inside else 0 for r in range(CHANNELS)], 4))
    return words


def output_words(tensor):
    """One 256-bit word per output pixel y*16+x; lane c is output channel c."""
    return [pack([tensor[c][y][x] for c in range(CHANNELS)], 32)
            for y in range(SIZE) for x in range(SIZE)]


def weight_words(weight, tap):
    """Eight words for one kernel position; word c holds W[c][r] in lane r."""
    ky, kx = divmod(tap, KERNEL)
    return [pack([weight[c][r][ky][kx] for r in range(CHANNELS)], 4) for c in range(CHANNELS)]


def load_trained_weights(export_dir):
    manifest_path = export_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    weight_path = export_dir / "weight.txt"
    require(manifest["files"]["weight.txt"]["sha256"] in {sha256(weight_path),
            hashlib.sha256(weight_path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()},
            "weight.txt does not match the Part 1 export manifest")
    require(manifest["convolution"]["weight_shape"] == [8, 8, 3, 3]
            and manifest["text_format"]["weight_layout"] == "OIHW",
            "Unsupported exported weight shape or layout")
    values = read_decimal(weight_path, 576, -7, 7)
    weight = [[[[values[((c * 8 + r) * 3 + ky) * 3 + kx] for kx in range(3)]
                for ky in range(3)] for r in range(8)] for c in range(8)]
    return weight, {
        "source": "trained Part 1 layer export",
        "path": display_path(weight_path), "sha256": sha256(weight_path),
        "target_layer": manifest["target_layer"], "checkpoint": manifest["checkpoint"],
    }


def provided_case(frames_dir, export_dir):
    frames, sources = [], {}
    for index in range(FRAMES):
        path = frames_dir / f"X{index}.txt"
        frames.append(to_tensor(read_decimal(path, CHANNELS * PIXELS, 0, 255)))
        sources[path.name] = {"path": display_path(path), "sha256": sha256(path)}
    weight, weight_source = load_trained_weights(export_dir)
    return frames, weight, {"frames": sources, "weights": weight_source,
                            "description": "course frames X0..X3 and the trained layer's weights"}


def saturating_case():
    """Deterministic synthetic frames that reach and exceed the 4-bit delta range."""
    rng = random.Random(284)
    base = [rng.randrange(256) for _ in range(CHANNELS * PIXELS)]
    base[:8] = [0, 255, 0, 255, 8, 247, 7, 248]

    def clip(value):
        return max(0, min(255, value))

    # Frame 1: every delta inside [-8, 7], both ends included: no saturation.
    frame1 = [clip(value + rng.randint(DELTA_MIN, DELTA_MAX)) for value in base]
    frame1[4], frame1[5] = base[4] - 8, base[5] + 7
    # Frame 2: deltas up to +-20, so a large share saturates.
    frame2 = [clip(value + rng.randint(-20, 20)) for value in base]
    frame2[4], frame2[5] = base[4] - 8, base[5] + 8
    # Frame 3: unrelated frame; nearly every delta saturates.
    frame3 = [rng.randrange(256) for _ in range(CHANNELS * PIXELS)]
    frame3[0], frame3[1] = 255, 0
    weight = [[[[rng.randint(-7, 7) for _ in range(KERNEL)] for _ in range(KERNEL)]
               for _ in range(CHANNELS)] for _ in range(CHANNELS)]
    weight[0][0][0][0], weight[1][0][0][0] = 7, -7
    return [to_tensor(values) for values in (base, frame1, frame2, frame3)], weight, {
        "description": "synthetic random.Random(284) frames and weights; frame 1 stays inside "
                       "[-8, 7], frame 2 uses deltas up to +-20, frame 3 is unrelated to frame 0",
    }


def build_case(frames, weight):
    """Return (course words, decimal lists, statistics) for one case."""
    course, decimal, stats = {}, {}, {}
    for tap in range(KERNEL * KERNEL):
        course[f"weight_itile0_otile0_kij{tap}.txt"] = (weight_words(weight, tap), 32)

    high = [elementwise(lambda value: value >> 4, frame) for frame in frames]
    low = [elementwise(lambda value: value & 15, frame) for frame in frames]
    reference, product_high, product_low = [], [], []
    for index in range(FRAMES):
        product_high.append(convolve(weight, high[index]))
        product_low.append(convolve(weight, low[index]))
        # The full 8-bit convolution is computed on its own, then compared with
        # the nibble decomposition the hardware uses.
        reference.append(convolve(weight, frames[index]))
        combined = elementwise(lambda h, l: 16 * h + l, product_high[index], product_low[index])
        require(combined == reference[index], f"Nibble shift-and-add disagrees with 8-bit convolution, frame {index}")
        for name, tensor in ((f"x{index}_high.txt", high[index]), (f"x{index}_low.txt", low[index])):
            course[name] = (activation_words(tensor), 32)
            decimal[name] = flatten(tensor)
        course[f"h{index}.txt"] = (output_words(product_high[index]), 256)
        course[f"l{index}.txt"] = (output_words(product_low[index]), 256)
        course[f"y{index}_reference.txt"] = (output_words(reference[index]), 256)
        decimal[f"y{index}_reference.txt"] = flatten(reference[index])
    course["y0.txt"] = course["y0_reference.txt"]
    decimal["y0.txt"] = decimal["y0_reference.txt"]

    stats["frames"] = {}
    for index in range(1, FRAMES):
        exact = elementwise(lambda a, b: a - b, frames[index], frames[0])
        delta = elementwise(lambda value: max(DELTA_MIN, min(DELTA_MAX, value)), exact)
        saturated = sum(a != b for a, b in zip(flatten(exact), flatten(delta)))
        product_delta = convolve(weight, delta)
        reconstructed = elementwise(lambda a, b: a + b, reference[0], product_delta)
        course[f"delta{index}.txt"] = (activation_words(delta), 32)
        decimal[f"delta{index}.txt"] = flatten(delta)
        course[f"d{index}.txt"] = (output_words(product_delta), 256)
        course[f"y{index}_reconstructed.txt"] = (output_words(reconstructed), 256)
        decimal[f"y{index}_reconstructed.txt"] = flatten(reconstructed)
        stats["frames"][str(index)] = {
            "delta_min_before_clamp": min(flatten(exact)),
            "delta_max_before_clamp": max(flatten(exact)),
            "saturated_values": saturated,
            "saturated_fraction": saturated / (CHANNELS * PIXELS),
            "reconstruction_vs_reference": error_metrics(flatten(reconstructed), flatten(reference[index])),
        }

    largest = max(abs(value) for name, values in decimal.items() if name.startswith("y") for value in values)
    stats["accumulator"] = {
        "largest_output_magnitude": largest,
        "signed_bits_needed": largest.bit_length() + 1,
        "worst_case_bound": 72 * 7 * 255,
        "worst_case_signed_bits": (72 * 7 * 255).bit_length() + 1,
        "psum_bits": 32,
    }
    return course, decimal, stats


def prepare(frames_dir, export_dir, output_dir):
    built = {}
    for case in CASES:
        if case == "provided":
            frames, weight, provenance = provided_case(frames_dir, export_dir)
        else:
            frames, weight, provenance = saturating_case()
        course, decimal, stats = build_case(frames, weight)
        built[case] = (course, decimal, stats, provenance)

    # All validation and arithmetic above finishes before any output write.
    metadata = {
        "schema_version": 1,
        "format": "course binary files: three one-token header lines, then packed binary words",
        "shape": {"frame": [CHANNELS, SIZE, SIZE], "weight": [8, 8, 3, 3], "output": [CHANNELS, SIZE, SIZE]},
        "padding": PADDING, "stride": 1,
        "precision": {"frame": "unsigned 8-bit", "nibble": "unsigned 4-bit",
                      "delta": "signed 4-bit, clamp(Xi - X0, -8, 7)", "weight": "signed 4-bit, [-7, 7]",
                      "psum": "signed 32-bit, two's complement"},
        "delta_generation": "host (this script); not RTL",
        "passes": {"differential": 2 + (FRAMES - 1), "conventional": 2 * FRAMES},
        "ordering": {
            "x<i>_high.txt, x<i>_low.txt, delta<i>.txt":
                "324 padded positions py*18+px; input channel r at bits [4*r+:4]; zero halo",
            "weight_itile0_otile0_kij<tap>.txt":
                "tap=3*ky+kx; output channels 0..7; input channel r at bits [4*r+:4]",
            "h<i>.txt, l<i>.txt": "W x Xi_high and W x Xi_low; pixel y*16+x; output channel c at bits [32*c+:32]",
            "d<i>.txt": "W x dXi, same layout",
            "y0.txt": "golden Y0 = 16*h0 + l0 = W x X0",
            "y<i>_reconstructed.txt": "Y0 + W x dXi",
            "y<i>_reference.txt": "W x Xi with the full 8-bit Xi",
            "decimal files": "one signed integer per line, channel-first row-major [8,16,16]",
        },
        "cases": {},
    }
    output_dir.mkdir(parents=True, exist_ok=True)
    for case, (course, decimal, stats, provenance) in built.items():
        case_dir = output_dir / case
        course_dir = case_dir / "course"
        course_dir.mkdir(parents=True, exist_ok=True)
        files = {}
        for name, (values, width) in course.items():
            require(all(0 <= value < (1 << width) for value in values), f"{name}: word outside {width} bits")
            path = course_dir / name
            path.write_text(f"ECE284\nWIDTH_{width}\nDATA\n" + "".join(f"{value:0{width}b}\n" for value in values),
                            encoding="ascii")
            files[f"course/{name}"] = {"words": len(values), "width_bits": width, "sha256": sha256(path)}
        for name, values in decimal.items():
            path = case_dir / name
            path.write_text("".join(f"{value}\n" for value in values), encoding="ascii")
            files[name] = {"elements": len(values), "sha256": sha256(path)}
        stats["provenance"] = provenance
        stats["files"] = files
        metadata["cases"][case] = stats
        for index, frame in stats["frames"].items():
            error = frame["reconstruction_vs_reference"]
            print(f"{case}: frame {index} saturated {frame['saturated_values']}/{CHANNELS * PIXELS} "
                  f"({100 * frame['saturated_fraction']:.2f}%), golden max error {error['max_abs_error']}")
    (output_dir / "cases.txt").write_text("".join(case + "\n" for case in CASES), encoding="ascii")
    (output_dir / "manifest.json").write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    print(f"PASS: nibble shift-and-add equals the 8-bit convolution for all {FRAMES} frames of {len(CASES)} cases")
    print(f"Prepared differential vectors in {display_path(output_dir)}")
    return metadata


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--frames-dir", type=Path, default=REPOSITORY / "differential_input_batch")
    parser.add_argument("--export-dir", type=Path,
                        default=REPOSITORY / "artifacts/vectors/part4_trained_validation_0000")
    parser.add_argument("--output-dir", type=Path, default=REPOSITORY / "artifacts/sim/differential/vectors")
    args = parser.parse_args()
    try:
        prepare(args.frames_dir, args.export_dir, args.output_dir)
    except (OSError, ValueError, KeyError) as error:
        parser.exit(1, f"ERROR: {error}\n")


if __name__ == "__main__":
    main()
