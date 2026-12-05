"""Executable specification of the hardware primitive of the NLP +alpha.

Every matrix multiplication of the quantized BERT-tiny is expressed as one call
of a single primitive that the UNMODIFIED 8x8 weight-stationary core
(hardware/rtl/core.v) can execute with a new controller schedule only:

    y[t][o] = f( sum_i w[o][i] * x[t][i] + c[o] ),      f = identity or ReLU

    x[t][i]  unsigned 4-bit activation code, 0..15   (T positions, d_in inputs)
    w[o][i]  signed 4-bit weight code, -8..7         (d_out outputs)
    c[o]     signed integer constant, added once per output
    y[t][o]  signed 32-bit result

How the core computes it (see Part1_Models/bert_tiny/README.md for the full method):

* d_in and d_out are padded to multiples of 8 and cut into 8-wide tiles. For
  output tile m and input tile k the array holds the 8x8 weight block
  w[8m+c][8k+r] (column c = output channel, row r = input channel) and receives
  the T activation vectors x[t][8k .. 8k+7]. An input tile therefore plays the
  role that a kernel tap plays in the 3x3 convolution of Part 1, and a position
  t plays the role of a pixel. The SFU accumulates the per-tap partial sums.
* The constant c[o] is injected with "bias taps": extra weight tiles that are
  executed once on the constant activation vector BIAS_TAP_ACT. One bias tap can
  realise any integer in [-BIAS_TAP_LIMIT, BIAS_TAP_LIMIT] per output channel.
  The constant carries the layer bias and the correction for signed inputs:
  a signed code q in [-8, 7] is stored as the unsigned code q + 8, and
  sum_i w[o][i] * (x[t][i] - 8) = sum_i w[o][i] * x[t][i] - 8 * sum_i w[o][i].
* ReLU, when requested, is the SFU ReLU of the fully accumulated value.

This module is the single source of truth for the arithmetic. The software
side (integer inference of the model) and the hardware side (schedule
generator, testbench, comparison) both use it, so an RTL result that equals
matmul_ref() is bit-exact with respect to the model.

Text files of an op case follow the Part 4 convention (input.txt, weight.txt,
psum.txt: one signed decimal integer per line):

    op.json     name, kind, positions T, d_in, d_out, relu and free-form notes
    input.txt   T * d_in lines, x[t][i] in row-major order (t outer, i inner)
    weight.txt  d_out * d_in lines, w[o][i] in row-major order (o outer)
    const.txt   d_out lines, c[o]
    psum.txt    T * d_out lines, expected y[t][o] in row-major order (t outer)
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np

LANES = 8                      # array rows = array columns = tile width
ACT_MAX = 15                   # unsigned 4-bit activation code
WEIGHT_MIN = -8                # signed 4-bit weight code
WEIGHT_MAX = 7
PSUM_BITS = 32
PSUM_MIN = -(1 << (PSUM_BITS - 1))
PSUM_MAX = (1 << (PSUM_BITS - 1)) - 1
MAX_POSITIONS = 64             # FIFO_DEPTH of the core: activation vectors per burst
SIGNED_ZERO_POINT = 8          # unsigned code = signed code + 8

# One bias tap: the seven lanes with activation 15 give a multiple of 15, the
# lane with activation 1 supplies the remainder. Bias-tap weights stay in
# [-7, 7], so the reachable range is 15 * 49 + 7 = 742.
BIAS_TAP_ACT = (15, 15, 15, 15, 15, 15, 15, 1)
BIAS_TAP_WEIGHT_MAX = 7
BIAS_TAP_LIMIT = 15 * 7 * BIAS_TAP_WEIGHT_MAX + BIAS_TAP_WEIGHT_MAX  # 742


def pad_to_lanes(n: int) -> int:
    """Smallest multiple of LANES that is >= n."""
    if n < 1:
        raise ValueError("dimension must be positive")
    return ((n + LANES - 1) // LANES) * LANES


def _as_int_array(a: Any, name: str, ndim: int) -> np.ndarray:
    arr = np.asarray(a)
    if arr.ndim != ndim:
        raise ValueError("%s must have %d dimensions, got shape %s" % (name, ndim, arr.shape))
    if not np.issubdtype(arr.dtype, np.integer):
        if not np.all(np.equal(np.mod(arr, 1), 0)):
            raise ValueError("%s must hold integers" % name)
    return arr.astype(np.int64)


def validate_operands(x: Any, w: Any, c: Any = None):
    """Check shapes and code ranges; return int64 copies (x, w, c)."""
    xi = _as_int_array(x, "x", 2)
    wi = _as_int_array(w, "w", 2)
    if xi.shape[1] != wi.shape[1]:
        raise ValueError("d_in mismatch: x %s, w %s" % (xi.shape, wi.shape))
    if xi.shape[0] < 1 or xi.shape[1] < 1 or wi.shape[0] < 1:
        raise ValueError("empty operand")
    if xi.min() < 0 or xi.max() > ACT_MAX:
        raise ValueError("activation code outside 0..%d" % ACT_MAX)
    if wi.min() < WEIGHT_MIN or wi.max() > WEIGHT_MAX:
        raise ValueError("weight code outside %d..%d" % (WEIGHT_MIN, WEIGHT_MAX))
    if c is None:
        ci = np.zeros(wi.shape[0], dtype=np.int64)
    else:
        ci = _as_int_array(c, "c", 1)
        if ci.shape[0] != wi.shape[0]:
            raise ValueError("c must have d_out entries")
    # Every value the 32-bit datapath can hold on the way (tap partial sums,
    # bias-tap partial sums, running accumulation) is bounded by this figure.
    bound = ACT_MAX * np.abs(wi).sum(axis=1) + np.abs(ci)
    if int(bound.max()) > PSUM_MAX:
        raise ValueError("result may overflow the signed %d-bit psum" % PSUM_BITS)
    return xi, wi, ci


def matmul_ref(x: Any, w: Any, c: Any = None, relu: bool = False) -> np.ndarray:
    """Reference result of the primitive: int64 array of shape [T, d_out]."""
    xi, wi, ci = validate_operands(x, w, c)
    y = xi @ wi.T + ci[None, :]
    if relu:
        y = np.maximum(y, 0)
    return y


def tile_counts(d_in: int, d_out: int):
    """Number of input tiles K and output tiles M after padding to 8 lanes."""
    return pad_to_lanes(d_in) // LANES, pad_to_lanes(d_out) // LANES


def tile_inputs(x: Any) -> np.ndarray:
    """Activation vectors per input tile: int64 [K, T, 8] (zero padded lanes)."""
    xi = _as_int_array(x, "x", 2)
    t, d_in = xi.shape
    k = pad_to_lanes(d_in) // LANES
    padded = np.zeros((t, k * LANES), dtype=np.int64)
    padded[:, :d_in] = xi
    return padded.reshape(t, k, LANES).transpose(1, 0, 2).copy()


def tile_weights(w: Any) -> np.ndarray:
    """Weight blocks: int64 [M, K, 8, 8], indexed [m][k][column c][row r].

    Entry [m][k][c][r] is w[8m+c][8k+r]; the eight row weights of column c form
    one weight word of the core (lane r in bits 4r+3..4r).
    """
    wi = _as_int_array(w, "w", 2)
    d_out, d_in = wi.shape
    m, k = pad_to_lanes(d_out) // LANES, pad_to_lanes(d_in) // LANES
    padded = np.zeros((m * LANES, k * LANES), dtype=np.int64)
    padded[:d_out, :d_in] = wi
    return padded.reshape(m, LANES, k, LANES).transpose(0, 2, 1, 3).copy()


def tap_psums(x: Any, w: Any) -> np.ndarray:
    """Per-tap partial sums the array produces: int64 [M, K, T, 8].

    Entry [m][k][t][c] = sum_r w[8m+c][8k+r] * x[t][8k+r].
    """
    xt = tile_inputs(x)            # [K, T, 8]
    wt = tile_weights(w)           # [M, K, 8(c), 8(r)]
    return np.einsum("ktr,mkcr->mktc", xt, wt)


def decompose_const(values: Any) -> np.ndarray:
    """Bias-tap weight tiles that realise eight per-column constants.

    values: 8 integers (one per output column of an output tile).
    Returns int64 [n_taps, 8, 8] indexed [tap][column c][row r] with weights in
    [-7, 7] such that for every column c

        sum_tap sum_r tiles[tap][c][r] * BIAS_TAP_ACT[r] == values[c].

    n_taps is 0 when all constants are zero, otherwise ceil(max|v| / 742).
    """
    v = _as_int_array(values, "values", 1)
    if v.shape[0] != LANES:
        raise ValueError("decompose_const expects %d values" % LANES)
    peak = int(np.abs(v).max())
    n_taps = (peak + BIAS_TAP_LIMIT - 1) // BIAS_TAP_LIMIT
    tiles = np.zeros((n_taps, LANES, LANES), dtype=np.int64)
    for c in range(LANES):
        remaining = int(v[c])
        for tap in range(n_taps):
            part = max(-BIAS_TAP_LIMIT, min(BIAS_TAP_LIMIT, remaining))
            remaining -= part
            unit = ((part + 7) % 15) - 7            # lane with activation 1
            fifteens = (part - unit) // 15          # exact: (part - unit) % 15 == 0
            tiles[tap, c, LANES - 1] = unit
            for r in range(LANES - 1):
                step = max(-BIAS_TAP_WEIGHT_MAX, min(BIAS_TAP_WEIGHT_MAX, fifteens))
                tiles[tap, c, r] = step
                fifteens -= step
            if fifteens != 0:
                raise AssertionError("bias tap capacity exceeded")
        if remaining != 0:
            raise AssertionError("constant not fully decomposed")
    return tiles


def bias_tap_value(tiles: Any) -> np.ndarray:
    """Per-column constant realised by bias-tap tiles [n_taps, 8, 8]."""
    t = np.asarray(tiles, dtype=np.int64)
    if t.size == 0:
        return np.zeros(LANES, dtype=np.int64)
    return (t * np.asarray(BIAS_TAP_ACT, dtype=np.int64)[None, None, :]).sum(axis=(0, 2))


def mac_count(positions: int, d_in: int, d_out: int) -> int:
    """Multiply-accumulate operations of the mathematical op (no padding)."""
    return int(positions) * int(d_in) * int(d_out)


@dataclass
class OpCase:
    """One primitive call with its operands and expected result."""

    name: str
    x: np.ndarray                  # [T, d_in]  unsigned codes 0..15
    w: np.ndarray                  # [d_out, d_in] signed codes -8..7
    c: np.ndarray                  # [d_out] signed constants
    relu: bool
    y: np.ndarray                  # [T, d_out] expected result
    kind: str = "linear"
    meta: Dict[str, Any] = field(default_factory=dict)

    @property
    def positions(self) -> int:
        return int(self.x.shape[0])

    @property
    def d_in(self) -> int:
        return int(self.x.shape[1])

    @property
    def d_out(self) -> int:
        return int(self.w.shape[0])


def make_case(name: str, x: Any, w: Any, c: Any = None, relu: bool = False,
              y: Any = None, kind: str = "linear",
              meta: Optional[Dict[str, Any]] = None) -> OpCase:
    """Build an OpCase. If y is given it must equal matmul_ref(x, w, c, relu)."""
    xi, wi, ci = validate_operands(x, w, c)
    ref = matmul_ref(xi, wi, ci, relu)
    if y is not None:
        yi = _as_int_array(y, "y", 2)
        if yi.shape != ref.shape or not np.array_equal(yi, ref):
            raise ValueError("supplied y of op %r differs from the primitive reference" % name)
    return OpCase(name=name, x=xi, w=wi, c=ci, relu=bool(relu), y=ref, kind=kind,
                  meta=dict(meta or {}))


def _write_ints(path: Path, values: np.ndarray) -> None:
    flat = np.asarray(values, dtype=np.int64).reshape(-1)
    with open(path, "w", encoding="ascii", newline="\n") as handle:
        handle.write("\n".join(str(int(v)) for v in flat))
        handle.write("\n")


def _read_ints(path: Path, count: int) -> np.ndarray:
    with open(path, "r", encoding="ascii") as handle:
        values = [int(line) for line in handle.read().split()]
    if len(values) != count:
        raise ValueError("%s holds %d integers, expected %d" % (path, len(values), count))
    return np.asarray(values, dtype=np.int64)


def write_case(case_dir: Any, case: OpCase) -> Path:
    """Write op.json, input.txt, weight.txt, const.txt and psum.txt."""
    out = Path(case_dir)
    out.mkdir(parents=True, exist_ok=True)
    header = {
        "name": case.name,
        "kind": case.kind,
        "positions": case.positions,
        "d_in": case.d_in,
        "d_out": case.d_out,
        "relu": bool(case.relu),
        "meta": case.meta,
    }
    with open(out / "op.json", "w", encoding="utf-8", newline="\n") as handle:
        json.dump(header, handle, indent=2, sort_keys=True)
        handle.write("\n")
    _write_ints(out / "input.txt", case.x)
    _write_ints(out / "weight.txt", case.w)
    _write_ints(out / "const.txt", case.c)
    _write_ints(out / "psum.txt", case.y)
    return out


def read_case(case_dir: Any) -> OpCase:
    """Read an op case and re-check its expected result against the reference."""
    src = Path(case_dir)
    with open(src / "op.json", "r", encoding="utf-8") as handle:
        header = json.load(handle)
    t, d_in, d_out = int(header["positions"]), int(header["d_in"]), int(header["d_out"])
    x = _read_ints(src / "input.txt", t * d_in).reshape(t, d_in)
    w = _read_ints(src / "weight.txt", d_out * d_in).reshape(d_out, d_in)
    c = _read_ints(src / "const.txt", d_out)
    y = _read_ints(src / "psum.txt", t * d_out).reshape(t, d_out)
    return make_case(header["name"], x, w, c, bool(header["relu"]), y=y,
                     kind=header.get("kind", "linear"), meta=header.get("meta"))


def list_cases(root: Any) -> List[Path]:
    """All op-case directories below root (those that contain op.json), sorted."""
    return sorted(p.parent for p in Path(root).rglob("op.json"))
