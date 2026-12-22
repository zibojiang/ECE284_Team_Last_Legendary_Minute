"""Run the same four-core RTL on CNN, FFN1 and FFN2 without re-elaboration."""
import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

HERE = Path(__file__).resolve().parent
MC = HERE.parent
ROOT = MC.parents[1]
sys.path.insert(0, str(MC))
import run_perf as base
if __package__:
    from . import export_ffn
else:
    import export_ffn

LIST = ROOT / "Part2_RTL/designs/multicore/unified/rtl.f"
TB = HERE / "unified_tb.sv"
CNN = MC / "vectors/features30_sample0"
FFN = [HERE / "vectors" / name for name in ("ffn1", "ffn2")]
TRACES = {"ideal": (0, 1, 0), "uniform": (3, 1, 0), "burst": (3, 128, 64),
          "phase7": (3, 104, 7), "phase103": (3, 104, 103), "long": (3, 1024, 512)}
# Targeted follow-up after inspecting phase_study.py. Keep these separate
# from the common traces that are applied to all three layers.
EDGE = {"ffn1low": (1, 176, 50), "ffn1high": (1, 176, 23),
        "ffn2low": (2, 608, 385), "ffn2high": (2, 608, 284)}
CLOCK = {"clock45": (608, 45), "clock112": (608, 112)}


def cases(suite):
    if suite == "clock":
        return {f"{name}-{n}": [f"+CORES={n}", f"+PERIOD={p}", f"+OFFSET={o}",
                                "+FIRST=2", "+LAST=2"]
                for name, (p, o) in CLOCK.items() for n in (2, 4)}
    if suite == "edge":
        return {f"{name}-{n}": [f"+CORES={n}", "+GAP=3", f"+PERIOD={p}", f"+OFFSET={o}",
                                f"+FIRST={mode}", f"+LAST={mode}"]
                for name, (mode, p, o) in EDGE.items() for n in (2, 4)}
    tests = {"switch": ["+LIMIT=4", "+VARY=1", "+PROBE=1"]}
    for mode in (1, 2):
        tests[f"bad{mode}"] = [f"+FIRST={mode}", f"+LAST={mode}", "+LIMIT=1",
                               "+CORES=1", f"+CORRUPT={mode}"]
    if suite == "long":
        tests.clear()
    if suite != "quick":
        for name, (g, p, o) in TRACES.items():
            if (suite == "main" and name == "long") or (suite == "long" and name != "long"):
                continue
            for n in (2, 4):
                tests[f"{name}-{n}"] = [f"+CORES={n}", f"+GAP={g}", f"+PERIOD={p}", f"+OFFSET={o}"]
    return tests


def verify_vectors():
    base.verify_fixture(CNN, json.loads((CNN / "manifest.json").read_bytes()))
    for folder in FFN:
        export_ffn.verify(folder)


