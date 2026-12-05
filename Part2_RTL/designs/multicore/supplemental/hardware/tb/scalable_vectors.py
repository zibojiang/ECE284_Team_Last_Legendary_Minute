"""Build course-template fixtures and reconstruct multi-core PMEM readbacks."""

import json
import shutil

from generate_vectors import (
    CHANNELS, HEIGHT, KERNEL, PADDING, WIDTH, course_vectors_from_tensors, tensors,
)
from prepare_trained_vectors import channel_first_words, read_decimal, sha256, matches_export_sha256


PIXELS = HEIGHT * WIDTH
TAPS = KERNEL ** 2
PADDED_PIXELS = (HEIGHT + 2 * PADDING) * (WIDTH + 2 * PADDING)
TILE_TAGS = (0x21, 0x42, 0x63)
CASES = ("random", "edge", "trained_plus_synthetic")
PART4_CASE = "part4_golden"
PART4_TILE_CHANNELS = CHANNELS // 2


def channel_first_values(words, lanes=CHANNELS):
    """Unpack pixel-major words into signed channel-major tensor values."""
    for lane in range(lanes):
        for word in words:
            value = (word >> (lane * 32)) & 0xffffffff
            yield value - (1 << 32) if value & (1 << 31) else value


def write_decimal(path, values):
    path.write_text("".join(f"{value}\n" for value in values), encoding="ascii")


def trained_tile(export_dir):
    """Replay the saved Part 4 export and verify its decimal fixture hashes."""
    manifest = json.loads((export_dir / "manifest.json").read_text(encoding="utf-8"))
    specs = {
        "input.txt": (CHANNELS * PIXELS, 0, 15),
        "weight.txt": (CHANNELS ** 2 * TAPS, -7, 7),
        "psum_raw.txt": (CHANNELS * PIXELS, -(1 << 31), (1 << 31) - 1),
        "psum.txt": (CHANNELS * PIXELS, 0, (1 << 31) - 1),
    }
    decimals = {}
    for filename, spec in specs.items():
        path = export_dir / filename
        if not matches_export_sha256(path, manifest["files"][filename]["sha256"]):
            raise ValueError(f"Part 4 fixture hash disagrees with manifest: {filename}")
        decimals[filename] = read_decimal(path, *spec)

    activation = iter(decimals["input.txt"])
    weight = iter(decimals["weight.txt"])
    activation = [[[next(activation) for _ in range(WIDTH)]
                   for _ in range(HEIGHT)] for _ in range(CHANNELS)]
    weight = [[[[next(weight) for _ in range(KERNEL)] for _ in range(KERNEL)]
               for _ in range(CHANNELS)] for _ in range(CHANNELS)]
    return activation, weight, decimals


def write_packed_vectors(directory, vectors):
    weight_words = [
        word for tile in vectors for tap in range(TAPS)
        for word in tile[f"weight_itile0_otile0_kij{tap}.txt"][0]
    ]
    packed = {
        "input.hex": (vectors[0]["activation_tile0.txt"][0], 8),
        "weight.hex": (weight_words, 8),
        "tap.hex": ([word for tile in vectors for word in tile["kernel_psum.txt"][0]], 64),
        "acc_addr.hex": (vectors[0]["acc_addr.txt"][0], 3),
        "raw.hex": ([word for tile in vectors for word in tile["out.txt"][0]], 64),
        "relu.hex": ([word for tile in vectors for word in tile["relu.txt"][0]], 64),
    }
    for filename, (words, digits) in packed.items():
        (directory / filename).write_text(
            "".join(f"{word:0{digits}x}\n" for word in words), encoding="ascii",
        )


