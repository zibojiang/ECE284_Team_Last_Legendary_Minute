#!/usr/bin/env python3
"""Plot the fused-schedule measurement against both archived architectures.

Reads only passing performance summaries. The two archives are the files the
fused run itself was compared with (path and SHA-256 are taken from it).
Optional: needs matplotlib.
"""

import argparse
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
# Validated light-surface palette (first three categorical slots pass the
# all-pairs colour-vision checks); one hue per architecture in every panel.
DIRECT, STAGED, FUSED, FUSED_LIGHT = "#00b894", "#f47230", "#257de0", "#84b9f3"
INK, MUTED, GRID, AXIS, SURFACE = "#191919", "#666666", "#e7e7e7", "#c2c2c2", "#ffffff"
NAMES = ("Direct host commands", "Staged per-core sequencers", "Fused per-core sequencers")


def load(path: Path) -> dict:
    summary = json.loads(path.read_text(encoding="utf-8"))
    if not summary.get("ok") or summary.get("mode", "performance") != "performance":
        raise SystemExit(f"{path} is not a passing performance measurement")
    return summary


def cycles(summary: dict, channels: int) -> dict:
    """Cycles by core count; every seed must agree because schedules are data independent."""
    table = {}
    for run in summary["runs"]:
        if run["output_channels"] == channels:
            totals = run["metrics"]["totals"]
            if table.setdefault(totals["cores"], totals["cycles"]) != totals["cycles"]:
                raise SystemExit("Seeds disagree on a cycle count")
    if sorted(table) != [1, 2, 4]:
        raise SystemExit(f"Missing 1/2/4-core runs for Cout={channels}")
    return table


