"""Timing model of the 32-bit resident-input stream in broadcast_perf_tb.v.

Given a per-tile sequencer latency, replay only transaction boundaries and
completion events. This model assumes full tiles, a fixed idle gap before each
transaction and in-order collection. It does not simulate DRAM or AXI.
"""

from collections import deque
from dataclasses import dataclass
from pathlib import Path
import argparse
import csv
import json
import sys


# Durations of the unmodified schedulers (9 taps, 16 positions).
# 9 * (8 weight + 16 activation) + 2 SRAM/L0 stages + 16 drain clocks.
STREAM = 9 * (8 + 16) + 2 + 16
BUSY = {"local": STREAM, "fused": STREAM + 194}  # separate PMEM/SFU pass


@dataclass(frozen=True)
class Timing:
    cycles: int
    host_transactions: int
    host_gap_cycles: int
    host_backpressure_cycles: int
    wait_done_cycles: int


def predict(tiles: int, cores: int, gap: int, variant: str, *, period=1, offset=0) -> Timing:
    """Concentrate each full period's gaps on one command. Keep the tail uniform."""
    if tiles not in (4, 8, 64) or cores not in (1, 2, 4) or not 0 <= gap <= 16:
        raise ValueError("Outside the controller's validated parameter range")
    if not 0 <= offset < period:
        raise ValueError("Offset must identify a command within a period")
    busy = BUSY[variant]
    commands = 36 + tiles * (1 + 72 + 1 + 16 + 1)
    full = commands - commands % period
    issued = t = blocked = 0

    def issue(n, *, interlock=False):
        nonlocal issued, t, blocked
        # Count the delayed commands in [issued, issued + n). Past the
        # final full period each transaction takes the nominal gap.
        end = issued + n
        if interlock and (gap == 0 or (issued < full and issued % period != offset)):
            t += 1
            blocked += 1
        a, b = min(issued, full), min(end, full)
        groups = (b - 1 - offset) // period - (a - 1 - offset) // period
        t += n + gap * (groups * period + n - (b - a))
        issued = end

    # Allocate all cores, wait for the last allocation reset, broadcast input.
    issue(cores)
    issue(36, interlock=True)
    done = deque()
    for _ in range(cores):
        issue(72 + 1)  # weights and START
        done.append(t + busy)

    waiting = 0
    for index in range(tiles):
        # The caller waits for DONE before issuing even the first READ gap.
        delay = max(0, done.popleft() - t)
        waiting += delay
        t += delay
        issue(16)
        issue(1, interlock=True)  # pending READ response before RELEASE
        if index + cores < tiles:
            # Reuse the released slot. Both RELEASE and ALLOC pulse reset.
            issue(1, interlock=True)
            issue(72 + 1, interlock=True)
            done.append(t + busy)
    t += 1  # final registered reset
    if issued != commands or t != commands * (1 + gap) + blocked + waiting + 1:
        raise ValueError("Inconsistent transaction accounting")
    return Timing(t, commands, commands * gap, blocked, waiting)


def check(actual: dict, variant: str, cores: int, gap: int, tiles: int, **pattern):
    expected = predict(tiles, cores, gap, variant, **pattern)
    for field, value in vars(expected).items():
        if actual[field] != value:
            raise ValueError(f"{variant} c{cores} g{gap} t{tiles}: "
                             f"{field} predicted {value}, observed {actual[field]}")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--evidence", type=Path, help="Optional new sweep evidence.json to validate")
    p.add_argument("--predict", action="store_true", help="Print predicted cycle counts as CSV")
    args = p.parse_args()
    if args.predict:
        writer = csv.writer(sys.stdout, lineterminator="\n")
        writer.writerow(["gap", "cores", "pmem_predicted_cycles", "local_predicted_cycles"])
        for gap in range(17):
            for cores in (1, 2, 4):
                writer.writerow([gap, cores, predict(64, cores, gap, "fused").cycles,
                                 predict(64, cores, gap, "local").cycles])
        return
    results = Path(__file__).resolve().parent / "results"
    for name in ("local-v1", "local-gap", "local-f30"):
        data = json.loads((results / name / "summary.json").read_text(encoding="utf-8"))
        if not data["ok"] or data["policy"] != "stream" or data["input_mode"] != "resident":
            raise ValueError(f"Unexpected reference run in {name}")
        for r in data["runs"]:
            check(r["metrics"]["totals"], r["variant"], r["cores"],
                  data["args"]["host_gap"], r["channels"] // 8)
        print(f"{name}: {len(data['runs'])} archived RTL runs match")
    if args.evidence:
        runs = json.loads(args.evidence.read_text(encoding="utf-8"))["runs"]
        expected = {(g, c, v) for g in (0, 1, 2, 3, 4, 8) for c in (1, 2, 4) for v in BUSY}
        if len(runs) != len(expected) or {(r["gap"], r["cores"], r["variant"]) for r in runs} != expected:
            raise ValueError("Incomplete or duplicate sweep cases")
        for r in runs:
            check(r["counters"], r["variant"], r["cores"], r["gap"], 64)
        print(f"{len(runs)} sweep runs match all five counters")


if __name__ == "__main__":
    main()
