"""Recheck all published unified runs before summarizing or plotting them."""
import argparse
from pathlib import Path

if __package__:
    from .collect import inspect, run
    from .model import LAYERS
else:
    from collect import inspect, run
    from model import LAYERS


def summary():
    data = {}
    jobs = lanes = 0
    for tag in ("unified-v1", "unified-long", "unified-edge", "unified-clock"):
        for row in inspect(tag, True):
            if row["case"] == "switch":
                continue
            jobs += 1
            lanes += 8 * (row["raw"] + row["host"])
            trace = row["case"].split("-")[0]
            pair = data.setdefault((trace, row["layer"]), {})
            if row["cores"] in pair:
                raise ValueError("Duplicate measurement")
            pair[row["cores"]] = row["cycles"]
    expected = {(trace, layer.name) for trace in run.TRACES for layer in LAYERS}
    expected.update((trace, LAYERS[mode].name) for trace, (mode, _, _) in run.EDGE.items())
    expected.update((trace, "ffn2") for trace in run.CLOCK)
    if set(data) != expected or any(set(pair) != {2, 4} for pair in data.values()):
        raise ValueError("Incomplete two-vs-four comparison")
    print(f"Full operators only: {jobs} jobs, {lanes} lane checks across both output paths")
    costs = {}
    for key, pair in sorted(data.items()):
        costs[key] = 100 * (pair[2] - pair[4]) / pair[4]
        print(f"{key[1]:5} {key[0]:10} {pair[2]:6} {pair[4]:6} {costs[key]:7.3f}%")
    return costs


def plot(costs, output):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.ticker import PercentFormatter

    plt.rcParams.update({"font.size": 10, "axes.spines.top": False, "axes.spines.right": False,
                         "axes.spines.left": False, "axes.spines.bottom": False,
                         "svg.fonttype": "none", "svg.hashsalt": "unified-issue",
                         "text.color": "#152f44", "xtick.color": "#29485a", "ytick.color": "#29485a"})
    fig, (a, b) = plt.subplots(1, 2, figsize=(12.2, 4.9), gridspec_kw={"width_ratios": [1.13, 1]})
    fig.subplots_adjust(left=.06, right=.969, top=.72, bottom=.19, wspace=.35)
    fig.text(.035, .91, "Latency cost of using two of four cores", fontsize=16, weight="bold")
    fig.text(.035, .845, "RTL simulation    /    100 × (two-core cycles ÷ four-core cycles − 1)    /    Lower is better",
             fontsize=10, color="#456175")
    a.set_title("a    Equal total idle cycles per operator", loc="left", fontsize=11, pad=12, weight="bold")
    b.set_title("b    Moving the stall within a period", loc="left", fontsize=11, pad=12, weight="bold")
    colors = ("#62819c", "#007e76", "#25416a")
    labels = ("Uniform", "P = 128", "P = 1,024")
    for i, key in enumerate(("uniform", "burst", "long")):
        x = [j + (i-1)*.27 for j in range(3)]
        bars = a.bar(x, [costs[key, l.name] for l in LAYERS], width=.24, color=colors[i], label=labels[i])
        a.bar_label(bars, fmt="%.2f", fontsize=8.5, padding=3)
    a.set_xticks(range(3), ["Conv", "FFN1", "FFN2"])
    a.set_ylim(0, 22)
    a.set_yticks(range(0, 21, 5))
    a.yaxis.set_major_formatter(PercentFormatter(100))
    a.set_axisbelow(True)
    a.grid(axis="y", color="#dbe6eb")
    a.axhline(5, color="#b0572d", ls=(0, (3, 3)), lw=1.3)
    a.legend(frameon=False, ncol=3, loc="upper center", bbox_to_anchor=(.5, -.1), fontsize=9)
    comparisons = [("conv", "phase7", "phase103"), ("ffn1", "ffn1low", "ffn1high"),
                   ("ffn2", "ffn2low", "ffn2high"), ("ffn2", "clock112", "clock45")]
    for y, (layer, low, high) in enumerate(comparisons):
        l, h = costs[low, layer], costs[high, layer]
        b.plot([l, h], [y, y], color="#92a9b4", lw=2.2, zorder=2)
        for x, direction, color in [(l, -1, "#007e76"), (h, 1, "#b0572d")]:
            b.scatter(x, y, s=58, color=color, zorder=3, edgecolor="white", lw=.8)
            b.annotate(f"{x:.2f}", (x, y), xytext=(direction * 8, 0), textcoords="offset points",
                       ha="right" if direction < 0 else "left", va="center", fontsize=9.2)
    b.axhline(2.5, color="#b7c9d3", lw=.9)
    b.axvline(5, color="#b0572d", ls=(0, (3, 3)), lw=1.3)
    b.set_xlim(-.9, 7.3)
    b.set_ylim(3.5, -.55)
    b.set_yticks(range(4), ["Conv   P = 104", "FFN1   P = 176", "FFN2   P = 608", "FFN2   W = 608"])
    b.set_xticks([0, 2, 4, 5, 6])
    b.xaxis.set_major_formatter(PercentFormatter(100, decimals=0))
    b.grid(axis="x", color="#dbe6eb")
    for ax in (a, b):
        ax.tick_params(length=0, pad=6)
    b.text(0, -.21, "P in commands     W in clock cycles     Dashed line at 5%", transform=b.transAxes,
           fontsize=9, color="#456175")
    output.mkdir(parents=True, exist_ok=True)
    for fmt in ("png", "svg"):
        fig.savefig(output / f"unified.{fmt}", dpi=165, metadata={"Date": None} if fmt == "svg" else {})
    plt.close(fig)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plot", type=Path)
    args = parser.parse_args()
    costs = summary()
    if args.plot:
        plot(costs, args.plot)
