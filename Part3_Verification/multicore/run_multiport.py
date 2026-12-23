"""Eight cores behind 1, 2, 4 or 8 independent host ports.

The RTL is the archived packed_weights design (packed-idx), unchanged. The
testbench places PORTS copies of its wrapper side by side, 8/PORTS cores each,
and drives all ports at the same time. Job 0 loads every weight, job 1 reuses
them. Every port is assumed to accept one transaction per cycle.

--verify rereads an archived result without a simulator.
"""
from __future__ import annotations

import argparse
from collections import deque
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import re
import shutil
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import run_packed as packed

base = packed.base
ROOT = packed.ROOT
TB = HERE / "tb/multiport_tb.v"
REFERENCE = HERE / "results/packed-idx/summary.json"
CORES = 8


def schedule(tiles, cores, weights=36, reads=16, busy=234):
    """Return the cycles of one port with `cores` cores and the cycle of every READ.

    Same rules as host_issue_model.predict without gaps, one transaction per
    cycle. `weights` and `reads` are transactions per tile, `busy` is the
    sequencer latency of one tile.
    """
    t = cores + 1 + 36
    done, rows = deque(), []
    for _ in range(cores):
        t += weights + 1
        done.append(t + busy)
    for tile in range(tiles):
        t = max(t, done.popleft())
        rows += [t + k + 1 for k in range(reads)]
        t += reads + 2
        if tile + cores < tiles:
            t += 2 + weights + 2
            done.append(t + busy)
    return t + 1, rows


def predict(tiles, cores, **options):
    return schedule(tiles, cores, **options)[0]


def leave_stream(rows, beats=4):
    """Last cycle and largest backlog when each 256-bit row leaves as `beats` stream beats."""
    free, waiting, backlog = 0, deque(), 0
    for t in rows:
        while waiting and waiting[0] <= t:
            waiting.popleft()
        free = max(free, t) + beats
        waiting.append(free)
        backlog = max(backlog, len(waiting))
    return free, backlog


