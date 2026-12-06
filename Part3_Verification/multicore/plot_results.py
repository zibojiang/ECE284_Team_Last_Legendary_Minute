#!/usr/bin/env python3
"""Plot a successful run_perf.py summary. Optional dependency: matplotlib."""

import argparse
import json
from pathlib import Path
import statistics


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("summary", type=Path)
    parser.add_argument("--output-dir", type=Path)
    args = parser.parse_args()
    summary = json.loads(args.summary.read_text(encoding="utf-8"))
    if not summary.get("ok") or not summary.get("runs"):
        parser.error("Only complete, successful benchmark results can be plotted")
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        parser.error("Plotting requires matplotlib; the benchmark itself uses only the Python standard library")

    output = args.output_dir or args.summary.parent
    output.mkdir(parents=True, exist_ok=True)
    groups = {}
    for run in summary["runs"]:
        if not run["ok"]:
            parser.error("A run failed")
        key = (run["output_channels"], run["metrics"]["totals"]["cores"])
        groups.setdefault(key, []).append(run)
    channels = sorted({key[0] for key in groups})
    cores = sorted({key[1] for key in groups})
    if any((channel, core) not in groups for channel in channels for core in cores):
        parser.error("Plot requires the same core counts for all workloads")

    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 10,
                         "axes.spines.top": False, "axes.spines.right": False,
                         "svg.fonttype": "none"})
    fig, axes = plt.subplots(2, 2, figsize=(11.6, 7.8))
    colors = ["#176b87", "#bd6a28"]
    for channel, color in zip(channels, colors):
        selected = [groups[channel, core] for core in cores]
        values = [statistics.mean(r["metrics"]["totals"]["cycles"] for r in rows) for rows in selected]
        speedup = [statistics.mean(r["derived"]["speedup"] for r in rows) for rows in selected]
        efficiency = [100 * statistics.mean(r["derived"]["parallel_efficiency"] for r in rows) for rows in selected]
        issue = [100 * statistics.mean(r["derived"]["command_issue_fraction"] for r in rows) for rows in selected]
        label = f"Cout={channel}"
        for ax, y in zip(axes.flat, (values, speedup, efficiency, issue)):
            ax.plot(cores, y, marker="o", markersize=6, color=color, label=label, linewidth=1.7)
        for x, y in zip(cores, values):
            axes[0, 0].annotate(f"{y:,.0f}", (x, y), xytext=(0, 8), textcoords="offset points",
                                ha="center", fontsize=9, color=color)
    axes[0, 1].plot(cores, cores, "--", color="0.6", label="Ideal: speedup = core count")
    properties = [
        ("Interface-inclusive convolution cycles", "Total RTL cycles"),
        ("Speedup relative to one core", "Speedup (times)"),
        ("Parallel efficiency", "Speedup / core count (%)"),
        ("Shared command-port occupancy", "Accepted commands / total cycles (%)"),
    ]
    for ax, (title, ylabel) in zip(axes.flat, properties):
        ax.set_title(title, loc="left", fontsize=11, fontweight="bold")
        ax.set_xlabel("Number of 8x8 cores")
        ax.set_ylabel(ylabel)
        ax.set_xticks(cores)
        ax.grid(axis="y", alpha=0.2)
        ax.legend(frameon=False, fontsize=8)
    axes[0, 0].set_ylim(0, axes[0, 0].get_ylim()[1] * 1.10)
    axes[0, 1].set_ylim(0, max(cores) * 1.1)
    axes[1, 0].set_ylim(0, 110)
    axes[1, 1].set_ylim(0, 110)
    fig.suptitle("Multicore scaling under the existing single-command interface", fontsize=14, y=0.985)
    seeds = ", ".join(str(s) for s in summary["requested"]["seeds"])
    fig.text(0.02, 0.015,
             f"Source: {args.summary.parent.name}/summary.json; seeds {seeds} (arithmetic mean).\n"
             "Cin=8, 4x4 output, 3x3 kernel, padding=1, W4A4. RTL simulation only; includes load/readback/lifecycle.",
             fontsize=8, color="0.35")
    fig.tight_layout(rect=(0, 0.065, 1, 0.95))
    for extension in ("png", "svg"):
        path = output / f"scaling.{extension}"
        fig.savefig(path, dpi=180)
        print(path)
    plt.close(fig)


if __name__ == "__main__":
    main()
