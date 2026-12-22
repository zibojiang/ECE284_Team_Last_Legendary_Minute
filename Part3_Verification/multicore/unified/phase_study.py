"""Exploratory sensitivity of the two-vs-four-core decision to gap placement."""
import argparse
import csv
import io
from pathlib import Path

if __package__:
    from .model import LAYERS, predict
else:
    from model import LAYERS, predict


OUTPUT = Path(__file__).resolve().parents[1] / "results/unified-phase/sweep.csv"
BUDGETS = (1, 2, 5, 10, 15, 20)
# Dense coverage of shorter periods plus a coarser sweep through the
# 539-command FFN2 block. Every offset within a chosen period is evaluated.
PERIODS = (*range(1, 257), *range(288, 1025, 32), 539)


def summarize(layer, period):
    points = []
    feasible = [0] * len(BUDGETS)
    for offset in range(period):
        a, b = [predict(layer, n, 3, period, offset)["cycles"] for n in (2, 4)]
        points.append((100 * (a - b) / b, offset))
        for i, budget in enumerate(BUDGETS):
            feasible[i] += 100 * a <= (100 + budget) * b
    lo, first = min(points)
    hi, last = max(points)
    return [layer.name, period, layer.payload + 19, first, f"{lo:.6f}", last, f"{hi:.6f}",
            *feasible]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(["layer", "period", "commands_per_tile", "min_offset", "min_cost_pct",
                     "max_offset", "max_cost_pct", *(f"two_ok_at_{b}pct" for b in BUDGETS)])
    for layer in LAYERS:
        rows = [summarize(layer, p) for p in sorted(PERIODS)]
        writer.writerows(rows)
        column = 7 + BUDGETS.index(5)
        print(layer.name, "periods straddling 5%:", [r[1] for r in rows if 0 < r[column] < r[1]],
              "always meet:", sum(r[column] == r[1] for r in rows),
              "always miss:", sum(r[column] == 0 for r in rows), flush=True)
    print(f"{len(PERIODS)} periods, {sum(PERIODS)} settings per shape, model only")
    content = buf.getvalue().encode("ascii")
    if args.verify:
        if content != OUTPUT.read_bytes():
            raise ValueError(f"Sweep changed: {OUTPUT}")
    else:
        OUTPUT.parent.mkdir(parents=True, exist_ok=True)
        with OUTPUT.open("xb") as target:
            target.write(content)


if __name__ == "__main__":
    main()
