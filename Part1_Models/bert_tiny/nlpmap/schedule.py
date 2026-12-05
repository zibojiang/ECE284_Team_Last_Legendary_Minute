"""Open-loop control program that runs one primitive call on the unmodified core.

The core (hardware/rtl/core.v) has no controller: the 34-bit ``inst`` word and
three side signals drive the datapath enables every clock. This module turns one
primitive call  y[t][o] = f(sum_i w[o][i] * x[t][i] + c[o])  into such a program,
one control word per clock, with every latency of the RTL resolved here:

* XMEM read at cycle n -> L0 push at n+1 -> L0 pop (load or execute) at n+2.
  The three stages stream, one word per clock.
* Load and execute tokens travel through the array on the same registers, so a
  token sees exactly the weights of all loads accepted before it. Weight loads
  and executes are issued back to back, without waiting for ``array_busy``.
* An execute accepted at cycle t has all eight columns in the OFIFO from cycle
  t+16 on (ROWS-1 + column skew + output register + FIFO write).
* PMEM read at cycle n -> SFU accumulate or ReLU at n+1; an SFU result is
  written to PMEM one cycle after the edge that computed it.

Memory map of one call (both SRAMs have 2048 words):

  XMEM  0..7        weight words of the tile being loaded (one per column)
        8           activation word of the bias taps (15,...,15,1)
        16..        activation tiles of the current segment, T words per tile
  PMEM  0..7        bias-tap results of the current output tile
        8..         raw tap results of the current group, T words per tap
        top         running sums / results: T words, or M*T words when the
                    input tiles do not fit XMEM at once (segmented mode)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from . import hwio
from . import primitive as P

MEM_WORDS = 2048
LANES = P.LANES

# inst bit positions (hardware/rtl/core.v)
BIT_LOAD = 0
BIT_EXECUTE = 1
BIT_L0_PUSH = 2
BIT_L0_POP = 3
BIT_OFIFO_POP = 6
XMEM_ADDR_LSB = 7
BIT_XMEM_WEN = 18
BIT_XMEM_CEN = 19
PMEM_ADDR_LSB = 20
BIT_PMEM_WEN = 31
BIT_PMEM_CEN = 32
BIT_ACC = 33
IDLE_INST = (1 << BIT_XMEM_CEN) | (1 << BIT_XMEM_WEN) | (1 << BIT_PMEM_CEN) | (1 << BIT_PMEM_WEN)

# latencies of the RTL, in clocks
READ_TO_POP = 2          # XMEM read -> L0 push -> L0 pop
EXECUTE_TO_OFIFO = 16    # execute accepted -> complete vector poppable
TILE_HEAD = LANES + LANES + READ_TO_POP          # weight writes + weight reads + pipeline
TILE_POP_LAG = TILE_HEAD + EXECUTE_TO_OFIFO      # tile start -> first OFIFO pop
FIFO_DEPTH = 64
TAIL_CYCLES = 4

# memory map
X_WEIGHT_BASE = 0
X_BIAS_ADDR = 8
X_ACT_BASE = 16
P_BIAS_BASE = 0
P_RAW_BASE = 8
MAX_BIAS_TAPS = P_RAW_BASE - P_BIAS_BASE

# per-cycle activity flags (program bits 83:76, accounting only)
STAGE_NAMES = ("xmem_write", "xmem_read", "weight_load", "execute",
               "ofifo_to_pmem", "accumulate", "relu", "readout")
STAGE_BIT = {name: 1 << i for i, name in enumerate(STAGE_NAMES)}


class ScheduleError(ValueError):
    """The call does not fit the memories of the core with this schedule."""


@dataclass
class Program:
    """Control program of one primitive call, one entry per clock."""

    inst: np.ndarray                 # uint64 [n]
    acc_clear: np.ndarray            # uint8 [n]
    sfu_relu: np.ndarray             # uint8 [n]
    pmem_write_sel: np.ndarray       # uint8 [n]
    d_xmem: np.ndarray               # uint32 [n]
    capture: np.ndarray              # uint8 [n], sample pmem_out in this cycle
    stage: np.ndarray                # uint8 [n], STAGE_BIT mask
    capture_map: np.ndarray          # int64 [n_captures, 2] = (position t, output tile m)
    positions: int
    d_out: int
    info: Dict[str, Any] = field(default_factory=dict)

    @property
    def cycles(self) -> int:
        return int(self.inst.shape[0])

    def lines(self) -> List[str]:
        """Hex text of the program, one line per clock (hwio.program_lines)."""
        return hwio.program_lines(self.inst, self.acc_clear, self.sfu_relu,
                                  self.pmem_write_sel, self.d_xmem, self.capture, self.stage)

    def unpack_captures(self, words: Any) -> np.ndarray:
        """Captured PMEM words int64 [n_captures, 8] -> int64 [T, 8*M].

        The columns beyond d_out are the padded lanes of the last output tile;
        the array computes them with zero weights, so they must read zero.
        """
        w = np.asarray(words, dtype=np.int64).reshape(-1, LANES)
        if w.shape[0] != self.capture_map.shape[0]:
            raise ValueError("expected %d captured words, got %d"
                             % (self.capture_map.shape[0], w.shape[0]))
        m_tiles = P.pad_to_lanes(self.d_out) // LANES
        y = np.zeros((self.positions, m_tiles * LANES), dtype=np.int64)
        for (t, m), lanes in zip(self.capture_map.tolist(), w):
            y[t, LANES * m:LANES * (m + 1)] = lanes
        return y


class _Builder:
    """Collects micro-operations on two timelines and renders the control words.

    ``xc`` is the next free clock of the XMEM-side stream (memory writes, reads,
    L0, tokens); ``pc`` is the next free clock of the PMEM port. A tile starts no
    earlier than ``pc - TILE_POP_LAG`` so that its OFIFO pops never wait.
    """

    KINDS = ("xw", "xr", "push", "load", "exec", "opop", "pr", "acc", "clr",
             "relu", "pw", "cap", "stage")

    def __init__(self) -> None:
        self.ops: Dict[str, List[np.ndarray]] = {k: [] for k in self.KINDS}
        self.xc = 0
        self.pc = 0
        self.captures: List[Tuple[int, int]] = []

    def _add(self, kind: str, cycles: Any, *columns: Any) -> None:
        cyc = np.atleast_1d(np.asarray(cycles, dtype=np.int64))
        cols = [cyc] + [np.broadcast_to(np.asarray(c, dtype=np.int64), cyc.shape)
                        for c in columns]
        self.ops[kind].append(np.stack(cols, axis=1))

    def _stage(self, name: str, cycles: Any) -> None:
        self._add("stage", cycles, STAGE_BIT[name])

    def xmem_write(self, addrs: Any, words: Any) -> None:
        """Host writes into XMEM, one word per clock."""
        addrs = np.atleast_1d(np.asarray(addrs, dtype=np.int64))
        cyc = self.xc + np.arange(addrs.shape[0])
        self._add("xw", cyc, addrs, words)
        self._stage("xmem_write", cyc)
        self.xc += addrs.shape[0]

    def tile(self, weight_words: Any, act_addrs: Any, raw_addrs: Any) -> None:
        """Load one 8x8 weight tile and run it over the activation words."""
        act_addrs = np.atleast_1d(np.asarray(act_addrs, dtype=np.int64))
        raw_addrs = np.atleast_1d(np.asarray(raw_addrs, dtype=np.int64))
        n = act_addrs.shape[0]
        eight = np.arange(LANES)
        s = max(self.xc, self.pc - TILE_POP_LAG)
        self._add("xw", s + eight, X_WEIGHT_BASE + eight, weight_words)
        self._stage("xmem_write", s + eight)
        reads = s + LANES + np.arange(LANES + n)
        self._add("xr", reads, np.concatenate([X_WEIGHT_BASE + eight, act_addrs]))
        self._stage("xmem_read", reads)
        self._add("push", reads + 1)
        loads = s + LANES + READ_TO_POP + eight
        self._add("load", loads)
        self._stage("weight_load", loads)
        executes = s + TILE_HEAD + np.arange(n)
        self._add("exec", executes)
        self._stage("execute", executes)
        pops = executes + EXECUTE_TO_OFIFO
        self._add("opop", pops, raw_addrs)
        self._stage("ofifo_to_pmem", pops)
        self.xc = s + 2 * LANES + n
        self.pc = s + TILE_POP_LAG + n

    def accumulate(self, term_addrs: Any, write_addrs: Any) -> None:
        """Per position: clear the SFU, add n PMEM words, write the sum to PMEM.

        term_addrs: int [T, n] PMEM addresses; write_addrs: int [T].
        Clocks of one position: clear + read 0 | acc 0 + read 1 | ... | acc n-1 | write.
        """
        term_addrs = np.asarray(term_addrs, dtype=np.int64)
        t_count, n = term_addrs.shape
        period = n + 2
        base = self.pc + np.arange(t_count) * period
        reads = base[:, None] + np.arange(n)[None, :]
        self._add("clr", base)
        self._add("pr", reads.reshape(-1), term_addrs.reshape(-1))
        self._add("acc", (reads + 1).reshape(-1))
        self._add("pw", base + n + 1, write_addrs, 1)
        self._stage("accumulate", self.pc + np.arange(t_count * period))
        self.pc += t_count * period

    def relu_pass(self, addrs: Any) -> None:
        """Per position: read a PMEM word, register its ReLU, write it back."""
        addrs = np.atleast_1d(np.asarray(addrs, dtype=np.int64))
        base = self.pc + 3 * np.arange(addrs.shape[0])
        self._add("pr", base, addrs)
        self._add("relu", base + 1)
        self._add("pw", base + 2, addrs, 2)
        self._stage("relu", self.pc + np.arange(3 * addrs.shape[0]))
        self.pc += 3 * addrs.shape[0]

    def readout(self, addrs: Any, m: int) -> None:
        """Read result words; pmem_out is captured in the clock after each read."""
        addrs = np.atleast_1d(np.asarray(addrs, dtype=np.int64))
        cyc = self.pc + np.arange(addrs.shape[0])
        self._add("pr", cyc, addrs)
        self._add("cap", cyc + 1)
        self._stage("readout", cyc)
        self.captures.extend((t, m) for t in range(addrs.shape[0]))
        self.pc += addrs.shape[0]

    def _table(self, kind: str, width: int) -> np.ndarray:
        parts = self.ops[kind]
        if not parts:
            return np.zeros((0, width), dtype=np.int64)
        return np.concatenate(parts, axis=0)

    @staticmethod
    def _exclusive(name: str, *cycle_arrays: np.ndarray) -> None:
        cyc = np.concatenate(cycle_arrays)
        if np.unique(cyc).shape[0] != cyc.shape[0]:
            raise AssertionError("%s is used twice in one clock" % name)

    def render(self) -> Dict[str, np.ndarray]:
        """Control arrays of the whole program (idle clocks filled in)."""
        xw, xr = self._table("xw", 3), self._table("xr", 2)
        push, load, ex = self._table("push", 1), self._table("load", 1), self._table("exec", 1)
        opop, pr, pw = self._table("opop", 2), self._table("pr", 2), self._table("pw", 3)
        acc, clr, relu = self._table("acc", 1), self._table("clr", 1), self._table("relu", 1)
        cap, stage = self._table("cap", 1), self._table("stage", 2)
        self._exclusive("the XMEM port", xw[:, 0], xr[:, 0])
        self._exclusive("the PMEM port", opop[:, 0], pr[:, 0], pw[:, 0])
        self._exclusive("the L0 pop", load[:, 0], ex[:, 0])
        for name, table in (("L0 push", push), ("accumulate", acc), ("clear", clr),
                            ("ReLU", relu), ("capture", cap)):
            self._exclusive(name, table[:, 0])
        last = max(int(t[:, 0].max()) for t in (xw, xr, push, load, ex, opop, pr, pw,
                                                acc, clr, relu, cap) if t.shape[0])
        n = last + 1 + TAIL_CYCLES
        inst = np.full(n, IDLE_INST, dtype=np.int64)
        d_xmem = np.zeros(n, dtype=np.int64)
        sel = np.zeros(n, dtype=np.int64)
        flags = {k: np.zeros(n, dtype=np.int64) for k in ("clr", "relu", "cap", "stage")}
        both_x = (1 << BIT_XMEM_CEN) | (1 << BIT_XMEM_WEN)
        both_p = (1 << BIT_PMEM_CEN) | (1 << BIT_PMEM_WEN)
        inst[xw[:, 0]] = (inst[xw[:, 0]] & ~both_x) | (xw[:, 1] << XMEM_ADDR_LSB)
        d_xmem[xw[:, 0]] = xw[:, 2]
        inst[xr[:, 0]] = (inst[xr[:, 0]] & ~(1 << BIT_XMEM_CEN)) | (xr[:, 1] << XMEM_ADDR_LSB)
        inst[push[:, 0]] |= 1 << BIT_L0_PUSH
        inst[load[:, 0]] |= (1 << BIT_L0_POP) | (1 << BIT_LOAD)
        inst[ex[:, 0]] |= (1 << BIT_L0_POP) | (1 << BIT_EXECUTE)
        inst[opop[:, 0]] = ((inst[opop[:, 0]] & ~both_p) | (1 << BIT_OFIFO_POP)
                            | (opop[:, 1] << PMEM_ADDR_LSB))
        inst[pr[:, 0]] = (inst[pr[:, 0]] & ~(1 << BIT_PMEM_CEN)) | (pr[:, 1] << PMEM_ADDR_LSB)
        inst[pw[:, 0]] = (inst[pw[:, 0]] & ~both_p) | (pw[:, 1] << PMEM_ADDR_LSB)
        sel[pw[:, 0]] = pw[:, 2]
        inst[acc[:, 0]] |= 1 << BIT_ACC
        flags["clr"][clr[:, 0]] = 1
        flags["relu"][relu[:, 0]] = 1
        flags["cap"][cap[:, 0]] = 1
        np.bitwise_or.at(flags["stage"], stage[:, 0], stage[:, 1])
        counts = {k: int(self._table(k, 1).shape[0]) for k in self.KINDS if k != "stage"}
        return {"inst": inst, "d_xmem": d_xmem, "sel": sel, "clr": flags["clr"],
                "relu": flags["relu"], "cap": flags["cap"], "stage": flags["stage"],
                "counts": counts}


@dataclass
class Plan:
    """How one call is split to fit the two 2048-word memories."""

    positions: int
    k_tiles: int
    m_tiles: int
    segments: List[List[int]]        # input tiles held in XMEM together
    group: int                       # taps accumulated per SFU pass
    segmented: bool                  # running sums of all output tiles kept in PMEM
    run_base: int


def make_plan(positions: int, d_in: int, d_out: int, mem_words: int = MEM_WORDS) -> Plan:
    """Segment and group sizes of a call with the given dimensions.

    mem_words below 2048 makes the plan use only the first words of both
    memories. The tests use it to reach the segmented and the grouped paths
    with small cases; a real run always uses the full memories.
    """
    if not 1 <= positions <= P.MAX_POSITIONS:
        raise ScheduleError("positions must be in 1..%d" % P.MAX_POSITIONS)
    if not 1 <= mem_words <= MEM_WORDS:
        raise ScheduleError("mem_words must be in 1..%d" % MEM_WORDS)
    k_tiles, m_tiles = P.tile_counts(d_in, d_out)
    seg_cap = (mem_words - X_ACT_BASE) // positions
    if seg_cap < 1:
        raise ScheduleError("XMEM cannot hold one activation tile of %d positions" % positions)
    segmented = k_tiles > seg_cap
    run_words = positions * (m_tiles if segmented else 1)
    group = (mem_words - P_RAW_BASE - run_words) // positions
    if group < 1:
        raise ScheduleError("PMEM cannot hold the running sums of %d output tiles "
                            "and one tap for %d positions" % (m_tiles, positions))
    segments = [list(range(i, min(i + seg_cap, k_tiles)))
                for i in range(0, k_tiles, seg_cap)]
    return Plan(positions, k_tiles, m_tiles, segments, group, segmented,
                mem_words - run_words)


def build_program(x: Any, w: Any, c: Any = None, relu: bool = False,
                  mem_words: int = MEM_WORDS) -> Program:
    """Control program of y = f(x @ w.T + c) for the unmodified core."""
    xi, wi, ci = P.validate_operands(x, w, c)
    t_count, d_in = xi.shape
    d_out = wi.shape[0]
    plan = make_plan(t_count, d_in, d_out, mem_words)
    act = hwio.activation_words(xi)              # [K, T]
    wts = hwio.weight_words(wi)                  # [M, K, 8]
    bias = hwio.bias_tap_words(ci)               # M arrays [n_taps, 8]
    taps = [int(b.shape[0]) for b in bias]
    if max(taps) > MAX_BIAS_TAPS:
        raise ScheduleError("more than %d bias taps in one output tile" % MAX_BIAS_TAPS)
    t_idx = np.arange(t_count)
    b = _Builder()
    if any(taps):
        b.xmem_write([X_BIAS_ADDR], [hwio.BIAS_ACT_WORD])
    for si, seg in enumerate(plan.segments):
        for j, k in enumerate(seg):
            b.xmem_write(X_ACT_BASE + j * t_count + t_idx, act[k])
        for m in range(plan.m_tiles):
            run = plan.run_base + (m * t_count if plan.segmented else 0) + t_idx
            for g0 in range(0, len(seg), plan.group):
                first = si == 0 and g0 == 0
                columns = [] if first else [run]
                if first:
                    for n_b in range(taps[m]):
                        b.tile(bias[m][n_b], [X_BIAS_ADDR], [P_BIAS_BASE + n_b])
                        columns.append(np.full(t_count, P_BIAS_BASE + n_b))
                for j, k in enumerate(seg[g0:g0 + plan.group]):
                    raw = P_RAW_BASE + j * t_count + t_idx
                    b.tile(wts[m][k], X_ACT_BASE + (g0 + j) * t_count + t_idx, raw)
                    columns.append(raw)
                b.accumulate(np.stack(columns, axis=1), run)
            if si == len(plan.segments) - 1:
                if relu:
                    b.relu_pass(run)
                b.readout(run, m)
    r = b.render()
    n = int(r["inst"].shape[0])
    counts = r["counts"]
    data_macs = t_count * plan.k_tiles * plan.m_tiles * LANES * LANES
    info = {
        "positions": t_count, "d_in": d_in, "d_out": d_out, "relu": bool(relu),
        "k_tiles": plan.k_tiles, "m_tiles": plan.m_tiles,
        "segments": len(plan.segments), "group": plan.group, "segmented": plan.segmented,
        "bias_taps": taps, "cycles": n, "counts": counts,
        "useful_macs": P.mac_count(t_count, d_in, d_out),
        "array_macs": data_macs,
        "bias_macs": sum(taps) * LANES * LANES,
        "stage_cycles": {name: int(((r["stage"] >> i) & 1).sum())
                         for i, name in enumerate(STAGE_NAMES)},
        "idle_cycles": int((r["stage"] == 0).sum()),
    }
    return Program(
        inst=r["inst"].astype(np.uint64), acc_clear=r["clr"].astype(np.uint8),
        sfu_relu=r["relu"].astype(np.uint8), pmem_write_sel=r["sel"].astype(np.uint8),
        d_xmem=r["d_xmem"].astype(np.uint32), capture=r["cap"].astype(np.uint8),
        stage=r["stage"].astype(np.uint8),
        capture_map=np.asarray(b.captures, dtype=np.int64).reshape(-1, 2),
        positions=t_count, d_out=d_out, info=info)


def check_program(prog: Program) -> Dict[str, int]:
    """Control-level model of the core: every clock must be legal for the RTL.

    Mirrors the conditions that set the sticky ``error`` flag of corelet.v
    (rejected FIFO operations, SFU enables without a preceding PMEM read,
    invalid PMEM write modes) and adds data-flow rules the RTL cannot see:
    no read of a memory word that was never written, no OFIFO vector dropped,
    and an empty datapath at the end. Raises AssertionError at the first
    violation; returns peak occupancies otherwise.
    """
    def fail(cycle: int, text: str) -> None:
        raise AssertionError("cycle %d: %s" % (cycle, text))

    x_written = np.zeros(MEM_WORDS, dtype=bool)
    p_written = np.zeros(MEM_WORDS, dtype=bool)
    ready_at: List[int] = []         # clock from which each outstanding vector can pop
    head = 0
    l0 = peak_l0 = peak_out = load_column = 0
    x_valid = p_valid = False
    rows = zip(prog.inst.tolist(), prog.acc_clear.tolist(), prog.sfu_relu.tolist(),
               prog.pmem_write_sel.tolist())
    for cyc, (word, clr, relu, sel) in enumerate(rows):
        bit = lambda i: (word >> i) & 1
        if (word >> 4) & 3:
            fail(cyc, "reserved inst bits set")
        x_en, p_en = not bit(BIT_XMEM_CEN), not bit(BIT_PMEM_CEN)
        x_read, x_write = x_en and bit(BIT_XMEM_WEN), x_en and not bit(BIT_XMEM_WEN)
        p_read, p_write = p_en and bit(BIT_PMEM_WEN), p_en and not bit(BIT_PMEM_WEN)
        x_addr = (word >> XMEM_ADDR_LSB) & 0x7FF
        p_addr = (word >> PMEM_ADDR_LSB) & 0x7FF
        load = bit(BIT_L0_POP) and bit(BIT_LOAD) and not bit(BIT_EXECUTE)
        execute = bit(BIT_L0_POP) and bit(BIT_EXECUTE) and not bit(BIT_LOAD)
        if bit(BIT_LOAD) and bit(BIT_EXECUTE):
            fail(cyc, "load and execute together")
        if bit(BIT_L0_POP) and not (load or execute):
            fail(cyc, "L0 pop without a token type")
        if (bit(BIT_LOAD) or bit(BIT_EXECUTE)) and not bit(BIT_L0_POP):
            fail(cyc, "token type without an L0 pop")
        outstanding = len(ready_at) - head
        o_pop = bit(BIT_OFIFO_POP)
        mode_ok = (sel == 0 or (sel == 1 and not bit(BIT_ACC) and not clr)
                   or (sel == 2 and not relu))
        if o_pop:
            if outstanding == 0 or ready_at[head] > cyc:
                fail(cyc, "OFIFO pop without a complete vector")
            if not (p_write and sel == 0):
                fail(cyc, "OFIFO vector popped without being stored")
        if (load or execute) and l0 == 0:
            fail(cyc, "L0 pop on an empty FIFO")
        if execute and outstanding >= FIFO_DEPTH and not o_pop:
            fail(cyc, "execute without a free OFIFO slot")
        if bit(BIT_L0_PUSH):
            if not x_valid:
                fail(cyc, "L0 push without a preceding XMEM read")
            if l0 >= FIFO_DEPTH and not (load or execute):
                fail(cyc, "L0 push on a full FIFO")
        if bit(BIT_ACC) and (not p_valid or clr):
            fail(cyc, "accumulate without a preceding PMEM read, or with clear")
        if relu and not p_valid:
            fail(cyc, "ReLU without a preceding PMEM read")
        if p_write and (not mode_ok or (sel == 0 and not o_pop)):
            fail(cyc, "PMEM write in an invalid mode")
        if sel == 3:
            fail(cyc, "pmem_write_sel 3 is not defined")
        if x_read and not x_written[x_addr]:
            fail(cyc, "XMEM word %d read before it was written" % x_addr)
        if p_read and not p_written[p_addr]:
            fail(cyc, "PMEM word %d read before it was written" % p_addr)
        if x_write:
            x_written[x_addr] = True
        if p_write:
            p_written[p_addr] = True
        l0 += bit(BIT_L0_PUSH) - (1 if (load or execute) else 0)
        if execute:
            ready_at.append(cyc + EXECUTE_TO_OFIFO)
        if o_pop:
            head += 1
        if load:
            load_column = (load_column + 1) % LANES
        peak_l0 = max(peak_l0, l0)
        peak_out = max(peak_out, len(ready_at) - head)
        x_valid, p_valid = bool(x_read), bool(p_read)
    if l0 or len(ready_at) != head or load_column:
        fail(prog.cycles, "datapath not empty at the end of the program")
    return {"peak_l0": peak_l0, "peak_outstanding": peak_out}


def count_cycles(positions: int, d_in: int, d_out: int, bias_taps: Any,
                 relu: bool = False, mem_words: int = MEM_WORDS) -> int:
    """Length in clocks of the program of a call, without building it.

    bias_taps: number of bias taps of every output tile (hwio.bias_tap_counts).
    Follows the two cursors of _Builder; tests/test_schedule.py checks that it
    equals Program.cycles.
    """
    plan = make_plan(positions, d_in, d_out, mem_words)
    taps = [int(v) for v in bias_taps]
    if len(taps) != plan.m_tiles:
        raise ValueError("bias_taps must have one entry per output tile")
    xc = 1 if any(taps) else 0
    pc = 0
    for si, seg in enumerate(plan.segments):
        xc += len(seg) * positions
        for m in range(plan.m_tiles):
            for g0 in range(0, len(seg), plan.group):
                first = si == 0 and g0 == 0
                n_group = len(seg[g0:g0 + plan.group])
                lengths = ([1] * taps[m] if first else []) + [positions] * n_group
                for n in lengths:
                    start = max(xc, pc - TILE_POP_LAG)
                    xc = start + 2 * LANES + n
                    pc = start + TILE_POP_LAG + n
                terms = n_group + (taps[m] if first else 1)
                pc += positions * (terms + 2)
            if si == len(plan.segments) - 1:
                pc += positions * (4 if relu else 1)
    return pc + 1 + TAIL_CYCLES
