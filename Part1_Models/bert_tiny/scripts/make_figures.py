"""Figures of the NLP +alpha, drawn from the result files only.

    python Part1_Models/bert_tiny/scripts/make_figures.py

Inputs: results/accuracy_summary.json, results/dataset_cycles_<task>.json and,
when it exists, results/hw_summary.json (marks the sentences simulated on the
RTL). Output: Part1_Models/bert_tiny/figures/*.png.
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from nlpmap import part5  # noqa: E402

REPO = Path(__file__).resolve().parents[3]
RESULTS = REPO / "Part1_Models/bert_tiny/results"
FIGURES = REPO / "Part1_Models/bert_tiny/figures"
BLUE, ORANGE = "#257de0", "#f47230"          # categorical slots 1 and 2 (validated pair)
TEXT, MUTED, GRID = "#191919", "#666666", "#e6e6e6"
TASK_TITLE = {"sst2": "SST-2 (dev, 872 sentences)", "ag_news": "AG News (test, 7,600 sentences)"}

plt.rcParams.update({
    "font.size": 10, "text.color": TEXT, "axes.labelcolor": MUTED, "axes.edgecolor": GRID,
    "xtick.color": MUTED, "ytick.color": MUTED, "axes.titlesize": 11, "axes.titleweight": "bold",
    "axes.titlecolor": TEXT, "figure.dpi": 150, "savefig.bbox": "tight", "savefig.facecolor": "white",
})


def load(name: str):
    return json.loads((RESULTS / name).read_text(encoding="utf-8"))


def clean(ax, grid_axis: str) -> None:
    for side in ("top", "right", "left", "bottom"):
        ax.spines[side].set_visible(False)
    ax.grid(axis=grid_axis, color=GRID, linewidth=1)
    ax.set_axisbelow(True)
    ax.tick_params(length=0)


def accuracy() -> None:
    """Accuracy of every configuration with its binomial standard error."""
    tasks = load("accuracy_summary.json")["tasks"]
    fig, axes = plt.subplots(1, 2, figsize=(9.6, 2.9))
    for ax, key in zip(axes, ("sst2", "ag_news")):
        split = "test" if key == "ag_news" else "val"
        rows = tasks[key]["experiments"]
        for y, row in enumerate(reversed(rows)):
            acc, n = row[split]["acc_int"], row[split]["n"]
            se = math.sqrt(acc * (1 - acc) / n)
            color = ORANGE if row["quant_groups"] else BLUE
            ax.errorbar(100 * acc, y, xerr=100 * se, color=color, linewidth=2, capsize=0)
            ax.plot(100 * acc, y, "o", color=color, markersize=9,
                    markeredgecolor="white", markeredgewidth=2)
            ax.annotate("%.2f%%" % (100 * acc), (100 * (acc + se), y), xytext=(6, 0),
                        textcoords="offset points", va="center", color=TEXT)
        ax.set_yticks(range(len(rows)))
        ax.set_yticklabels(["%s  %s" % (r["id"], r["description"]) for r in reversed(rows)], color=TEXT)
        ax.set_ylim(-0.6, len(rows) - 0.4)
        ax.set_xlabel("Accuracy on the integer path (%)")
        ax.set_title(TASK_TITLE[key], loc="left")
        ax.margins(x=0.25)
        clean(ax, "x")
    handles = [plt.Line2D([], [], marker="o", color=c, linewidth=2, markersize=8,
                          markeredgecolor="white", label=name)
               for c, name in ((BLUE, "FP32"), (ORANGE, "W4A4 (4-bit weights and activations)"))]
    handles.append(plt.Line2D([], [], color=MUTED, linewidth=2,
                              label="line: +/- 1 binomial standard error"))
    fig.legend(handles=handles, loc="lower center", ncol=3, frameon=False, bbox_to_anchor=(0.5, -0.09))
    fig.tight_layout()
    fig.savefig(FIGURES / "accuracy.png")
    plt.close(fig)


def latency() -> None:
    """Latency of one sentence against its token count; RTL-simulated sentences marked."""
    simulated = (load("hw_summary.json")["sentences"]
                 if (RESULTS / "hw_summary.json").exists() else [])
    fig, ax = plt.subplots(figsize=(6.4, 3.4))
    for key, color in (("ag_news", ORANGE), ("sst2", BLUE)):
        data = load("dataset_cycles_%s.json" % key)
        lengths = sorted(int(t) for t in data["by_length"])
        ms = [part5.latency_ms(data["by_length"][str(t)]["mean_cycles"]) for t in lengths]
        ax.plot(lengths, ms, color=color, linewidth=2, solid_capstyle="round",
                label="SST-2 dev, all 872 sentences" if key == "sst2" else "AG News test, all 7,600 sentences")
        sim = [s for s in simulated if s["task"] == key and s["ops_passed"] == s["ops"]]
        if sim:
            ax.plot([s["tokens"] for s in sim], [s["latency_ms_at_fmax"] for s in sim], "o",
                    color=color, markersize=9, markeredgecolor="white", markeredgewidth=2,
                    label="simulated on the RTL, bit-exact")
        if key == "ag_news":
            ax.annotate("%d tokens: %.1f ms" % (lengths[-1], ms[-1]), (lengths[-1], ms[-1]),
                        xytext=(-10, 2), textcoords="offset points", ha="right", va="center", color=TEXT)
        else:
            ax.annotate("%d tokens: %.1f ms" % (lengths[-1], ms[-1]), (lengths[-1], ms[-1]),
                        xytext=(8, -12), textcoords="offset points", ha="left", va="center", color=TEXT)
    ax.set_xlabel("Tokens in the sentence (including [CLS] and [SEP])")
    ax.set_ylabel("Latency at 67.91 MHz (ms)")
    ax.set_xlim(0, 66)
    ax.set_ylim(0, 1.12 * ax.get_ylim()[1])
    ax.set_title("One sentence through all 22 matrix products", loc="left")
    ax.legend(frameon=False, loc="lower right", fontsize=9)
    clean(ax, "y")
    fig.savefig(FIGURES / "latency_vs_tokens.png")
    plt.close(fig)


def breakdown() -> None:
    """Where the clocks of an average SST-2 sentence go, by matrix product."""
    data = load("dataset_cycles_sst2.json")
    label = {"ffn1": "FFN 1 (128 to 512, ReLU)", "ffn2": "FFN 2 (512 to 128)",
             "q_proj": "Query projection", "k_proj": "Key projection", "v_proj": "Value projection",
             "o_proj": "Attention output projection", "attn_scores": "Attention scores Q.K^T",
             "attn_context": "Attention context P.V", "head": "Pooler and classifier"}
    groups = sorted(data["mean_cycles_by_group"].items(), key=lambda kv: kv[1])
    total = sum(v for _, v in groups)
    fig, ax = plt.subplots(figsize=(6.4, 3.2))
    bars = ax.barh([label[k] for k, _ in groups], [v / 1000 for _, v in groups],
                   height=0.55, color=BLUE)
    for bar, (_, value) in zip(bars, groups):
        ax.annotate("%.0fk  (%.1f%%)" % (value / 1000, 100 * value / total),
                    (bar.get_width(), bar.get_y() + bar.get_height() / 2), xytext=(5, 0),
                    textcoords="offset points", va="center", color=TEXT, fontsize=9)
    ax.set_xlabel("Clocks per sentence, both layers (thousands), mean over the SST-2 dev set")
    ax.set_title("Where the %.0fk clocks of an average sentence go" % (total / 1000), loc="left")
    ax.tick_params(axis="y", labelcolor=TEXT)
    ax.margins(x=0.22)
    clean(ax, "x")
    fig.savefig(FIGURES / "cycle_breakdown.png")
    plt.close(fig)


def main() -> int:
    FIGURES.mkdir(parents=True, exist_ok=True)
    accuracy()
    latency()
    breakdown()
    print("figures written to", FIGURES.relative_to(REPO).as_posix())
    return 0


if __name__ == "__main__":
    sys.exit(main())
