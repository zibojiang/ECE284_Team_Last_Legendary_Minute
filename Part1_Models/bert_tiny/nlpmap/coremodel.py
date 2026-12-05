"""Functional model of the core that executes a control program in Python.

This is a second, independent description of what hardware/rtl/core.v does
with a control word, written at the level of the datapath (two memories, L0,
8x8 weight tile, OFIFO, SFU) instead of gates. It exists because the RTL
simulation of a whole sentence takes hours: the model runs the same programs
about a thousand times faster, so many more sentences can be checked. Its
agreement with the RTL is itself tested (same programs, same captured words).

Timing facts taken from the RTL:
* A memory read registers the address; the data is used one clock later and
  always shows the current content of that word.
* A token is computed with the weights of all loads accepted before it.
* The result of an execute can be popped from the OFIFO 16 clocks later.
* SFU results are registered; a PMEM write stores the value from before the edge.
"""

from __future__ import annotations

from collections import deque
from typing import Any, Deque, List, Tuple

import numpy as np

from . import primitive as P
from . import schedule as S

_WRAP = 1 << P.PSUM_BITS
_HALF = 1 << (P.PSUM_BITS - 1)


def _wrap32(v: np.ndarray) -> np.ndarray:
    return (v + _HALF) % _WRAP - _HALF


def _lanes(word: int, signed: bool) -> np.ndarray:
    nib = np.array([(word >> (4 * r)) & 0xF for r in range(P.LANES)], dtype=np.int64)
    return np.where(nib > 7, nib - 16, nib) if signed else nib


def run_program(program: S.Program) -> np.ndarray:
    """Execute a program; returns the captured PMEM words, int64 [n_captures, 8].

    Raises AssertionError when the program reads an unwritten word, pops an
    empty FIFO or pops a vector that is not complete yet.
    """
    xmem: List[Any] = [None] * S.MEM_WORDS
    pmem = np.zeros((S.MEM_WORDS, P.LANES), dtype=np.int64)
    p_written = np.zeros(S.MEM_WORDS, dtype=bool)
    x_addr_q = p_addr_q = 0
    x_valid = p_valid = False
    l0: Deque[int] = deque()
    ofifo: Deque[Tuple[int, np.ndarray]] = deque()
    weights = np.zeros((P.LANES, P.LANES), dtype=np.int64)        # [column][row]
    load_column = 0
    acc = np.zeros(P.LANES, dtype=np.int64)
    relu_out = np.zeros(P.LANES, dtype=np.int64)
    captured: List[np.ndarray] = []
    rows = zip(program.inst.tolist(), program.acc_clear.tolist(), program.sfu_relu.tolist(),
               program.pmem_write_sel.tolist(), program.d_xmem.tolist(),
               program.capture.tolist())
    for cyc, (word, clr, relu, sel, d_xmem, cap) in enumerate(rows):
        x_en, p_en = not (word >> S.BIT_XMEM_CEN) & 1, not (word >> S.BIT_PMEM_CEN) & 1
        x_wen, p_wen = (word >> S.BIT_XMEM_WEN) & 1, (word >> S.BIT_PMEM_WEN) & 1
        x_addr = (word >> S.XMEM_ADDR_LSB) & 0x7FF
        p_addr = (word >> S.PMEM_ADDR_LSB) & 0x7FF
        pop_l0 = (word >> S.BIT_L0_POP) & 1
        is_load, is_execute = (word >> S.BIT_LOAD) & 1, (word >> S.BIT_EXECUTE) & 1
        pop_ofifo = (word >> S.BIT_OFIFO_POP) & 1
        assert (is_load + is_execute == 1) if pop_l0 else (is_load + is_execute == 0), \
            "cycle %d: an L0 pop needs exactly one token type" % cyc
        # values visible before the clock edge
        q_pmem = pmem[p_addr_q].copy() if (p_valid or cap) else None
        if cap:
            assert p_written[p_addr_q], "cycle %d: capture of an unwritten PMEM word" % cyc
            captured.append(q_pmem)
        acc_before, relu_before = acc, relu_out
        head = l0[0] if (pop_l0 and l0) else None
        # L0 push of the word read in the previous clock
        if (word >> S.BIT_L0_PUSH) & 1:
            assert x_valid and xmem[x_addr_q] is not None, "cycle %d: bad L0 push" % cyc
            l0.append(xmem[x_addr_q])
        # token
        if pop_l0:
            assert head is not None, "cycle %d: L0 pop on an empty FIFO" % cyc
            l0.popleft()
            if is_load:
                weights[load_column] = _lanes(head, signed=True)
                load_column = (load_column + 1) % P.LANES
            else:
                ofifo.append((cyc + S.EXECUTE_TO_OFIFO, weights @ _lanes(head, signed=False)))
        # SFU
        if clr:
            acc = np.zeros(P.LANES, dtype=np.int64)
        elif (word >> S.BIT_ACC) & 1:
            assert p_valid, "cycle %d: accumulate without a PMEM read" % cyc
            acc = _wrap32(acc + q_pmem)
        if relu:
            assert p_valid, "cycle %d: ReLU without a PMEM read" % cyc
            relu_out = np.maximum(q_pmem, 0)
        # PMEM port
        assert bool(pop_ofifo) == bool(p_en and not p_wen and sel == 0), \
            "cycle %d: an OFIFO pop and a PMEM write of the OFIFO head go together" % cyc
        if p_en and not p_wen:
            if sel == 0:
                assert ofifo and ofifo[0][0] <= cyc, "cycle %d: OFIFO vector not ready" % cyc
                pmem[p_addr] = _wrap32(ofifo.popleft()[1])
            else:
                pmem[p_addr] = acc_before if sel == 1 else relu_before
            p_written[p_addr] = True
        if p_en and p_wen:
            assert p_written[p_addr], "cycle %d: read of an unwritten PMEM word" % cyc
            p_addr_q = p_addr
        p_valid = bool(p_en and p_wen)
        # XMEM port
        if x_en and not x_wen:
            xmem[x_addr] = int(d_xmem)
        if x_en and x_wen:
            x_addr_q = x_addr
        x_valid = bool(x_en and x_wen)
    assert not l0 and not ofifo, "datapath not empty at the end of the program"
    return np.asarray(captured, dtype=np.int64).reshape(-1, P.LANES)


def run_call(x: Any, w: Any, c: Any = None, relu: bool = False,
             mem_words: int = S.MEM_WORDS) -> np.ndarray:
    """Result [T, d_out] of one primitive call computed through its control program."""
    program = S.build_program(x, w, c, relu, mem_words=mem_words)
    S.check_program(program)
    full = program.unpack_captures(run_program(program))
    d_out = program.d_out
    if np.count_nonzero(full[:, d_out:]):
        raise AssertionError("padded outputs are not zero")
    return full[:, :d_out]
