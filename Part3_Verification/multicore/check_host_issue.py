"""Validate both small result packages offline. Optionally draw a paper figure."""

import argparse
import csv
import hashlib
import json
from pathlib import Path

import host_issue_model as model

HERE = Path(__file__).resolve().parent
GAPS = (0, 1, 2, 3, 4, 8)
PATTERNS = ((1, 0), (64, 32), (128, 0), (128, 64), (128, 127))


def require(ok, detail):
    if not ok:
        raise ValueError(detail)


def package(folder, filename, digest):
    data = json.loads((folder / "evidence.json").read_text(encoding="utf-8"))
    table = folder / filename
    require(hashlib.sha256(table.read_bytes()).hexdigest() == data[digest], table)
    with table.open(encoding="utf-8", newline="") as stream:
        return data, list(csv.DictReader(stream))


def inspect(r, fixture, n, cores, gap, variant, period=1, offset=0):
    tiles = n // 8
    tag = (n, cores, gap, variant, period, offset)
    t = r["counters"]
    require((t["cores"], t["tiles"], t["host_gap"], t["host_policy"], t["input_mode"])
            == (cores, tiles, gap, 1, 2), tag)
    require(t["execute_commands"] == 144 * tiles and t["weight_writes"] == 72 * tiles, tag)
    model.check(t, variant, cores, gap, tiles, period=period, offset=offset)
    for stage in ("raw", "relu"):
        s = r["checks"][stage]
        require(s["lanes"] == n * 16 and s["mismatches"] == 0, tag)
        require(s["reordered_sha256"] == s["expected_sha256"] ==
                fixture[stage + ".hex"]["sha256"], tag)
    return t["cycles"]


def verify(sweep, mixed):
    first, pairs = package(sweep, "pairs.csv", "pairs_sha256")
    second, patterns = package(mixed, "patterns.csv", "csv_sha256")
    require(first["fixture"] == second["fixture"]["512"], "different VGG16 fixtures")
    for name, item in first["fixture"].items():
        path = HERE / "vectors" / "features30_sample0" / name
        require(hashlib.sha256(path.read_bytes()).hexdigest() == item["sha256"], name)
    require(len(first["runs"]) == 36 and len(pairs) == 18, "incomplete gap sweep")
    require(len(second["runs"]) == len(patterns) == 20, "incomplete pattern sweep")
    by_gap = {}
    for r in first["runs"]:
        key = (r["cores"], r["gap"], r["variant"])
        by_gap[key] = inspect(r, first["fixture"], 512, *key)
    gain = {}
    for row in pairs:
        c, g = int(row["cores"]), int(row["gap"])
        a, b = by_gap[c, g, "fused"], by_gap[c, g, "local"]
        require((a, b) == (int(row["pmem_cycles"]), int(row["local_cycles"])), row)
        require(int(row["mismatches"]) == 0 and int(row["transactions"]) == 5860 and
                int(row["issue_floor"]) == 5860 * (1 + g), row)
        require(round(a / b, 6) == float(row["pmem_over_local"]) and
                round(by_gap[1, g, "local"] / b, 6) == float(row["local_vs_one_core"]), row)
        gain[c, g] = a / b
    require(set(gain) == {(c, g) for c in (1, 2, 4) for g in GAPS}, "missing or duplicate pairs")
    clocks = {}
    for r, line in zip(second["runs"], patterns):
        row = r["row"]
        require({k: int(v) for k, v in line.items()} == row, line)
        n, c, p, o = (row[k] for k in ("channels", "cores", "period", "offset"))
        cycles = inspect(r, second["fixture"][str(n)], n, c, 3, "local", p, o)
        require(cycles == row["rtl_cycles"] == row["model_cycles"], row)
        for field, counter in [("injected_idle", "host_gap_cycles"), ("wait_done", "wait_done_cycles"),
                               ("backpressure", "host_backpressure_cycles")]:
            require(row[field] == r["counters"][counter], field)
        if n == 512 and p == 1:
            require(cycles == by_gap[c, 3, "local"], "uniform re-run mismatch")
        clocks[n, c, p, o] = cycles
    require(set(clocks) == {(n, c, p, o) for n in (64, 512) for c in (2, 4)
                            for p, o in PATTERNS}, "missing or duplicate pattern runs")
    delta = {n: [100 * (clocks[n, 2, p, o] / clocks[n, 4, p, o] - 1)
                 for p, o in PATTERNS] for n in (64, 512)}
    print("PASS 56 simulations, paired checks, fixture digests, timing model and uniform replays")
    return gain, delta


