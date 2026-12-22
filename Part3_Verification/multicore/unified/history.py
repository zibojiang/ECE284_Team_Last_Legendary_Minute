"""Causal input features on synthetic command gaps. Evaluation is model-only."""
import argparse
import csv
import io
from pathlib import Path
from random import Random

if __package__:
    from .model import LAYERS, predict
    from .phase_study import OUTPUT
else:
    from model import LAYERS, predict
    from phase_study import OUTPUT


DEST = OUTPUT.with_name("history.csv")
# Equal representation by period, including the three exploratory boundaries.
PERIODS = (1, 64, 96, 104, 128, 160, 176, 192, 256, 384, 512, 608, 640, 768, 1024)
POLICIES = ("four", "two", "previous_mean", "previous_period", "previous_phase", "oracle")
SCENARIOS = ("repeated", "moving_phase", "shuffled")


def streams(seed):
    """Every scenario sees exactly the same multiset of (period, offset) requests."""
    rng = Random(seed)
    periods = list(PERIODS) * 4
    rng.shuffle(periods)
    stable, moving = [], []
    for p in periods:
        phases = [rng.randrange(p) for _ in range(4)]
        stable.extend((p, o) for o in phases for _ in range(8))
        moving.extend((p, o) for _ in range(8) for o in phases)
    shuffled = stable.copy()
    rng.shuffle(shuffled)
    return dict(zip(SCENARIOS, (stable, moving, shuffled)))


def observed(commands, period, offset):
    # All these traces have at least one full group and three gap clocks
    # per command on average. Peak length and its first index recover P,o.
    if not 0 <= offset < period <= commands:
        raise ValueError("Need at least one complete injection group")
    return (commands * 3, commands, 3 * period, offset)


def within(a, b):
    return 100 * a <= 105 * b


def choose(layer, previous, conservative):
    """Only completed-request statistics enter the three history policies."""
    if previous is None:
        return 4, 4, 4
    idle, count, peak, first = previous
    gap = idle // count
    p = peak // gap

    def replay(period, offset):
        a, b = (predict(layer, n, gap, period, offset)["cycles"] for n in (2, 4))
        return 2 if within(a, b) else 4

    return replay(1, 0), (2 if conservative[layer.name, p] else 4), replay(p, first)


def evaluate(layer, requests, conservative):
    previous = None
    # Decision counts, budget misses, excess four-core decisions and reserved core cycles.
    totals = {key: [0, 0, 0, 0] for key in POLICIES}
    for p, o in requests:
        decisions = choose(layer, previous, conservative)
        a, b = (predict(layer, n, 3, p, o)["cycles"] for n in (2, 4))
        target = 2 if within(a, b) else 4
        for name, n in zip(POLICIES, (4, 2, *decisions, target)):
            stats = totals[name]
            stats[0] += n == 2
            stats[1] += n == 2 and target == 4
            stats[2] += n == 4 and target == 2
            stats[3] += n * (a if n == 2 else b)
        previous = observed(layer.commands(layer.tiles), p, o)
    return totals


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    with OUTPUT.open(encoding="ascii") as f:
        conservative = {(r["layer"], int(r["period"])): int(r["two_ok_at_5pct"]) == int(r["period"])
                        for r in csv.DictReader(f)}
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(["scenario", "layer", "policy", "requests", "two_selected", "misses",
                     "unneeded_four", "reserved_core_cycles", "miss_pct", "reserved_vs_four_pct"])
    for scenario, requests in streams(284).items():
        for layer in LAYERS:
            totals = evaluate(layer, requests, conservative)
            for name, stats in totals.items():
                writer.writerow([scenario, layer.name, name, len(requests), *stats,
                                 f"{100*stats[1]/len(requests):.4f}",
                                 f"{100*stats[3]/totals['four'][3]:.4f}"])
    content = buf.getvalue().encode("ascii")
    if args.verify:
        if content != DEST.read_bytes():
            raise ValueError("History experiment changed")
    else:
        with DEST.open("xb") as f:
            f.write(content)
    print(f"Checked {len(requests)} requests per shape and order")


if __name__ == "__main__":
    main()
