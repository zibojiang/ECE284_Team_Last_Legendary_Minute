"""Per-edge model of the multicore testbench as a microcode program.

hardware/tb/scalable_core_tb.v (branch multicore-testbench @ 0dd7d0a) drives
scalable_core with one operation per clock edge: allocate / reject / release a
tile, or send one tagged command. Its schedule does not depend on the case data:
only the data words, accumulation addresses and expected results do, and those
come from per-case ROMs on the board. This module mirrors the testbench's tasks
line by line and emits one microcode word per clock edge, plus a final END word.
Every wait_for_arrays loop takes WAIT_EDGES edges (measured: all 36 waits of the
3-tile run take 15); the board checks in each wait edge that the arrays are
still busy and afterwards that they have drained, so a different drain time
fails the run. The 2-tile run (part4_golden) is the first wave of the 3-tile
run, so both use one program: a 2-tile run ends at W1_END.

The simulation (run_sim.py) proves that this program equals the testbench by
comparing the board self-test's input trace with the testbench's, edge by edge.
"""
WAIT_EDGES = 15
TAPS, COLS, PADDED, PIXELS = 9, 8, 36, 16
WEIGHT_BASE, RESULT_BASE = 1024, 512
G_RAW, G_RELU, G_SLOT = 972, 1020, 1068      # golden layout per case slot

OPS = {"RST": 0, "IDLE": 1, "ALLOC": 2, "REJA": 3, "STALE": 4, "CMD": 5, "REL": 6, "REJR": 7}
CLS = {"IDLE": 0, "XW": 1, "XR": 2, "L0P": 3, "LOAD": 4, "EXEC": 5, "PW_POP": 6, "PR": 7, "PW": 8,
       "ACC": 9, "PR_ACC": 10}
MCHK = {None: 0, "alloc": 1, "busy": 2, "ofifo": 3}
# Bit layout of one microcode word (58 bits); rtl/mc_player.v decodes the same fields.
FIELDS = [("op", 0, 3), ("tag", 3, 8), ("ecore", 11, 1), ("cls", 12, 4), ("addr", 16, 11),
          ("dsel", 27, 8), ("wsel", 35, 2), ("aclr", 37, 1), ("relu", 38, 1), ("gchk", 39, 1),
          ("gidx", 40, 11), ("mchk", 51, 2), ("mval", 53, 2), ("wbusy", 55, 1), ("wexit", 56, 1),
          ("end", 57, 1)]
WIDTH = 58


def tile_tag(tile):
    return 0x21 * (tile + 1)