def plot(output, gain, delta):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.ticker import PercentFormatter, StrMethodFormatter

    plt.rcParams.update({"font.size": 9, "axes.spines.top": False, "axes.spines.right": False,
                         "svg.fonttype": "none", "svg.hashsalt": "host-issue"})
    fig, (a, b) = plt.subplots(1, 2, figsize=(9.0, 3.55), layout="constrained")
    colors = ["#29508a", "#b24916", "#147563"]
    for ax in (a, b):
        ax.set_axisbelow(True)
        ax.grid(axis="y", color="#dbe2e8", lw=.6)
        ax.tick_params(length=3)
    for c, marker, color in zip((1, 2, 4), ("o", "s", "^"), colors):
        a.plot(GAPS, [gain[c, g] for g in GAPS], marker=marker, markersize=5,
               color=color, label="1 core" if c == 1 else f"{c} cores")
    a.set(xticks=GAPS, xlabel="Idle cycles before each host command",
          ylabel="PMEM cycles / local accumulation cycles", ylim=(.94, 1.67))
    a.yaxis.set_major_formatter(StrMethodFormatter("{x:.1f}×"))
    a.set_title("(a)  Local accumulation on VGG16 features.30", loc="left", fontsize=10, pad=12)
    a.legend(frameon=False, loc="upper right")
    a.axhline(1, ls="--", lw=.9, color="#56606a")
    for n, shift, marker, color, label in [(64, -.09, "o", colors[0], "Synthetic, 64 channels"),
                                           (512, .09, "s", colors[1], "VGG16, 512 channels")]:
        x = [i + shift for i in range(5)]
        b.vlines(x, 0, delta[n], lw=1.6, color=color)
        b.plot(x, delta[n], ls="none", marker=marker, ms=6, color=color, label=label)
    b.set(xlim=(-.5, 4.5), ylim=(0, 18), xticks=range(5), yticks=(0, 5, 10, 15),
          xticklabels=("Uniform", "64 / 32", "128 / 0", "128 / 64", "128 / 127"),
          xlabel="Stall period / offset in host commands", ylabel="Extra cycles with 2 cores vs. 4")
    b.axhline(5, ls="--", lw=1, color="#56606a")
    b.text(-.42, 5.45, "Example tolerance", color="#465461", fontsize=8)
    b.yaxis.set_major_formatter(PercentFormatter(decimals=0))
    b.set_title("(b)  Same injected idle budget per workload", loc="left", fontsize=10, pad=12)
    b.legend(loc="upper center", ncol=2, frameon=False, columnspacing=.65, handletextpad=.25,
             fontsize=8)
    output.mkdir(exist_ok=True, parents=True)
    fig.savefig(output / "host-issue.png", dpi=200)
    fig.savefig(output / "host-issue.svg", metadata={"Date": None})
    plt.close(fig)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sweep", type=Path, default=HERE / "results/issue-f30")
    parser.add_argument("--mixed", type=Path, default=HERE / "results/issue-mixed")
    parser.add_argument("--plot", type=Path, help="Optional figure output folder (requires matplotlib)")
    args = parser.parse_args()
    values = verify(args.sweep, args.mixed)
    if args.plot:
        plot(args.plot, *values)