def estimates():
    """Print the numbers of MULTIPORT_REPORT.md that come from the timing rules, not from RTL."""
    print("cycle of the last 64-bit result beat, and rows waiting in one output FIFO")
    for channels in (64, 512):
        for job, weights in (("cold", 36), ("warm", 0)):
            cells = [leave_stream(schedule(channels // 8 // p, CORES // p, weights=weights)[1]) for p in (1, 2, 4, 8)]
            print(f"  {channels:3d} channels {job}: " + "  ".join(f"{p} port(s) {end} ({rows})" for p, (end, rows) in zip((1, 2, 4, 8), cells)))
    print("one port, 512 channels, 8 and 16 cores")
    for label, options in (("64-bit weights", {}), ("128-bit weights", dict(weights=18)), ("256-bit weights", dict(weights=9)),
                           ("resident weights", dict(weights=0)), ("resident, 2 reads per tile", dict(weights=0, reads=2)),
                           ("resident, 162 cycles per tile", dict(weights=0, busy=162)),
                           ("resident, 2 reads, 162 cycles", dict(weights=0, reads=2, busy=162))):
        print(f"  {label:30s} {predict(64, 8, **options):5d} {predict(64, 16, **options):5d}")


def parse(log, ports, tiles):
    """Return the cycles of the cold and the warm job, or raise."""
    if log.splitlines().count("PASS multiport_tb") != 1 or re.search(r"^(FAIL|ERROR|%Error|%Warning)", log, re.M):
        raise ValueError("Missing PASS or simulator diagnostic")
    rows = [{k: int(v) for k, v in (x.split("=") for x in line.split()[1:])}
            for line in log.splitlines() if line.startswith("PORT_RESULT ")]
    checks = [{k: int(v) for k, v in (x.split("=") for x in line.split()[1:])}
              for line in log.splitlines() if line.startswith("PORT_CHECKS ")]
    totals = re.findall(r"^TOTAL job=(\d) ports=(\d) cycles=(\d+)$", log, re.M)
    mine, cores = tiles // ports, CORES // ports
    if (sorted((r["port"], r["job"]) for r in rows) != [(p, j) for p in range(ports) for j in (0, 1)]
            or sorted((c["port"], c["raw"], c["host"]) for c in checks)
            != [(p, 2 * mine * 128, 2 * mine * 128) for p in range(ports)]
            or [t[:2] for t in totals] != [("0", str(ports)), ("1", str(ports))]):
        raise ValueError("Incomplete port records")
    for r in rows:
        if (r["transactions"] != 36 + mine * (19 if r["job"] else 55)
                or r["stalls"] != 1 + mine + 2 * (mine - cores)
                or r["cycles"] != r["transactions"] + r["stalls"] + r["waits"]
                or r["cycles"] != int(totals[r["job"]][2])):
            raise ValueError(f"Counter mismatch {r}")
    return dict(cold=int(totals[0][2]), warm=int(totals[1][2]),
                comparisons=sum(c["raw"] + c["host"] for c in checks),
                last_start=rows[0]["last_start"])


def check_summary(summary, folder):
    """Reread the logs and compare them with the archived eight-core run and the timing rules."""
    reference = json.loads(REFERENCE.read_text(encoding="utf-8"))
    if summary["rtl"] != reference["rtl"] or summary["fixtures"] != reference["fixtures"]:
        raise ValueError("The RTL or the vectors differ from packed-idx")
    if summary["tb_sha256"] != base.sha256(TB):
        raise ValueError("Changed testbench")
    archived = {r["channels"]: (r["cold"]["cycles"], r["warm"]["cycles"]) for r in reference["runs"]}
    for run in summary["runs"]:
        ports, tiles = run["ports"], run["channels"] // 8
        log = (folder / run["log"]).read_text(encoding="utf-8")
        if not log.rstrip().endswith("EXIT_CODE: 0"):
            raise ValueError("Unsuccessful simulation")
        measured = parse(log, ports, tiles)
        if any(run[k] != v for k, v in measured.items()):
            raise ValueError(f"Summary and log disagree: {run['log']}")
        expected = tuple(predict(tiles // ports, CORES // ports, weights=w) for w in (36, 0))
        if (run["cold"], run["warm"]) != expected:
            raise ValueError(f"Timing rules give {expected}")
        if ports == 1 and (run["cold"], run["warm"]) != archived[run["channels"]]:
            raise ValueError("One port must repeat the archived eight-core cycles")


def show(summary):
    one = {r["channels"]: r for r in summary["runs"] if r["ports"] == 1}
    for r in summary["runs"]:
        ref = one.get(r["channels"], r)
        print(f"{r['channels']:3d} channels  {r['ports']} port(s) x {CORES // r['ports']} core(s)  "
              f"cold {r['cold']:5d} ({ref['cold'] / r['cold']:.2f}x)  warm {r['warm']:5d} ({ref['warm'] / r['warm']:.2f}x)  "
              f"{r['comparisons']} values, 0 mismatches")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--ports", type=base.int_list, default=[1, 2, 4, 8])
    p.add_argument("--channels", type=base.int_list, default=[64, 512])
    p.add_argument("--tag", default="multiport")
    p.add_argument("--jobs", type=int, default=2)
    p.add_argument("--simulator", choices=("iverilog", "verilator"), default="iverilog")
    p.add_argument("--iverilog-bin")
    p.add_argument("--verify", metavar="TAG", help="reread results/TAG, no simulator needed")
    p.add_argument("--estimates", action="store_true", help="print the estimates of the report and stop")
    a = p.parse_args()
    if a.estimates:
        estimates()
        return
    if a.verify:
        folder = HERE / "results" / a.verify
        summary = json.loads((folder / "summary.json").read_text(encoding="utf-8"))
        check_summary(summary, folder)
        show(summary)
        return
    if set(a.ports) - {1, 2, 4, 8} or set(a.channels) - {64, 512} or a.jobs < 1 or not re.fullmatch(r"[a-zA-Z0-9][\w.-]{0,48}", a.tag):
        p.error("Use ports 1,2,4,8, channels 64,512, positive jobs and a simple tag")
    work, result = ROOT / "Part3_Verification/work/multiport" / a.tag, HERE / "results" / a.tag
    if work.exists() or result.exists():
        p.error("Choose a fresh tag")
    work.mkdir(parents=True)
    result.mkdir(parents=True)
    paths, _ = packed.stage(work, True)
    tb = work / TB.name
    tb.write_bytes(TB.read_bytes())
    fixtures = {str(ch): packed.vectors(work / str(ch), ch, 7) for ch in a.channels}
    if a.simulator == "verilator":
        tool = shutil.which("verilator") or p.error("verilator not found")
        version = base.run_command([tool, "--version"], work / "version.log", cwd=work, timeout=60).splitlines()[0]
    else:
        iv, vvp = (base.find_tool(name, a.iverilog_bin) for name in ("iverilog", "vvp"))
        version = base.run_command([iv, "-V"], work / "version.log", cwd=work, timeout=60).splitlines()[0]

    def run(ports):
        rows = []
        if a.simulator == "verilator":
            build = work / f"p{ports}"
            base.run_command([tool, "--binary", "--timing", "-O3", "-CFLAGS", "-O1", "-Wno-fatal", "-Wno-lint", "-Wno-style",
                              "--top-module", "multiport_tb", f"-GPORTS={ports}", "--Mdir", build, "-o", "sim", *paths, tb],
                             work / f"build_p{ports}.log", cwd=work, timeout=1800)
            command = [build / "sim"]
        else:
            exe = work / f"p{ports}.vvp"
            log = base.run_command([iv, "-g2012", "-Wall", "-s", "multiport_tb", f"-Pmultiport_tb.PORTS={ports}", "-o", exe,
                                    *paths, tb], work / f"build_p{ports}.log", cwd=work, timeout=300)
            if "error" in log.lower():
                raise ValueError(log)
            command = [vvp, "-N", exe]
        for ch in a.channels:
            name = f"p{ports}_cout{ch}.log"
            log = base.run_command([*command, f"+TILES={ch // 8}", "+INPUTS=" + (work / str(ch)).as_posix()],
                                   result / name, cwd=work, timeout=7200)
            rows.append(dict(ports=ports, cores_per_port=CORES // ports, channels=ch, log=name, **parse(log, ports, ch // 8)))
        return rows

    with ThreadPoolExecutor(max_workers=a.jobs) as pool:
        runs = [row for rows in pool.map(run, a.ports) for row in rows]
    runs.sort(key=lambda r: (r["channels"], r["ports"]))
    summary = dict(ok=True, simulator=version, scope="ALLOC to RELEASE drain, all ports start together, one transaction per port and cycle",
                   cores=CORES, rtl={q.name: base.sha256(q) for q in paths}, tb_sha256=base.sha256(TB), fixtures=fixtures, runs=runs)
    base.write_json(result / "summary.json", summary)
    if set(a.channels) == {64, 512}:
        check_summary(summary, result)
    show(summary)


if __name__ == "__main__":
    main()
