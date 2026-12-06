#!/usr/bin/env python3
"""Plot matched direct-command and autonomous-controller measurements."""

import argparse
import json
from pathlib import Path
import statistics


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("summary", type=Path)
    parser.add_argument("--baseline", type=Path, default=Path(__file__).resolve().parent / "results/benchmark-20261205/summary.json")
    args = parser.parse_args()
    new = json.loads(args.summary.read_text(encoding="utf-8"))
    old = json.loads(args.baseline.read_text(encoding="utf-8"))
    if not new.get("ok") or not old.get("ok") or new.get("mode") != "performance":
        parser.error("Both measurements must pass; validation/stall runs are not performance results")
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        parser.error("Optional plotting requires matplotlib")

    cout = 32
    cores = sorted(new["requested"]["cores"])
    selected = []
    for summary in (old, new):
        by_core = {}
        for run in summary["runs"]:
            if run["output_channels"] == cout and run["seed"] in new["requested"]["seeds"]:
                by_core.setdefault(run["metrics"]["totals"]["cores"], []).append(run)
        if set(cores) - set(by_core):
            parser.error("Missing matched Cout=32 measurement")
        selected.append([by_core[c] for c in cores])
    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 10,
                         "axes.spines.top": False, "axes.spines.right": False, "svg.fonttype": "none"})
    fig, axes = plt.subplots(2, 2, figsize=(11.8, 8.0))
    labels = ["Direct host commands", "Per-core RTL sequencers"]
    colors = ["#916744", "#176b87"]
    for groups, label, color in zip(selected, labels, colors):
        cycles = [statistics.mean(r["metrics"]["totals"]["cycles"] for r in rows) for rows in groups]
        speedup = [statistics.mean(r["derived"]["speedup"] for r in rows) for rows in groups]
        efficiency = [100 * statistics.mean(r["derived"]["parallel_efficiency"] for r in rows) for rows in groups]
        for ax, values in zip((axes[0, 0], axes[0, 1], axes[1, 0]), (cycles, speedup, efficiency)):
            ax.plot(cores, values, "o-", color=color, linewidth=1.8, label=label)
        for x, y in zip(cores, cycles):
            offset = 10 if label == labels[0] else -17
            axes[0, 0].annotate(f"{y:,.0f}", (x, y), xytext=(0, offset), textcoords="offset points", ha="center", color=color, fontsize=9)
    axes[0, 1].plot(cores, cores, "--", color="0.65", label="Ideal: speedup = core count")
    for ax, title, ylabel in ((axes[0, 0], "Same-workload execution", "Total RTL cycles"),
                              (axes[0, 1], "Scaling within each architecture", "Speedup over its own one-core run"),
                              (axes[1, 0], "Parallel efficiency", "Speedup / core count (%)")):
        ax.set_title(title, loc="left", fontsize=11, fontweight="bold")
        ax.set_xticks(cores)
        ax.set_xlabel("Number of 8x8 cores")
        ax.set_ylabel(ylabel)
        ax.grid(axis="y", alpha=0.2)
        ax.legend(frameon=False, fontsize=8)
    axes[0, 0].set_ylim(0, 10500)
    axes[0, 1].set_ylim(0, max(cores) * 1.1)
    axes[1, 0].set_ylim(0, 110)
    # Host transactions have different semantics: START expands into many
    # local instructions. This panel measures external supply work, not MACs.
    old_row = selected[0][0][0]["metrics"]["totals"]
    new_row = selected[1][0][0]["metrics"]["totals"]
    traffic = [old_row["commands"] + old_row["alloc_commands"] + old_row["release_commands"], new_row["host_transactions"]]
    ax = axes[1, 1]
    ax.bar([0, 1], traffic, color=colors, width=0.5)
    for x, y in enumerate(traffic):
        ax.text(x, y + 180, f"{y:,}", ha="center", fontsize=11)
    ax.set_xticks([0, 1], ["Direct commands", "Local sequencers"])
    ax.set_xlabel("Command-supply architecture")
    ax.set_ylabel("Accepted host transactions per task")
    ax.set_title("External command-supply work", loc="left", fontsize=11, fontweight="bold")
    ax.set_ylim(0, max(traffic) * 1.22)
    ax.grid(axis="y", alpha=0.2)
    ax.text(0.98, 0.72, "START expands control inside RTL;\narithmetic work is unchanged.", transform=ax.transAxes, ha="right", fontsize=9)
    fig.suptitle("Removing the shared microinstruction-supply bottleneck", fontsize=14, y=0.985)
    fig.text(0.02, 0.015,
             f"Source: {args.summary.parent.name} vs {args.baseline.parent.name}; mean over identical seeds.\n"
             "Cout=32, Cin=8, output 4x4, kernel 3x3. Includes loads, final reads and lifecycle; RTL cycles, not board latency.",
             fontsize=8, color="0.35")
    fig.tight_layout(rect=(0, 0.065, 1, 0.95))
    for ext in ("png", "svg"):
        path = args.summary.parent / f"comparison.{ext}"
        fig.savefig(path, dpi=180)
        print(path)
    plt.close(fig)


if __name__ == "__main__":
    main()