def generate_case(name, directory, export_dir):
    directory.mkdir(parents=True, exist_ok=True)
    exported = None
    if name == "random":
        activation, first_weight = tensors("random_7")
        weight_cases = ("random_23", "random_284")
        activation_source = "random_7"
        weight_sources = ["random_7", *weight_cases]
    elif name == "edge":
        activation, first_weight = tensors("impulse")
        weight_cases = ("extrema", "negative")
        activation_source = "impulse"
        weight_sources = ["impulse", *weight_cases]
    elif name == "trained_plus_synthetic":
        activation, first_weight, exported = trained_tile(export_dir)
        weight_cases = ("random_23", "negative")
        activation_source = "Part 4 features.27 validation sample 0"
        weight_sources = [activation_source, *weight_cases]
    else:
        raise ValueError(f"Unknown multicore case: {name}")

    weights = [first_weight, *(tensors(case)[1] for case in weight_cases)]
    vectors = []
    for tile, weight in enumerate(weights):
        expected = {}
        if tile == 0 and exported is not None:
            expected = {
                "expected_raw": channel_first_words(exported["psum_raw.txt"]),
                "expected_relu": channel_first_words(exported["psum.txt"]),
            }
        vectors.append(course_vectors_from_tensors(activation, weight, **expected))

    write_packed_vectors(directory, vectors)

    write_decimal(directory / "input.txt",
                  (value for channel in activation for row in channel for value in row))
    write_decimal(directory / "weight.txt",
                  (value for tile in weights for oc in tile for ic in oc for row in ic for value in row))
    for filename, course_name in (("psum_raw.txt", "out.txt"), ("psum.txt", "relu.txt")):
        write_decimal(directory / filename,
                      (value for tile in vectors for value in channel_first_values(tile[course_name][0])))
    return {
        "activation_source": activation_source,
        "weight_sources_by_tile": weight_sources,
        "trained_output_channels": CHANNELS if exported is not None else 0,
    }


def generate_part4_case(directory, export_dir):
    """Split the original trained outputs across two cores without changing the layer."""
    activation, weight, exported = trained_tile(export_dir)
    lanes = PART4_TILE_CHANNELS
    zero_weight = [[[0] * KERNEL for _ in range(KERNEL)] for _ in range(CHANNELS)]
    vectors = []
    for start in range(0, CHANNELS, lanes):
        tile_weights = weight[start:start + lanes] + [zero_weight] * (CHANNELS - lanes)
        begin, end = start * PIXELS, (start + lanes) * PIXELS
        padding = [0] * ((CHANNELS - lanes) * PIXELS)
        vectors.append(course_vectors_from_tensors(
            activation, tile_weights,
            expected_raw=channel_first_words(exported["psum_raw.txt"][begin:end] + padding),
            expected_relu=channel_first_words(exported["psum.txt"][begin:end] + padding),
        ))

    directory.mkdir(parents=True, exist_ok=True)
    write_packed_vectors(directory, vectors)
    for name in exported:
        shutil.copyfile(export_dir / name, directory / name)
    return {
        "golden_directory": str(export_dir),
        "source_sha256": {name: sha256(export_dir / name) for name in exported},
        "trained_output_channels": CHANNELS,
        "active_output_lanes_per_core": lanes,
        "output_channel_ranges_by_tile": [[0, lanes - 1], [lanes, CHANNELS - 1]],
    }


def check_readback(directory, stage, golden_name, *, tags=TILE_TAGS,
                   active_lanes=CHANNELS, golden_dir=None):
    """Place each tagged vector in its logical output tile and pixel."""
    rows = {}
    readback = directory / f"{stage}_readback.txt"
    for line in readback.read_text(encoding="ascii").splitlines():
        tag_text, pixel_text, word_text = line.split()
        key = (int(tag_text), int(pixel_text))
        if key in rows:
            raise ValueError(f"{readback}: duplicate tag/pixel {key}")
        if len(word_text) != CHANNELS * 8:
            raise ValueError(f"{readback}: wrong packed width at tag/pixel {key}")
        rows[key] = int(word_text, 16)
    keys = {(tag, pixel) for tag in tags for pixel in range(PIXELS)}
    if rows.keys() != keys:
        raise ValueError(f"{readback}: missing or unexpected tag/pixel pairs")
    actual = [
        value for tag in tags
        for value in channel_first_values([rows[tag, pixel] for pixel in range(PIXELS)], active_lanes)
    ]
    actual_path = directory / f"actual_{golden_name}"
    write_decimal(actual_path, actual)
    golden_path = (golden_dir or directory) / golden_name
    golden = read_decimal(golden_path, len(actual), -(1 << 31), (1 << 31) - 1)
    errors = [abs(got - wanted) for got, wanted in zip(actual, golden)]
    mismatches = sum(error != 0 for error in errors)
    if mismatches:
        raise ValueError(f"{actual_path}: {mismatches} values disagree with {golden_path}")
    return {
        "elements": len(golden),
        "mismatches": mismatches,
        "maximum_absolute_integer_error": max(errors),
        "byte_identical": actual_path.read_bytes() == golden_path.read_bytes(),
        "expected_sha256": sha256(golden_path),
        "actual_sha256": sha256(actual_path),
    }
