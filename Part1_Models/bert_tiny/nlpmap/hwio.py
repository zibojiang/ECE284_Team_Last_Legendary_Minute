"""Packing and unpacking between op cases and the memory words of the core.

The tile and lane order is NOT defined here: it comes from the primitive
(primitive.tile_inputs, tile_weights, decompose_const). This module only turns
the 8-lane vectors of the primitive into the bit patterns of the core and reads
the text files exchanged with the Verilog testbench Part1_Models/bert_tiny/tb/nlp_matmul_tb.v:

* XMEM word (32 bits): lane r = input channel r in bits [4r+3 : 4r]. An
  activation lane holds the unsigned code 0..15, a weight lane holds the
  two's-complement nibble of the signed code -8..7.
* PMEM word (256 bits): lane c = output channel c in bits [32c+31 : 32c],
  signed 32-bit.
* Program word (84 bits, one per clock, 21 hex digits per line for $readmemh):

      bits [33:0]   inst            (bits [35:34] are zero)
      bit  [36]     acc_clear
      bit  [37]     sfu_relu
      bits [39:38]  pmem_write_sel
      bits [71:40]  D_xmem
      bit  [72]     capture flag    (sample pmem_out in this cycle)
      bits [83:76]  stage mask      (accounting only, see schedule.STAGE_NAMES)

  Read as text the line is  SS K DDDDDDDD C IIIIIIIII  (stage, capture, D_xmem,
  control nibble, inst) without the spaces.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List, Tuple

import numpy as np

from . import primitive as P

LANES = P.LANES
XMEM_LANE_BITS = 4
PSUM_HEX_DIGITS = P.PSUM_BITS * LANES // 4          # 64 hex digits per PMEM word
PROGRAM_WORD_BITS = 84
PROGRAM_HEX_DIGITS = PROGRAM_WORD_BITS // 4         # 21 hex digits per program word
TRACE_COLUMNS = ("error", "ofifo_valid", "array_busy", "l0_ready", "l0_full")


def pack_lanes(lanes: Any) -> np.ndarray:
    """Pack [..., 8] lane values (4-bit codes, signed or unsigned) into uint32 words."""
    a = np.asarray(lanes, dtype=np.int64)
    if a.shape[-1] != LANES:
        raise ValueError("last dimension must be %d lanes" % LANES)
    if a.size and (a.min() < -8 or a.max() > 15):
        raise ValueError("lane value outside the 4-bit range")
    shifts = XMEM_LANE_BITS * np.arange(LANES, dtype=np.int64)
    return ((a & 0xF) << shifts).sum(axis=-1).astype(np.uint32)


def activation_words(x: Any) -> np.ndarray:
    """XMEM words of the activations: uint32 [K, T], word [k][t] = x[t][8k .. 8k+7]."""
    return pack_lanes(P.tile_inputs(x))


def weight_words(w: Any) -> np.ndarray:
    """XMEM words of the weights: uint32 [M, K, 8]; word [m][k][c] loads column c."""
    return pack_lanes(P.tile_weights(w))


def bias_tap_tiles(c: Any) -> List[np.ndarray]:
    """Bias-tap weight tiles per output tile: list of M arrays [n_taps, 8, 8]."""
    ci = np.asarray(c, dtype=np.int64).reshape(-1)
    m = P.pad_to_lanes(ci.shape[0]) // LANES
    padded = np.zeros(m * LANES, dtype=np.int64)
    padded[:ci.shape[0]] = ci
    return [P.decompose_const(padded[LANES * i:LANES * (i + 1)]) for i in range(m)]


def bias_tap_counts(c: Any) -> List[int]:
    """Number of bias taps of every output tile for the constants c[d_out]."""
    return [int(t.shape[0]) for t in bias_tap_tiles(c)]


def bias_tap_words(c: Any) -> List[np.ndarray]:
    """XMEM weight words of the bias taps: list of M arrays uint32 [n_taps, 8]."""
    return [pack_lanes(t) if t.shape[0] else np.zeros((0, LANES), dtype=np.uint32)
            for t in bias_tap_tiles(c)]


BIAS_ACT_WORD = int(pack_lanes(np.asarray(P.BIAS_TAP_ACT)))


def program_lines(inst: Any, acc_clear: Any, sfu_relu: Any, pmem_write_sel: Any,
                  d_xmem: Any, capture: Any, stage: Any) -> List[str]:
    """Hex text lines of a control program (one 84-bit word per clock)."""
    ctrl = (np.asarray(acc_clear, dtype=np.int64)
            | (np.asarray(sfu_relu, dtype=np.int64) << 1)
            | (np.asarray(pmem_write_sel, dtype=np.int64) << 2))
    columns = zip(np.asarray(stage, dtype=np.int64).tolist(),
                  np.asarray(capture, dtype=np.int64).tolist(),
                  np.asarray(d_xmem, dtype=np.int64).tolist(),
                  ctrl.tolist(),
                  np.asarray(inst, dtype=np.uint64).tolist())
    return ["%02x%x%08x%x%09x" % row for row in columns]


def write_text_lines(path: Any, lines: List[str]) -> None:
    """Write text lines with Unix line ends, creating the directory if needed."""
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="ascii", newline="\n") as handle:
        handle.write("\n".join(lines))
        handle.write("\n")


def parse_program_line(text: str) -> Dict[str, int]:
    """Fields of one program line (the inverse of program_lines)."""
    value = int(text, 16)
    return {
        "inst": value & ((1 << 34) - 1),
        "acc_clear": (value >> 36) & 1,
        "sfu_relu": (value >> 37) & 1,
        "pmem_write_sel": (value >> 38) & 3,
        "d_xmem": (value >> 40) & 0xFFFFFFFF,
        "capture": (value >> 72) & 1,
        "stage": (value >> 76) & 0xFF,
    }


def unpack_psum_word(text: str) -> List[int]:
    """Eight signed 32-bit lanes of one 256-bit hex word (lane 0 = least significant)."""
    value = int(text, 16)
    lanes = []
    for lane in range(LANES):
        v = (value >> (P.PSUM_BITS * lane)) & 0xFFFFFFFF
        lanes.append(v - (1 << P.PSUM_BITS) if v & 0x80000000 else v)
    return lanes


def pack_psum_word(lanes: Any) -> str:
    """256-bit hex word of eight signed 32-bit lanes (the inverse of unpack_psum_word)."""
    value = 0
    for lane, v in enumerate(np.asarray(lanes, dtype=np.int64).reshape(LANES).tolist()):
        value |= (int(v) & 0xFFFFFFFF) << (P.PSUM_BITS * lane)
    return "%064x" % value


def read_capture_file(path: Any) -> Tuple[np.ndarray, List[int]]:
    """Captured PMEM words written by the testbench.

    Returns (words, bad): words is int64 [n, 8]; bad lists the indices of the
    words that are not clean 256-bit values (X or Z digits, wrong length).
    Such words are returned as zeros and must be treated as failures.
    """
    rows, bad = [], []
    with open(path, "r", encoding="ascii") as handle:
        for line in handle:
            text = line.strip()
            if not text:
                continue
            if len(text) != PSUM_HEX_DIGITS or re.fullmatch(r"[0-9a-fA-F]+", text) is None:
                bad.append(len(rows))
                rows.append([0] * LANES)
            else:
                rows.append(unpack_psum_word(text))
    return np.asarray(rows, dtype=np.int64).reshape(-1, LANES), bad


def read_trace_file(path: Any) -> np.ndarray:
    """Per-cycle status trace of the testbench: uint8 [cycles, 5].

    Columns (TRACE_COLUMNS): error, ofifo_valid, array_busy, l0_ready, l0_full,
    each sampled just before the rising clock edge of the cycle, with the
    control word of the cycle applied. X or Z is returned as 2.
    """
    rows = []
    with open(path, "r", encoding="ascii") as handle:
        for line in handle:
            text = line.strip()
            if text:
                rows.append([int(ch) if ch in "01" else 2 for ch in text])
    return np.asarray(rows, dtype=np.uint8).reshape(-1, len(TRACE_COLUMNS))


def parse_tb_result(log_text: str) -> Dict[str, int]:
    """Key=value integers of the NLP_TB_RESULT line of the testbench log.

    Returns an empty dict when the line is missing (the simulation did not finish).
    """
    for line in log_text.splitlines():
        if line.startswith("NLP_TB_RESULT"):
            fields = {}
            for token in line.split()[1:]:
                key, _, value = token.partition("=")
                try:
                    fields[key] = int(value)
                except ValueError:
                    fields[key] = -1          # X or Z printed by the simulator
            return fields
    return {}


def write_int_lines(path: Any, values: Any) -> None:
    """One signed decimal integer per line (the layout of psum.txt)."""
    flat = np.asarray(values, dtype=np.int64).reshape(-1)
    write_text_lines(path, [str(int(v)) for v in flat])


def read_int_lines(path: Any) -> np.ndarray:
    """All signed decimal integers of a text file, int64 [n]."""
    with open(path, "r", encoding="ascii") as handle:
        return np.asarray([int(tok) for tok in handle.read().split()], dtype=np.int64)
