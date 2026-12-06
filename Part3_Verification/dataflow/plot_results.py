#!/usr/bin/env python3
"""Plot measured single-array latency and mutually exclusive stage costs."""

import argparse
import json
from pathlib import Path
import statistics


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("summary", type=Path)
    args = parser.parse_args()
    summary = json.loads(args.summary.read_text(encoding="utf-8"))
    if not summary.get("ok"):
        parser.error("Requires a complete passing measurement")
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    variants = ("ws", "os_inplace", "os_tapwise")
    labels = ["WS", "OS in-place", "OS tap-wise"]
    selected = [[r for r in summary["runs"] if r["variant"] == v and r["output_channels"] == 32] for v in variants]
    if not all(selected):
        parser.error("Requires matched Cout=32 cases")
    cycles = [statistics.mean(r["metrics"]["totals"]["cycles"] for r in group) for group in selected]
    speedups = [statistics.mean(r["derived"]["speedup_vs_ws"] for r in group) for group in selected]
    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 10, "svg.fonttype": "none",
                         "axes.spines.top": False, "axes.spines.right": False})
    fig, axes = plt.subplots(1, 2, figsize=(12, 6.2))
    colors = ["#39668f", "#1f8a70", "#c16b35"]
    axes[0].bar(labels, cycles, color=colors, width=0.55)
    for i, (cycle, speedup) in enumerate(zip(cycles, speedups)):
        axes[0].text(i, cycle + 100, f"{cycle:,.0f} cycles\n{speedup:.3f}x vs WS", ha="center", fontsize=10)
    axes[0].set_title("Complete core-interface latency", loc="left", fontweight="bold")
    axes[0].set_ylabel("RTL clock cycles")
    axes[0].set_ylim(0, max(cycles) * 1.22)
    axes[0].grid(axis="y", alpha=0.18)

    groups = [
        ("XMEM input / weight writes", ["input_load", "weight_load"], "#adc6dc"),
        ("Operand preparation", ["weight_prepare", "activation_prepare"], "#487ca5"),
        ("Execute issue", ["execute"], "#7bbdae"),
        ("Pipeline drain / OS unload", ["drain"], "#df9b55"),
        ("OFIFO to PMEM writes", ["partial_writeback"], "#d07041"),
        ("SFU tap accumulation", ["sfu"], "#a9606d"),
        ("ReLU / final read / boundary", ["relu", "output_readback", "lifecycle"], "#afacc0"),
    ]
    bottoms = [0, 0, 0]
    for label, members, color in groups:
        values = [statistics.mean(sum(p["cycles"] for p in r["metrics"]["phases"] if p["name"] in members)
                                  for r in selected[i]) for i in range(3)]
        axes[1].bar(labels, values, bottom=bottoms, label=label, color=color, width=0.55)
        bottoms = [a + b for a, b in zip(bottoms, values)]
    assert bottoms == cycles
    axes[1].set_title("Where the cycles go", loc="left", fontweight="bold")
    axes[1].set_ylabel("Mutually exclusive stage cycles")
    axes[1].grid(axis="y", alpha=0.18)
    axes[1].legend(frameon=False, fontsize=8, loc="upper left", bbox_to_anchor=(1.01, 1))
    fig.suptitle("One 8x8 array: WS vs two OS schedules", fontsize=14)
    fig.text(0.02, 0.025,
             "Cin=8, Cout=32, output 4x4, kernel 3x3, W4A4 / signed 32-bit psums; FIFO depth=16.\n"
             "Same dense MAC count. Includes all packed-data writes and final reads; excludes CPU packing and physical frequency effects.",
             fontsize=8, color="0.35")
    fig.tight_layout(rect=(0, 0.09, 1, 0.95))
    for ext in ("png", "svg"):
        out = args.summary.parent / ("comparison." + ext)
        fig.savefig(out, dpi=180)
        print(out)
    plt.close(fig)


if __name__ == "__main__":
    main()
