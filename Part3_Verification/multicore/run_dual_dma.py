"""Eight cores behind two DMA channels, simulated at stream level.

dual_dma_top holds two clusters of four cores with one 64-bit input stream and
one 64-bit output stream each. The control is one cluster_stream with all eight
cores. The core and cluster RTL is the archived packed_weights design
(packed-idx), unchanged. The testbench plays the DMA channels and compares
every value with the reference.

The table in cases() lists every scenario. Verilator runs all of them, natively
or inside WSL. --icarus repeats the two 64-channel comparisons with Icarus.
--verify rereads an archived result without a simulator.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import re
import shutil
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import run_multiport as multiport

packed, base = multiport.packed, multiport.base
ROOT = packed.ROOT
TB = HERE / "tb/dual_dma_tb.v"
RTL = [ROOT / "Part2_RTL/designs/multicore/dual_dma/rtl" / name
       for name in ("block_fifo.v", "cluster_stream.v", "dual_dma_top.v")]
TOLERANCE = 0.02
SINGLE_CORE = {64: 5224, 512: 41792}        # pipelined single core, see SPEEDUP_REPORT.md
FAULT_WORD = 100                            # tile 1 of cluster 0
# ports, input FIFO beats, result rows
BUILDS = {"p2": (2, 512, 512), "p1": (1, 512, 512), "p2s": (2, 64, 64), "p1d": (1, 512, 1024)}


def cases():
    """Map each scenario to its build, channel count, expected kind and plusargs."""
    table = {}

    def add(name, build, channels, kind="pass", runs=2, warm=0b10, **options):
        table[f"{name}_{channels}"] = dict(build=build, channels=channels, kind=kind,
                                           options=dict(runs=runs, warm=warm, **options))
    for ch in (64, 512):
        add("ideal_p2", "p2", ch, "ideal")
        add("ideal_p1", "p1", ch, "ideal")
        add("ideal_p1_deep", "p1d", ch, "ideal")
        # Long pauses resemble DDR latency, short ones toggle the handshakes.
        for seed in (1, 2, 3):
            for build in ("p2", "p2s", "p1"):
                add(f"stall_long{seed}_{build}", build, ch, stall=5, stall_len=40, seed=seed)
                add(f"stall_short{seed}_{build}", build, ch, stall=30, stall_len=3, seed=seed+10)
        for dma in (0, 1):
            add(f"late_in{dma}", "p2", ch, **{f"late_in{dma}": 700})
            add(f"late_out{dma}", "p2s", ch, **{f"late_out{dma}": 3000})
        add("sequence", "p2", ch, runs=6, warm=0b101100)
        add("registers", "p2", ch, registers=1)
        # Run 0 is faulty and must fail, run 1 is clean and must pass.
        add("fault_weight", "p2", ch, "weight", warm=0, fault=1, fault_word=FAULT_WORD)
        add("fault_reference", "p2", ch, "reference", warm=0, fault=2, fault_word=FAULT_WORD)
        add("fault_tlast_early", "p2", ch, "tlast", warm=0, fault=3, recover=1)
        add("fault_tlast_missing", "p2", ch, "tlast", warm=0, fault=4, recover=1)
        add("fault_no_weights", "p2", ch, "no_weights", warm=0b01, recover=1)
    return table


def expected_cycles(channels, ports, warm):
    """Last RELEASE, last output beat and deepest backlog from the rules of run_multiport.py."""
    end, rows = multiport.schedule(channels // 8 // ports, 8 // ports, weights=0 if warm else 36)
    return (end, *multiport.leave_stream(rows))


def fields(line):
    return {k: int(v) for k, v in (x.split("=") for x in line.split()[1:])}


def parse(text):
    """Return exit code, port records and run records of one log."""
    codes = re.findall(r"^EXIT_CODE: (-?\d+)$", text, re.M)
    if len(codes) != 1 or not text.rstrip().endswith("EXIT_CODE: " + codes[0]):
        raise ValueError("Log without exit code")
    lines = text.splitlines()
    return int(codes[0]), [fields(s) for s in lines if s.startswith("PORT ")], [fields(s) for s in lines if s.startswith("RUN ")]


def evaluate(name, case, text):
    """Check one log against its scenario and return the numbers to archive, or raise."""
    code, ports, runs = parse(text)
    options, kind = case["options"], case["kind"]
    count, tiles = BUILDS[case["build"]][0], case["channels"] // 8
    mine, faulty = tiles // count, kind not in ("pass", "ideal")
    if ([r["run"] for r in runs] != list(range(options["runs"]))
            or [(p["run"], p["port"]) for p in ports] != [(r, k) for r in range(options["runs"]) for k in range(count)]
            or any(r["warm"] != (options["warm"] >> r["run"]) & 1 for r in runs)):
        raise ValueError(f"{name}: incomplete records")
    for r in runs:
        mine_ports = [p for p in ports if p["run"] == r["run"]]
        clean = [dict(p, commands=36 + mine * (19 if r["warm"] else 55), beats=64 * mine, mismatches=0, tlast=0,
                      unstable=0, status=2) == p for p in mine_ports]
        if r["passed"] != all(clean) or r["passed"] != (not (faulty and r["run"] == 0)):
            raise ValueError(f"{name}: unexpected verdict in run {r['run']}")
        if r["passed"] and (r["release"], r["output"]) != tuple(max(p[k] for p in mine_ports) for k in ("release", "output")):
            raise ValueError(f"{name}: cycle totals disagree")
    passed_values = sum(r["passed"] for r in runs) * tiles * 128
    if faulty:
        first = ports[:2]
        state = [(p["mismatches"] > 0, p["status"]) for p in first]
        wanted = {"weight": [(True, 2), (False, 2)], "reference": [(True, 2), (False, 2)],
                  "tlast": [(False, 2), (False, 0x22)], "no_weights": [(False, 0x41), (False, 0x41)]}[kind]
        if code == 0 or f"FAIL dual_dma_tb failed_runs=1 of {options['runs']}" not in text or "PASS " in text or state != wanted:
            raise ValueError(f"{name}: the fault was not reported as expected")
        if kind == "reference" and first[0]["mismatches"] != 1:
            raise ValueError(f"{name}: one changed reference bit must give one mismatch")
    elif (code != 0 or text.count(f"PASS dual_dma_tb runs={options['runs']} values={passed_values}") != 1
          or re.search(r"^(FAIL|MISMATCH|ERROR|%Error|%Warning)", text, re.M)
          or ("registers" in options) != ("REGISTERS passed" in text)):
        raise ValueError(f"{name}: missing PASS or simulator diagnostic")
    record = dict(runs=[dict(warm=r["warm"], release=r["release"], output=r["output"]) for r in runs if r["passed"]],
                  values=passed_values, most_rows=max(p["rows"] for p in ports), exit_code=code)
    if faulty:
        record["fault"] = dict(mismatches=[p["mismatches"] for p in ports[:2]], status=[p["status"] for p in ports[:2]])
    if kind == "ideal":
        for r in record["runs"]:
            release, output, backlog = expected_cycles(case["channels"], count, r["warm"])
            r["expected_release"], r["expected_output"] = release, output
            # READ waits when the result buffer is full. Only the time of the
            # last RELEASE depends on that, not the time of the last beat.
            r["buffer_limited"] = backlog > BUILDS[case["build"]][2]
            if (abs(r["output"] / output - 1) > TOLERANCE
                    or (not r["buffer_limited"] and abs(r["release"] / release - 1) > TOLERANCE)):
                raise ValueError(f"{name}: {r} is more than 2% from the expected cycles")
    return record


def check_summary(summary, folder):
    """Reread every log and compare it with the summary and the present sources."""
    reference = json.loads(multiport.REFERENCE.read_text(encoding="utf-8"))
    old = {k: v for k, v in summary["rtl"].items() if k not in [p.name for p in RTL]}
    if old != reference["rtl"] or summary["fixtures"] != reference["fixtures"]:
        raise ValueError("The core RTL or the vectors differ from packed-idx")
    if any(summary["rtl"][p.name] != base.sha256(p) for p in RTL) or summary["tb_sha256"] != base.sha256(TB):
        raise ValueError("Changed RTL or testbench")
    table = cases()
    names = [(n, "verilator", f"{n}.log") for n in table]
    names += [(n, "icarus", f"icarus_{n}.log") for n in summary["icarus"]]
    if set(summary["cases"]) != set(table):
        raise ValueError("Incomplete scenario list")
    for name, tool, log in names:
        got = summary["cases" if tool == "verilator" else "icarus"][name]
        if evaluate(name, table[name], (folder / log).read_text(encoding="utf-8")) != got:
            raise ValueError(f"Summary and log disagree: {log}")
        if got != summary["cases"][name] and tool == "icarus" and got["runs"] != summary["cases"][name]["runs"]:
            raise ValueError("The simulators disagree")


def show(summary):
    table, got = cases(), summary["cases"]
    print("cycles from start, ideal streams     last RELEASE (expected)   last output beat (expected)   against one DMA")
    for ch in (64, 512):
        for label, name in (("2 DMA x 4 cores", "ideal_p2"), ("1 DMA x 8 cores", "ideal_p1"), ("same, 1,024 rows", "ideal_p1_deep")):
            for k, r in enumerate(got[f"{name}_{ch}"]["runs"]):
                one = got[f"ideal_p1_{ch}"]["runs"][k]
                print(f"{ch:3d} channels {label:16s} {'warm' if r['warm'] else 'cold'} {r['release']:6d} ({r['expected_release']:5d}"
                      f"{', buffer full' if r['buffer_limited'] else ''}){r['output']:10d} ({r['expected_output']:5d}, "
                      f"{100 * (r['output'] / r['expected_output'] - 1):+.1f}%){one['output'] / r['output']:12.2f}x")
    ok = [n for n in got if table[n]["kind"] in ("pass", "ideal")]
    print(f"{len(ok)} clean scenarios, {sum(got[n]['values'] for n in ok)} values, 0 mismatches")
    for n in got:
        if "fault" in got[n]:
            print(f"{n}: detected, mismatches {got[n]['fault']['mismatches']}, status {[hex(s) for s in got[n]['fault']['status']]}")
    for n in summary["icarus"]:
        print(f"{n}: Icarus gives the same cycles")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--tag", default="dual-dma")
    p.add_argument("--jobs", type=int, default=10)
    p.add_argument("--icarus", action="store_true", help="repeat the two 64-channel comparisons, about two minutes")
    p.add_argument("--iverilog-bin")
    p.add_argument("--verify", metavar="TAG", help="reread results/TAG, no simulator needed")
    a = p.parse_args()
    if a.verify:
        folder = HERE / "results" / a.verify
        summary = json.loads((folder / "summary.json").read_text(encoding="utf-8"))
        check_summary(summary, folder)
        show(summary)
        return
    if a.jobs < 1 or not re.fullmatch(r"[a-zA-Z0-9][\w.-]{0,48}", a.tag):
        p.error("Use positive jobs and a simple tag")
    work, result = ROOT / "Part3_Verification/work/dual_dma" / a.tag, HERE / "results" / a.tag
    if work.exists() or result.exists():
        p.error("Choose a fresh tag")
    linux = [] if shutil.which("verilator") else ["wsl.exe", "-e"] if os.name == "nt" and shutil.which("wsl.exe") else p.error("verilator not found")

    def seen(path):
        """Path as the Verilator side sees it."""
        text = Path(path).resolve().as_posix()
        return f"/mnt/{text[0].lower()}{text[2:]}" if linux else text

    work.mkdir(parents=True)
    result.mkdir(parents=True)
    paths, _ = packed.stage(work, True)
    for source in (*RTL, TB):
        (work / source.name).write_bytes(source.read_bytes())
    paths += [work / source.name for source in RTL]
    tb = work / TB.name
    fixtures = {str(ch): packed.vectors(work / str(ch), ch, 7) for ch in (64, 512)}
    versions = dict(verilator=base.run_command([*linux, "verilator", "--version"], work / "version.log", cwd=work, timeout=120).splitlines()[0])
    if a.icarus:
        iv, vvp = (base.find_tool(name, a.iverilog_bin) for name in ("iverilog", "vvp"))
        versions["icarus"] = base.run_command([iv, "-V"], work / "version_icarus.log", cwd=work, timeout=60).splitlines()[0]

    def build(name):
        ports, beats, rows = BUILDS[name]
        base.run_command([*linux, "verilator", "--binary", "--timing", "-O3", "-CFLAGS", "-O1", "-j", "6", "-Wno-fatal", "-Wno-lint", "-Wno-style",
                          "--top-module", "dual_dma_tb", f"-GPORTS={ports}", f"-GINPUT_BEATS={beats}", f"-GRESULT_ROWS={rows}",
                          "--Mdir", seen(work / name), "-o", "sim", *map(seen, paths), seen(tb)],
                         result / f"build_{name}.log", cwd=work, timeout=1800)

    def run(job):
        name, case, icarus = job
        if icarus:
            ports, beats, rows = BUILDS[case["build"]]
            exe = work / f"{case['build']}.vvp"
            log = base.run_command([iv, "-g2012", "-Wall", "-s", "dual_dma_tb", f"-Pdual_dma_tb.PORTS={ports}",
                                    f"-Pdual_dma_tb.INPUT_BEATS={beats}", f"-Pdual_dma_tb.RESULT_ROWS={rows}", "-o", exe, *paths, tb],
                                   result / f"build_icarus_{case['build']}.log", cwd=work, timeout=300)
            if log.strip():
                raise ValueError(log)
            command, vectors, log = [vvp, "-N", exe], (work / str(case["channels"])).as_posix(), result / f"icarus_{name}.log"
        else:
            command, vectors, log = [*linux, seen(work / case["build"] / "sim")], seen(work / str(case["channels"])), result / f"{name}.log"
        command += [f"+INPUTS={vectors}", f"+TILES={case['channels'] // 8}"] + [f"+{k.upper()}={v}" for k, v in case["options"].items()]
        try:
            base.run_command(command, log, cwd=work, timeout=1800)
        except RuntimeError:                # evaluate() decides whether the exit code is right
            pass
        return name, icarus, evaluate(name, case, log.read_text(encoding="utf-8"))

    table = cases()
    jobs = [(name, table[name], True) for name in ("ideal_p2_64", "ideal_p1_64") if a.icarus]
    with ThreadPoolExecutor(max_workers=a.jobs) as pool:
        slow = [pool.submit(run, job) for job in jobs]
        list(pool.map(build, BUILDS))
        done = list(pool.map(run, [(name, case, False) for name, case in table.items()])) + [f.result() for f in slow]
    summary = dict(ok=True, tools=versions, scope="start pulse to last RELEASE and to last output beat, one beat per cycle and stream",
                   builds={k: dict(zip(("ports", "input_beats", "result_rows"), v)) for k, v in BUILDS.items()},
                   rtl={q.name: base.sha256(q) for q in paths}, tb_sha256=base.sha256(TB), fixtures=fixtures, single_core=SINGLE_CORE,
                   cases={name: record for name, icarus, record in done if not icarus},
                   icarus={name: record for name, icarus, record in done if icarus})
    base.write_json(result / "summary.json", summary)
    summary = json.loads((result / "summary.json").read_text(encoding="utf-8"))
    check_summary(summary, result)
    show(summary)


if __name__ == "__main__":
    main()
