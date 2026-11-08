"""Exact, direct integer convolution and strict course-vector serialization.

No Torch, DUT trace, tiling schedule, or RTL address generator is used by the
oracle. Python integers make intermediate accumulation independent of overflow.
"""

from pathlib import Path
import re


def pair(value):
    return (value, value) if isinstance(value, int) else tuple(value)


def direct_conv2d(activation, weight, *, stride=1, padding=0, dilation=1,
                  activation_zero_point=0, weight_zero_point=0):
    """CHW, OIHW -> O(Hout)(Wout), groups=1, no bias. Out-of-image is real 0."""
    ci, height, width = len(activation), len(activation[0]), len(activation[0][0])
    co, wi, kh, kw = len(weight), len(weight[0]), len(weight[0][0]), len(weight[0][0][0])
    if wi != ci:
        raise ValueError("input channels differ")
    sy, sx = pair(stride)
    py, px = pair(padding)
    dy, dx = pair(dilation)
    if min(ci, co, height, width, kh, kw, sy, sx, dy, dx) <= 0 or min(py, px) < 0:
        raise ValueError("invalid convolution dimensions")
    ho = (height + 2*py - dy*(kh-1) - 1)//sy + 1
    wo = (width + 2*px - dx*(kw-1) - 1)//sx + 1
    if min(ho, wo) <= 0:
        raise ValueError("empty convolution")
    result = [[[0 for _ in range(wo)] for _ in range(ho)] for _ in range(co)]
    for oc in range(co):
        zw = weight_zero_point[oc] if isinstance(weight_zero_point, (tuple, list)) else weight_zero_point
        for oy in range(ho):
            for ox in range(wo):
                total = 0
                for ic in range(ci):
                    for ky in range(kh):
                        iy = oy*sy - py + ky*dy
                        for kx in range(kw):
                            ix = ox*sx - px + kx*dx
                            a = activation[ic][iy][ix] if 0 <= iy < height and 0 <= ix < width else activation_zero_point
                            total += (int(a)-activation_zero_point)*(int(weight[oc][ic][ky][kx])-zw)
                result[oc][oy][ox] = total
    return result


def relu_tensor(tensor):
    return [[[max(0, value) for value in row] for row in channel] for channel in tensor]


def pack_lanes(values, bits):
    return sum((int(v) & ((1 << bits)-1)) << (i*bits) for i, v in enumerate(values))


def unpack_lanes(word, bits, *, signed, lanes=8):
    values = [(word >> (bits*i)) & ((1 << bits)-1) for i in range(lanes)]
    if signed:
        values = [v-(1 << bits) if v & (1 << (bits-1)) else v for v in values]
    return values


def read_hex_words(path, *, word_bits, count):
    """Exactly one fixed-width hexadecimal word per line; no headers/comments."""
    path = Path(path)
    if not path.is_file():
        raise ValueError(f"missing vector file: {path.name}")
    try:
        lines = path.read_text(encoding="ascii").splitlines()
    except UnicodeError as error:
        raise ValueError(f"non-ASCII vector: {path.name}") from error
    if len(lines) != count:
        raise ValueError(f"record count {path.name}: {len(lines)} != {count}")
    pattern = re.compile(r"[0-9a-fA-F]{" + str(word_bits//4) + r"}")
    if word_bits <= 0 or word_bits % 4:
        raise ValueError("word width must be a positive multiple of four")
    for index, line in enumerate(lines):
        if not pattern.fullmatch(line):
            raise ValueError(f"malformed/X/Z vector {path.name} at record {index}")
    return [int(line, 16) for line in lines]


def write_hex_words(path, words, word_bits):
    words = list(words)
    if any(not 0 <= word < (1 << word_bits) for word in words):
        raise ValueError("packed word outside declared range")
    Path(path).write_text("".join(f"{w:0{word_bits//4}x}\n" for w in words), encoding="ascii")


def spatial_words(chw, bits):
    """y,x records, channel 0 in the least significant lane."""
    return [pack_lanes([chw[c][y][x] for c in range(len(chw))], bits)
            for y in range(len(chw[0])) for x in range(len(chw[0][0]))]


def kernel_words(oihw):
    """Kernel y,x then L0 slot; slot0 carries oc7, slot7 carries oc0."""
    return [pack_lanes([oihw[7-slot][ic][ky][kx] for ic in range(8)], 4)
            for ky in range(3) for kx in range(3) for slot in range(8)]