class Program:
    def __init__(self):
        self.words = []
        self.pre = {}                 # checks for the next word (state after the previous edge)

    def edge(self, op, **f):
        w = dict(op=op, **f)
        w.update(self.pre)
        self.pre = {}
        self.words.append(w)

    def check_mask(self, kind, value):
        if "mchk" in self.pre:
            raise ValueError("two mask checks on one edge")
        self.pre.update(mchk=kind, mval=value)

    def cmd(self, tag, cls, addr=0, dsel=0, wsel=0, aclr=0, relu=0, gidx=None):
        self.edge("CMD", tag=tag, cls=cls, addr=addr, dsel=dsel, wsel=wsel, aclr=aclr, relu=relu,
                  gchk=int(gidx is not None), gidx=gidx or 0)

    def wait_for_arrays(self):
        for _ in range(WAIT_EDGES):
            self.edge("IDLE", wbusy=1)
        self.pre["wexit"] = 1

    def run_wave(self, first, second, count):
        tiles = [first, second][:count]
        tags = [tile_tag(t) for t in tiles]
        mask = (1 << count) - 1
        for slot in range(count):
            self.edge("ALLOC", tag=tags[slot], ecore=slot)
        self.check_mask("alloc", mask)
        self.edge("REJA", tag=tile_tag(first))
        if count == 2:
            self.edge("REJA", tag=tile_tag(2))
        else:
            self.edge("STALE", tag=tile_tag(1))
        # Stage 1: shared padded activation tile into each core's XMEM.
        for index in range(PADDED):
            for slot in range(count):
                self.cmd(tags[slot], "XW", addr=index, dsel=index)
        for tap in range(TAPS):
            for index in range(COLS):
                for slot in range(count):
                    self.cmd(tags[slot], "XW", addr=WEIGHT_BASE + index,
                             dsel=PADDED + (tiles[slot] * TAPS + tap) * COLS + index)
            # Stage 2: weight SRAM -> L0 -> PE registers.
            for index in range(COLS):
                for slot in range(count):
                    self.cmd(tags[slot], "XR", addr=WEIGHT_BASE + index)
                    self.cmd(tags[slot], "L0P")
            if tap == 0:
                self.edge("REJR", tag=tile_tag(first))
            for index in range(COLS):
                for slot in range(count):
                    self.cmd(tags[slot], "LOAD")
            self.wait_for_arrays()
            # Stages 3-4: activations into L0, interleaved launches.
            for index in range(PADDED):
                for slot in range(count):
                    self.cmd(tags[slot], "XR", addr=index)
                    self.cmd(tags[slot], "L0P")
            for index in range(PADDED):
                for slot in range(count):
                    self.cmd(tags[slot], "EXEC")
                if index == 0 and count > 1:
                    self.check_mask("busy", mask)
            self.wait_for_arrays()
            self.check_mask("ofifo", mask)
            if tap == 0:
                self.edge("REJR", tag=tile_tag(first))
            # Stage 5: OFIFO -> PMEM, then read every result back.
            for index in range(PADDED):
                for slot in range(count):
                    self.cmd(tags[slot], "PW_POP", addr=tap * PADDED + index)
            self.check_mask("ofifo", 0)
            for index in range(PADDED):
                for slot in range(count):
                    address = tap * PADDED + index
                    self.cmd(tags[slot], "PR", addr=address, gidx=tiles[slot] * TAPS * PADDED + address)
        # Stages 6-7 per pixel and tile.
        for pixel in range(PIXELS):
            for slot in range(count):
                tag, tile, address = tags[slot], tiles[slot], RESULT_BASE + pixel
                self.cmd(tag, "IDLE", aclr=1)
                for tap in range(TAPS):
                    self.cmd(tag, "PR_ACC", addr=pixel * TAPS + tap)
                    self.cmd(tag, "ACC")
                self.cmd(tag, "PW", addr=address, wsel=1)
                self.cmd(tag, "PR", addr=address, gidx=G_RAW + tile * PIXELS + pixel)
                self.cmd(tag, "IDLE", relu=1)
                self.cmd(tag, "PW", addr=address, wsel=2)
                self.cmd(tag, "PR", addr=address, gidx=G_RELU + tile * PIXELS + pixel)
        self.edge("REJR", tag=tile_tag(tiles[count - 1]))
        for slot in range(count):
            self.edge("REL", tag=tags[slot])
        self.check_mask("alloc", 0)


def build():
    """Return (words, w1_end): the 3-tile program and the index where a 2-tile run ends."""
    p = Program()
    for _ in range(3):
        p.edge("RST")
    p.edge("IDLE")
    p.check_mask("alloc", 0)
    p.run_wave(1, 0, 2)
    w1_end = len(p.words)
    p.run_wave(2, 0, 1)
    p.edge("IDLE", end=1)                      # not an edge: final checks only
    return p.words, w1_end


def encode(w):
    v = 0
    for name, lo, width in FIELDS:
        value = w.get(name, 0)
        if name == "op":
            value = OPS[value]
        elif name == "cls":
            value = CLS[value or "IDLE"]
        elif name == "mchk":
            value = MCHK[w.get("mchk")]
        if not 0 <= value < (1 << width):
            raise ValueError(f"field {name}={value} does not fit {width} bits")
        v |= value << lo
    return v


def expected(words, end):
    """Counts the board must report for a run that stops at word index `end`."""
    edges = words[:end]
    reads = [w for w in edges if w["op"] == "CMD" and w.get("cls") in ("PR", "PR_ACC")]
    return {"cycles": len(edges), "commands": sum(w["op"] == "CMD" for w in edges),
            "responses": len(reads), "checks": 8 * sum(w.get("gchk", 0) for w in edges)}


def compare_cycle(words, end, gidx):
    """(occurrences, cycle) of golden word gidx: cycle = edges completed when it is compared."""
    hits = [i for i, w in enumerate(words[:end]) if w.get("gchk") and w["gidx"] == gidx]
    return len(hits), (hits[0] + 1 if hits else None)