def per_tile(summary: dict) -> dict:
    pinned = summary["pinned_per_tile"]
    phases = pinned["phase_cycles"]
    one_core = cycles(summary, 32)[1] // 4
    return {"host": one_core - pinned["busy_cycles"], "sfu": phases["phase_sfu"],
            "stream": pinned["busy_cycles"] - phases["phase_sfu"], "total": one_core}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("summary", type=Path, help="fused sequencer, wave barrier")
    parser.add_argument("--stream", type=Path, required=True, help="fused sequencer, streaming host order")
    parser.add_argument("--staged-harness", type=Path, required=True, help="staged sequencer measured by run_fused.py")
    parser.add_argument("--output-dir", type=Path)
    args = parser.parse_args()
    new, stream, reference = load(args.summary), load(args.stream), load(args.staged_harness)
    wanted = (("fused", "barrier", new), ("fused", "stream", stream), ("staged", "barrier", reference))
    if any(s.get("sequencer") != name or s.get("host_policy") != policy for name, policy, s in wanted):
        parser.error("Summaries are not the fused barrier, fused stream and staged barrier measurements")
    archives = {}
    for name in ("legacy", "staged"):
        record = new["comparison"][name]
        path = ROOT / record["path"]
        if hashlib.sha256(path.read_bytes()).hexdigest() != record["sha256"]:
            parser.error(f"{record['path']} changed since the fused measurement")
        archives[name] = load(path)
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib.lines import Line2D
        from matplotlib.patches import Patch, PathPatch
        from matplotlib.path import Path as Outline
    except ImportError:
        parser.error("Optional plotting requires matplotlib")

    cores = [1, 2, 4]
    series = [cycles(archives["legacy"], 32), cycles(archives["staged"], 32), cycles(new, 32)]
    if cycles(reference, 32) != series[1]:
        parser.error("Staged harness run does not reproduce the staged archive")
    baseline = {channels: cycles(archives["legacy"], channels)[1] for channels in (32, 64)}
    colors = [DIRECT, STAGED, FUSED]

    plt.rcParams.update({"font.family": ["Segoe UI", "Arial", "DejaVu Sans"], "font.size": 9,
                         "svg.fonttype": "none", "axes.edgecolor": AXIS, "axes.linewidth": 0.75,
                         "axes.labelcolor": MUTED, "xtick.color": MUTED, "ytick.color": MUTED,
                         "text.color": INK, "figure.facecolor": SURFACE, "axes.facecolor": SURFACE})
    fig, axes = plt.subplots(2, 2, figsize=(11.6, 8.2))
    fig.subplots_adjust(left=0.075, right=0.955, top=0.845, bottom=0.115, wspace=0.27, hspace=0.50)
    (ax_cycles, ax_speed), (ax_tile, ax_host) = axes
    for ax in axes.flat:
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
        ax.tick_params(length=0, labelsize=8.5)
        ax.set_axisbelow(True)

    def points(ax):
        """Display pixels per data unit (x, y) and per typographic point."""
        fig.canvas.draw()
        (x0, y0), (x1, y1) = ax.transData.transform([(0, 0), (1, 1)])
        return abs(x1 - x0), abs(y1 - y0), fig.dpi / 72.0

    def bar(ax, start, thickness, length, color, horizontal=False, radius=3.0):
        """Bar square at the baseline with a rounded data end; sizes in points where noted."""
        px_x, px_y, px_pt = points(ax)
        along, across = (px_x, px_y) if horizontal else (px_y, px_x)
        r_along = min(radius * px_pt / along, length)
        r_across = min(radius * px_pt / across, thickness / 2)
        a0, a1 = start, start + thickness
        shape = [(a0, 0), (a0, length - r_along), (a0, length), (a0 + r_across, length),
                 (a1 - r_across, length), (a1, length), (a1, length - r_along), (a1, 0), (a0, 0)]
        codes = [Outline.MOVETO, Outline.LINETO, Outline.CURVE3, Outline.CURVE3, Outline.LINETO,
                 Outline.CURVE3, Outline.CURVE3, Outline.LINETO, Outline.CLOSEPOLY]
        if horizontal:
            shape = [(value, position) for position, value in shape]
        ax.add_patch(PathPatch(Outline(shape, codes), facecolor=color, edgecolor="none", zorder=3))

    def title(ax, text, note):
        ax.set_title(text, loc="left", fontsize=10.5, fontweight="bold", color=INK, pad=20)
        ax.text(0, 1.035, note, transform=ax.transAxes, fontsize=8.5, color=MUTED, va="bottom")

    # (a) Total cycles: three architectures at each core count.
    ax = ax_cycles
    ax.set_xlim(-0.5, 2.5)
    ax.set_ylim(0, 10000)
    ax.set_xticks(range(3), [f"{c} core" if c == 1 else f"{c} cores" for c in cores])
    ax.set_yticks(range(0, 10001, 2000), ["0", "2K", "4K", "6K", "8K", "10K"])
    ax.grid(axis="y", color=GRID, linewidth=0.75)
    ax.set_ylabel("Total RTL cycles")
    title(ax, "Same workload, total cycles", "32 output channels; loads, compute and final reads all timed")
    px_x, _, px_pt = points(ax)
    width, gap = 17 * px_pt / px_x, 1.5 * px_pt / px_x
    for group in range(3):
        left = group - (3 * width + 2 * gap) / 2
        for index, (table, color) in enumerate(zip(series, colors)):
            value = table[cores[group]]
            bar(ax, left + index * (width + gap), width, value, color)
            if index == 2 or (index == 0 and group == 0):
                ax.annotate(f"{value:,}", (left + index * (width + gap) + width / 2, value), xytext=(0, 3),
                            textcoords="offset points", ha="center", va="bottom", fontsize=8.5, color=INK)

    # (b) Speedup over the original one-core run.
    ax = ax_speed
    ax.set_xlim(-0.25, 2.62)
    ax.set_ylim(0, 12)
    ax.set_xticks(range(3), [str(c) for c in cores])
    ax.set_yticks(range(0, 13, 2), [f"{v}×" for v in range(0, 13, 2)])
    ax.grid(axis="y", color=GRID, linewidth=0.75)
    ax.set_xlabel("Number of 8×8 cores")
    ax.set_ylabel("Speedup")
    title(ax, "Speedup over the original one-core run", f"Reference: {baseline[32]:,} cycles, direct host commands, one core")
    for table, color in zip(series, colors):
        values = [baseline[32] / table[c] for c in cores]
        ax.plot(range(3), values, color=color, linewidth=1.5, solid_capstyle="round", solid_joinstyle="round",
                marker="o", markersize=7.5, markeredgecolor=SURFACE, markeredgewidth=1.5, zorder=4, clip_on=False)
        ax.annotate(f"{values[-1]:.2f}×", (2, values[-1]), xytext=(9, 0), textcoords="offset points",
                    va="center", fontsize=9, color=INK)

    # (c) One tile on one core, by phase: only the controller-owned phases shrink.
    ax = ax_tile
    staged_tile, fused_tile = per_tile(reference), per_tile(new)
    rows = (("Host port and lifecycle", "host"),
            ("Operand stream: reads, pushes, loads, executes, partial stores", "stream"),
            ("SFU pass: accumulate, raw store and read, ReLU", "sfu"))
    ax.set_xlim(0, 2000)
    ax.set_ylim(2.55, -0.8)
    ax.set_yticks([])
    ax.set_xticks(range(0, 2001, 500), ["0", "500", "1,000", "1,500", "2,000"])
    ax.grid(axis="x", color=GRID, linewidth=0.75)
    ax.spines["bottom"].set_visible(False)
    ax.spines["left"].set_color(AXIS)
    ax.set_xlabel("Clocks per tile")
    title(ax, "One tile on one core: clocks by phase",
          f"Whole tile: {staged_tile['total']:,} clocks staged, {fused_tile['total']:,} fused")
    _, px_y, px_pt = points(ax)
    height, gap = 15 * px_pt / px_y, 1.5 * px_pt / px_y
    for row, (label, key) in enumerate(rows):
        ax.annotate(label, (0, row - height - gap / 2), xytext=(3, 4), textcoords="offset points",
                    ha="left", va="bottom", fontsize=8.5, color=MUTED)
        for index, (table, color) in enumerate(((staged_tile, STAGED), (fused_tile, FUSED))):
            bottom = row - height - gap / 2 if index == 0 else row + gap / 2
            bar(ax, bottom, height, table[key], color, horizontal=True)
        ratio = staged_tile[key] / fused_tile[key]
        note = "unchanged" if staged_tile[key] == fused_tile[key] else f"{ratio:.1f}× fewer"
        # Label the series the figure is about; the axis carries the other one.
        ax.annotate(f"{fused_tile[key]:,}  ({note})", (fused_tile[key], row + gap / 2 + height / 2), xytext=(5, 0),
                    textcoords="offset points", va="center", fontsize=8.5, color=INK)

    # (d) Same RTL, same transactions: only the host's order of them changes.
    ax = ax_host
    ax.set_xlim(9, 13)
    ax.set_ylim(1.6, -0.75)
    ax.set_yticks(range(2), ["32 output channels\n(4 tiles)", "64 output channels\n(8 tiles)"])
    ax.set_xticks(range(9, 14), [f"{v}×" for v in range(9, 14)])
    ax.grid(axis="x", color=GRID, linewidth=0.75)
    ax.spines["bottom"].set_visible(False)
    ax.set_xlabel("Speedup over the original one-core run (axis starts at 9×)")
    title(ax, "Four fused cores: host order of the same transactions",
          "Identical RTL and transactions; a finished core is read and refilled without waiting")
    for row, channels in enumerate((32, 64)):
        before = baseline[channels] / cycles(new, channels)[4]
        after = baseline[channels] / cycles(stream, channels)[4]
        ax.plot([before, after], [row, row], color=AXIS, linewidth=1.5, solid_capstyle="round", zorder=2)
        for value, color, align, shift in ((before, FUSED_LIGHT, "right", -9), (after, FUSED, "left", 9)):
            ax.plot([value], [row], marker="o", markersize=9, color=color, markeredgecolor=SURFACE,
                    markeredgewidth=1.5, linestyle="none", zorder=4)
            ax.annotate(f"{value:.2f}×", (value, row), xytext=(shift, 0), textcoords="offset points",
                        ha=align, va="center", fontsize=9, color=INK)
    ax.legend(handles=[Line2D([], [], marker="o", linestyle="none", markersize=8, color=FUSED_LIGHT, label="Wave barrier"),
                       Line2D([], [], marker="o", linestyle="none", markersize=8, color=FUSED, label="Streaming host order")],
              loc="upper left", bbox_to_anchor=(0.0, 1.0), ncol=2, frameon=False, fontsize=8.5,
              handletextpad=0.3, columnspacing=1.4, borderaxespad=0.2, labelcolor=MUTED)

    fig.legend(handles=[Patch(facecolor=color, edgecolor="none", label=name) for color, name in zip(colors, NAMES)],
               loc="upper left", bbox_to_anchor=(0.068, 0.935), ncol=3, frameon=False, fontsize=9,
               handlelength=1.1, handleheight=0.9, columnspacing=2.0, labelcolor=MUTED)
    fig.suptitle("Fusing the per-core schedule: same arithmetic core, same outputs, fewer clocks",
                 x=0.075, y=0.975, ha="left", fontsize=13, fontweight="bold", color=INK)
    fig.text(0.075, 0.022,
             f"Source: {args.summary.parent.name}, {args.stream.parent.name}, {args.staged_harness.parent.name} vs "
             f"{Path(new['comparison']['staged']['path']).parent.name} and {Path(new['comparison']['legacy']['path']).parent.name}; "
             f"identical for seeds {', '.join(str(seed) for seed in new['requested']['seeds'])}.\n"
             "Cin=8, output 4×4, kernel 3×3, W4A4. RTL cycles at a common clock: "
             "no place-and-route, frequency, power or board measurement.", fontsize=8, color=MUTED, va="bottom")
    output = args.output_dir or args.summary.parent
    output.mkdir(parents=True, exist_ok=True)
    for extension in ("png", "svg"):
        path = output / f"comparison.{extension}"
        fig.savefig(path, dpi=180, facecolor=SURFACE)
        print(path)
    plt.close(fig)


if __name__ == "__main__":
    main()
