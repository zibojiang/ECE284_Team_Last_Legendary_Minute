"""Per-stage cycle bar chart (SVG + PNG; no Python packages needed: matplotlib is not installed on ieng6,
the PNG is rendered from the SVG with rsvg-convert when it is on PATH).

    python -B Part3_Verification/pipelined/scripts/plot_cycles.py [path/to/summary.json]

Reads the perf_* cases (TA mode, sample 0; all samples are identical) of a run_alpha2.py summary and writes
cycles_per_stage.svg next to it. Every number is a measured cycle count. Hovering a segment shows its value
(SVG <title>). Palette: validated 4-slot categorical set (light surface); the same numbers are in the
summary/report tables for readers who cannot rely on color.
"""
import argparse
import json
from pathlib import Path
import shutil
import subprocess

HERE = Path(__file__).resolve().parents[1]
COLORS = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100"]
SEGMENTS = ["Stages 1-5: instruction issue", "Stages 1-5: wait / idle / reset",
            "Stage 6: accumulate", "Stage 7: ReLU"]
ROWS = [("perf_baseline_0", "Baseline (frozen)"), ("perf_alpha2_0", "Alpha2 pipelined"),
        ("perf_alpha2_skip1_0", "Alpha2 + skip=1"), ("perf_alpha2_skip2_0", "Alpha2 + skip=2")]
INK, INK2, GRID, SURF = "#0b0b0b", "#52514e", "#e4e3df", "#fcfcfb"


def segments(case):
    p, cy = case["PROFILE_S15"], case["cycles"]
    issue = p["s1_l1_write"] + p["s2_kernel"] + p["s34_act_exec"] + p["s5_ofifo_to_psum"]
    other = p["wait_array"] + p["idle"] + p["reset"]
    assert issue + other == cy["stages1to5"], (issue, other, cy)
    return [issue, other, cy["stage6"], cy["stage7"]]


def panel(out, y0, rows, xmax, step, base_total, title, x0=190, width=470, bar_h=22, gap=12):
    out.append(f'<text x="{x0}" y="{y0}" font-size="13" font-weight="600" fill="{INK}">{title}</text>')
    top = y0 + 14
    h = len(rows) * (bar_h + gap)
    sx = width / xmax
    for t in range(0, xmax + 1, step):
        x = x0 + t * sx
        out.append(f'<line x1="{x:.1f}" y1="{top}" x2="{x:.1f}" y2="{top + h - gap + 4}" stroke="{GRID}" stroke-width="1"/>')
        out.append(f'<text x="{x:.1f}" y="{top + h - gap + 18}" font-size="10" fill="{INK2}" text-anchor="middle">{t}</text>')
    out.append(f'<text x="{x0 + width + 22}" y="{top + h - gap + 18}" font-size="10" fill="{INK2}">cycles</text>')
    for i, (label, segs) in enumerate(rows):
        y = top + i * (bar_h + gap)
        out.append(f'<text x="{x0 - 8}" y="{y + bar_h / 2 + 4}" font-size="12" fill="{INK}" text-anchor="end">{label}</text>')
        x = x0
        nz = [k for k, v in enumerate(segs) if v > 0]
        for k, v in enumerate(segs):
            if v <= 0:
                continue
            w = v * sx
            last = (k == nz[-1])
            wd = max(w - (0 if last else 2), 0.8)        # 2px surface gap between segments
            r = 4 if last and wd > 8 else 0
            if r:   # rounded data end only on the right
                d = (f"M{x:.1f},{y} h{wd - r:.1f} a{r},{r} 0 0 1 {r},{r} v{bar_h - 2 * r} "
                     f"a{r},{r} 0 0 1 -{r},{r} h-{wd - r:.1f} z")
                out.append(f'<path d="{d}" fill="{COLORS[k]}"><title>{label} - {SEGMENTS[k]}: {v} cycles</title></path>')
            else:
                out.append(f'<rect x="{x:.1f}" y="{y}" width="{wd:.1f}" height="{bar_h}" fill="{COLORS[k]}">'
                           f'<title>{label} - {SEGMENTS[k]}: {v} cycles</title></rect>')
            x += w
        tot = sum(segs)
        txt = f"{tot}" + ("" if tot == base_total else f"  ({base_total / tot:.1f}x fewer)")
        out.append(f'<text x="{x + 6:.1f}" y="{y + bar_h / 2 + 4}" font-size="11" fill="{INK2}">{txt}</text>')
    return top + h + 24


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("summary", nargs="?", type=Path,
                        help="Run summary; default: latest pipelined/results/verify-* run.")
    args = parser.parse_args(argv)
    if args.summary is not None:
        summ = args.summary
    else:
        available = sorted((HERE / "results").glob("verify-*/summary.json"))
        if not available:
            parser.error("No run summary found; run scripts/run_alpha2.py first or supply its summary.json.")
        summ = available[-1]
    s = json.loads(summ.read_text())
    cases = {c["name"]: c for c in s["cases"]}
    data = [(label, segments(cases[name])) for name, label in ROWS]
    base_total = sum(data[0][1])
    W, H = 760, 400
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" '
           f'font-family="Helvetica, Arial, sans-serif">',
           f'<rect width="{W}" height="{H}" fill="{SURF}"/>',
           f'<text x="20" y="26" font-size="15" font-weight="700" fill="{INK}">Cycles per layer (features.27, 8x8 WS array), '
           f'measured with Icarus Verilog</text>',
           f'<text x="20" y="44" font-size="11" fill="{INK2}">Stages 1-7 of the course TB flow; '
           f'verification-only raw check and read-back excluded. Identical for all 3 samples.</text>']
    lx = 20
    for k, name in enumerate(SEGMENTS):
        out.append(f'<rect x="{lx}" y="58" width="12" height="12" rx="2" fill="{COLORS[k]}"/>')
        out.append(f'<text x="{lx + 17}" y="68" font-size="11" fill="{INK}">{name}</text>')
        lx += 17 + 6 * len(name) + 22
    y = panel(out, 98, data, 9000, 1000, base_total, "All schedules (linear scale)")
    panel(out, y, data[1:], 1000, 100, base_total, "Alpha2 variants, zoomed (0-1000 cycles)")
    out.append("</svg>")
    dst = summ.parent / "cycles_per_stage.svg"
    dst.write_text("\n".join(out) + "\n")
    print(f"WROTE {dst}")
    if shutil.which("rsvg-convert"):     # PNG copy for slides (librsvg is on ieng6)
        png = dst.with_suffix(".png")
        subprocess.run(["rsvg-convert", "-z", "2", str(dst), "-o", str(png)], check=True)
        print(f"WROTE {png}")
    for label, segs in data:
        print(f"  {label:20s} issue={segs[0]} wait/idle/reset={segs[1]} stage6={segs[2]} stage7={segs[3]} total={sum(segs)}")


if __name__ == "__main__":
    main()