def sources():
    files = [LIST, TB, Path(__file__).resolve(), HERE / "export_ffn.py", MC / "run_perf.py"]
    files.extend(ROOT / line for line in LIST.read_text().splitlines() if line.strip())
    for folder in [CNN, *FFN]:
        files.extend(folder.glob("*.hex"))
        files.append(folder / "manifest.json")
    # Track text contents across autocrlf checkouts. Vectors also have byte digests.
    return {base.relative(p): hashlib.sha256(p.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
            for p in files}


def check_exit(name, output, code):
    # Icarus 10.1 on Windows can return 0 on $fatal. Match the failure site.
    failures = [s for s in output.splitlines() if s.startswith(("FATAL:", "ERROR:"))]
    passes = [s for s in output.splitlines() if s.startswith("PASS ")]
    if name in ("bad1", "bad2"):
        target = "raw mismatch mode=1 index=0" if name == "bad1" else "host mismatch mode=2 tile=0 addr=512"
        if (code not in (0, 1) or passes or len(failures) != 1 or
                not failures[0].startswith("FATAL:") or not failures[0].endswith(target)):
            raise ValueError(f"Missing or unexpected negative control failure for {name}")
    elif code or failures or passes != [f"PASS unified rejected={12 if name == 'switch' else 0}"]:
        raise ValueError(f"Missing pass or simulator error for {name}")


def execute(vvp, work, name, args):
    folder = work / name
    folder.mkdir()
    cmd = [str(vvp), "-N", "../sim.vvp", "+DATA=../data", *args]
    log = folder / "vvp.log"
    if name.startswith("bad"):
        result = subprocess.run(cmd, cwd=folder, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, timeout=1800)
        log.write_text(result.stdout + f"\nEXIT_CODE: {result.returncode}\n", encoding="utf-8")
        check_exit(name, result.stdout, result.returncode)
    else:
        output = base.run_command(cmd, log, cwd=folder, timeout=7200)
        check_exit(name, output, 0)
    print(f"Checked {name}", flush=True)


def workdir(tag):
    if not re.fullmatch(r"unified-[A-Za-z0-9_-]+", tag):
        raise ValueError("Use a fresh tag, e.g. unified-trial2")
    return ROOT / "Part3_Verification/work/unified" / tag


def clock_testbench():
    """Stage a gated host for the calendar cross-check. The DUT is unchanged."""
    text = TB.read_text(encoding="utf-8")
    start = text.index("        integer skip;")
    end = text.index("            issued=issued+1;", start)
    text = text[:start] + """        begin
            // host_ready is an independent combinational decode in unified_cluster.
            op=code; tag=tile+1; addr=address; data=value; valid=0;
            #1;
            while (ready !== 1'b1 || (cycles+offset)%(4*period)>=period) begin
                if (ready !== 1'b1) stalls=stalls+1;
                else port_wait=port_wait+1;
                tick;
            end
            valid=1;
            #1;
            tick;
""" + text[end:]
    # Count missed opportunities up to RELEASE. Final reset consumes no port slot.
    for needle, replacement in [
        ("integer raw_file", "integer lost_open;\n    integer raw_file"),
        ("cycles = cycles + 1;", """if (issued < total && !valid && (cycles+offset)%(4*period)<period)
                    lost_open=lost_open+1;
                cycles = cycles + 1;"""),
        ("cycles=0; issued=0;", "lost_open=0; cycles=0; issued=0;"),
        (" || injected!=gap*total", ""),
        ("injected=%0d waits=", "lost_open=%0d injected=%0d waits="),
        ("tiles,cycles,issued,injected,", "tiles,cycles,issued,lost_open,injected,"),
    ]:
        if text.count(needle) != 1:
            raise ValueError(f"Cannot stage calendar monitor: {needle}")
        text = text.replace(needle, replacement)
    return text.replace("injected", "port_wait").encode("utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tag", required=True)
    parser.add_argument("--workers", type=int, default=4, choices=range(1, 14))
    parser.add_argument("--suite", choices=("all", "main", "long", "quick", "edge", "clock"), default="all",
                        help="all = main + long. edge and clock are separate FFN sensitivity tests")
    parser.add_argument("--iverilog-bin")
    args = parser.parse_args()
    work = workdir(args.tag)
    verify_vectors()
    compiler, vvp = [base.find_tool(tool, args.iverilog_bin) for tool in ("iverilog", "vvp")]
    work.mkdir(parents=True)
    for mode, folder in enumerate([CNN, *FFN]):
        dest = work / "data" / str(mode)
        dest.mkdir(parents=True)
        for path in folder.glob("*.hex"):
            shutil.copyfile(path, dest / ("host.hex" if path.name == "relu.hex" else path.name))
    jobs = cases(args.suite)
    version = base.run_command([compiler, "-V"], work / "compiler.log", cwd=ROOT, timeout=60)
    tb = TB
    if args.suite == "clock":
        tb = work / "calendar_tb.sv"
        tb.write_bytes(clock_testbench())
    build = [compiler, "-Wall", "-g2012", "-s", "unified_tb", "-c", base.relative(LIST),
             "-o", work / "sim.vvp", base.relative(tb)]
    shutil.copyfile(__file__, work / "launcher.txt")
    base.write_json(work / "run.json", {"jobs": jobs, "compiler": version.splitlines()[0],
                    "sources_lf_sha256": sources(), "tag": args.tag, "suite": args.suite})
    base.run_command(build, work / "build.log", cwd=ROOT, timeout=180)
    print(f"Compiled once for {len(jobs)} replays at {work}", flush=True)
    with ThreadPoolExecutor(args.workers) as pool:
        tasks = [pool.submit(execute, vvp, work, name, flags) for name, flags in jobs.items()]
        for task in as_completed(tasks):
            task.result()
    print(f"Collect with python -B {base.relative(HERE / 'collect.py')} --tag {args.tag}")


if __name__ == "__main__":
    main()
