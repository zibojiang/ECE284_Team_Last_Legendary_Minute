"""Exercise the standalone RTL selector against model-timed grant streams."""
import argparse
import csv
import hashlib
import io
import json
import os
from pathlib import Path
from random import Random
import shutil

if __package__:
    from . import calendar_model as calendar
    from .run_unified import HERE, MC, ROOT, base, workdir
else:
    import calendar_model as calendar
    from run_unified import HERE, MC, ROOT, base, workdir


RTL = ROOT / "Part2_RTL/designs/multicore/unified/rtl/grant_selector.v"
TB = HERE / "selector_tb.sv"
# Frozen before replay. None are the calendar_model.WINDOWS used in exploration.
WIDTHS = (17, 43, 79, 94, 119, 147, 163, 205, 257, 337, 443, 521, 573, 649, 807, 957)
ORDERS = ("runs12", "runs2", "shuffled")
POLICIES = ("four", "two", "previous", "confirmed", "oracle")


def streams(seed=20261216):
    rng = Random(seed)
    widths = list(WIDTHS)
    rng.shuffle(widths)
    blocks = []
    for w in widths:
        modes = [0, 1, 2] * 4
        rng.shuffle(modes)
        blocks.append([(mode, w, rng.randrange(4*w)) for mode in modes])
    long_runs = [r for block in blocks for r in block]
    short_runs = [r for i in range(0, 12, 2) for block in blocks for r in block[i:i+2]]
    shuffled = long_runs.copy()
    rng.shuffle(shuffled)
    return long_runs, short_runs, shuffled


def observe(w, phase, samples):
    """Measure completed grants, ignoring a high first level as an edge."""
    if w <= 0 or not 0 <= phase < 4*w or samples < 0:
        raise ValueError("Bad grant trace")
    # Two rising edges inside the sample guarantee one full open window.
    first_rise = 4*w - phase
    return min(w, 1023) if samples > first_rise + 4*w else 0


def decisions(mode, penultimate, last):
    limit = calendar.LAYERS[mode].payload + 19
    previous = 0 < last <= limit
    return (2 if previous else 4), (2 if previous and last == penultimate else 4)


def build():
    stimulus, expected, rows = [], [], []
    for seq, requests in enumerate(streams()):
        histories = {name: (0, 0) for name in POLICIES}
        totals = {name: [0, 0, 0, 0] for name in POLICIES}
        for job, (mode, w, phase) in enumerate(requests):
            layer = calendar.LAYERS[mode]
            a, b = [calendar.predict(layer, n, w, phase)["cycles"] for n in (2, 4)]
            stimulus.append(f"{seq} {job} {mode} {w} {phase} {a} {b}")
            can_use_two = 100*a <= 105*b
            choices = {"four": 4, "two": 2, "oracle": 2 if can_use_two else 4,
                       "previous": decisions(mode, *histories["previous"])[0],
                       "confirmed": decisions(mode, *histories["confirmed"])[1]}
            for name, n in choices.items():
                elapsed = a if n == 2 else b
                old, last = histories[name]
                peak = observe(w, phase, elapsed-1)
                if name == "confirmed":
                    flag = int(last > 0 and old == last)
                    expected.append(f"DECISION {seq} {job} {n} {last} {flag} {peak}")
                histories[name] = last, peak
                stats = totals[name]
                stats[0] += n == 2
                stats[1] += n == 2 and not can_use_two
                stats[2] += n * elapsed
                stats[3] += elapsed
        for name in POLICIES:
            stats = totals[name]
            rows.append([ORDERS[seq], name, len(requests), *stats,
                         f"{100*stats[1]/len(requests):.3f}",
                         f"{100*stats[2]/totals['four'][2]:.3f}"])
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(["order", "policy", "requests", "two_selected", "misses", "reserved_core_cycles",
                     "elapsed_cycles", "miss_pct", "reserved_vs_four_pct"])
    writer.writerows(rows)
    return ("\n".join(stimulus)+"\n").encode("ascii"), expected, buf.getvalue().encode("ascii")


def check_log(text, expected):
    lines = text.splitlines()
    if (any(s.upper().startswith(("FATAL:", "ERROR:")) for s in lines) or
            [s for s in lines if s.startswith("PASS ")] != [f"PASS selector jobs={len(expected)}"] or
            [s for s in lines if s.startswith("DECISION ")] != expected or
            not lines or lines[-1] != "EXIT_CODE: 0"):
        raise ValueError("Incomplete or incorrect selector replay")


def hashes(folder):
    return {base.relative(path): hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
            for path in (RTL, TB, Path(__file__).resolve(), HERE / "model.py", HERE / "calendar_model.py")} | {
                name: base.sha256(folder / name) for name in ("build.log", "simulation.log", "stimulus.txt", "summary.csv")}


def simulate(work, args):
    if args.vivado_bin:
        def tool(name):
            return args.vivado_bin / (name + ".bat" if os.name == "nt" else name)
        base.run_command([tool("xvlog"), "-sv", RTL, TB], work / "compile.log", cwd=work, timeout=120)
        base.run_command([tool("xelab"), "work.selector_tb", "-s", "selection", "--mt", "off"], work / "elab.log",
                         cwd=work, timeout=240)
        (work / "build.log").write_bytes((work / "compile.log").read_bytes() + (work / "elab.log").read_bytes())
        cmd = [tool("xsim"), "selection", "-runall"]
    else:
        compiler, vvp = [base.find_tool(n, args.iverilog_bin) for n in ("iverilog", "vvp")]
        base.run_command([compiler, "-g2012", "-Wall", "-s", "selector_tb", "-o", work / "selector.vvp",
                          base.relative(RTL), base.relative(TB)], work / "build.log", cwd=ROOT, timeout=120)
        cmd = [vvp, "-N", "selector.vvp"]
    base.run_command(cmd, work / "simulation.log", cwd=work, timeout=900)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tag", required=True)
    parser.add_argument("--verify", action="store_true")
    parser.add_argument("--iverilog-bin")
    parser.add_argument("--vivado-bin", type=Path, help="Use XSim from this Vivado bin directory")
    args = parser.parse_args()
    work = workdir(args.tag)
    archive = MC / "results" / args.tag
    stimulus, expected, summary = build()
    if not args.verify:
        if archive.exists():
            raise FileExistsError(archive)
        work.mkdir(parents=True)
        (work / "stimulus.txt").write_bytes(stimulus)
        simulate(work, args)
        check_log((work / "simulation.log").read_text(encoding="utf-8"), expected)
        archive.mkdir()
        for name in ("stimulus.txt", "simulation.log", "build.log"):
            shutil.copyfile(work / name, archive / name)
        (archive / "summary.csv").write_bytes(summary)
        base.write_json(archive / "hashes.json", hashes(archive))
    check_log((archive / "simulation.log").read_text(encoding="utf-8"), expected)
    if (json.loads((archive / "hashes.json").read_bytes()) != hashes(archive) or
            (archive / "stimulus.txt").read_bytes() != stimulus or (archive / "summary.csv").read_bytes() != summary):
        raise ValueError("Archive differs from sources or reference")
    print(f"PASS {len(expected)} observed RTL decisions. Latencies from calendar model.")


if __name__ == "__main__":
    main()
