"""Place and route the two-DMA design with Vivado 2018.3, and check the archived reports.

  python -B build.py ooc     --tag o1    dual_dma_top alone, out of context, 10 ns
  python -B build.py system  --tag s1    PS7, two AXI DMAs, dual_dma_top, bitstream
  python -B build.py verify              reread everything below evidence/

A build works in work/<tag>. Keep tags short, Vivado needs the path length. With
--archive NAME the reports, the log and summary.json go to evidence/NAME.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
BASE = HERE.parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "Part3_Verification/multicore"))
import run_dual_dma as sim

VIVADO = Path("F:/Vivado/Vivado/2018.3/bin/vivado.bat")
FLOWS = {"ooc": dict(script="ooc.tcl", extra=(), marker="ROUTE_PROBE_COMPLETED", timing="timing.rpt", util="util.rpt",
                     hier="util_hier.rpt", drc="drc.rpt", status="route_status.rpt"),
         "system": dict(script="system.tcl", extra=("ps7_ax7020.tcl",), marker="SYSTEM_BUILD_COMPLETED timing_met=1",
                        timing="route_timing.rpt", util="route_util.rpt", hier="route_util_hier.rpt", drc="route_drc.rpt",
                        status="route_status.rpt")}


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def prepare(kind, folder):
    """Copy the 14 RTL files (line endings as in the simulation) and the scripts."""
    folder.mkdir(parents=True)
    stage = ROOT / "Part3_Verification/work/dual_dma_rtl" / folder.name
    if stage.exists():
        shutil.rmtree(stage)
    stage.mkdir(parents=True)
    paths, _ = sim.packed.stage(stage, True)
    (folder / "rtl").mkdir()
    manifest = []
    for path in [*sorted(paths, key=lambda p: p.name), *sim.RTL]:
        target = folder / "rtl" / path.name
        target.write_bytes(path.read_bytes())
        manifest.append(dict(path=f"rtl/{path.name}", sha256=sha(target)))
    shutil.rmtree(stage)
    (folder / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8", newline="\n")
    (folder / "sources.txt").write_text("".join(m["path"] + "\n" for m in manifest), encoding="ascii", newline="\n")
    if kind == "ooc":                           # the system takes its clock from the PS7
        (folder / "clk.xdc").write_text("create_clock -name aclk -period 10.000 [get_ports aclk]\n", encoding="ascii", newline="\n")
    flow = FLOWS[kind]
    (folder / "run.tcl").write_bytes((HERE / flow["script"]).read_bytes())
    for name in flow["extra"]:
        (folder / name).write_bytes((HERE / name).read_bytes())


def first(pattern, text):
    found = re.search(pattern, text, re.M)
    if found is None:
        raise ValueError("Report field missing: " + pattern)
    return found.group(1)


def number(text):
    return float(text) if "." in text else int(text)


def hierarchy(text):
    """Map each instance of a hierarchical utilization report to its totals."""
    lines = [x for x in text.splitlines() if x.startswith("|")]
    lines = lines[next(i for i, x in enumerate(lines) if x.split("|")[1].strip() == "Instance"):]
    names = [c.strip() for c in lines[0].strip("|").split("|")]
    keep = {"Total LUTs": "lut", "FFs": "ff", "RAMB36": "ramb36", "RAMB18": "ramb18"}
    table, stack = {}, []
    for line in lines[1:]:
        cells = line.strip("|").split("|")
        depth = (len(cells[0]) - len(cells[0].lstrip()) - 1) // 2
        name = cells[0].strip()
        if name.startswith("("):                # logic of the parent itself
            continue
        stack = [*stack[:depth], name]
        row = dict(zip(names, (c.strip() for c in cells)))
        table["/".join(stack)] = {v: int(row[k]) for k, v in keep.items()}
    return table


def summarize(kind, folder):
    """Read the reports of one finished build. Raises when they disagree."""
    flow = FLOWS[kind]

    def read(name):
        return (folder / name).read_text(encoding="utf-8", errors="replace")
    log, timing, util, status, drc = (read(n) for n in ("run.log", flow["timing"], flow["util"], flow["status"], flow["drc"]))
    if flow["marker"] not in log or re.search(r"^ERROR:", log, re.M):
        raise ValueError("Vivado did not finish with the timing met")
    metrics = dict(x.split("=", 1) for x in read("metrics.txt").splitlines() if x)
    row = first(r"^[ \t]*WNS\(ns\).*\n.*\n(.*)", timing).split()
    names = ("wns", "tns", "setup_failing", "setup_endpoints", "whs", "ths", "hold_failing", "hold_endpoints", "wpws", "tpws",
             "pulse_failing", "pulse_endpoints")
    values = dict(zip(names, map(number, row)))
    if (float(metrics["max.SLACK"]) != values["wns"] or float(metrics["min.SLACK"]) != values["whs"]
            or float(metrics["clock_period_ns"]) != 10.0 or metrics["version"] != "2018.3"):
        raise ValueError("Timing reports disagree")
    if (any(values[k] for k in ("setup_failing", "hold_failing", "pulse_failing"))
            or "All user specified timing constraints are met." not in timing):
        raise ValueError("Timing not met")
    nets = {k: int(first(r"# of " + re.escape(k) + r"\.+\s*:\s*(\d+)", status))
            for k in ("routable nets", "fully routed nets", "nets with routing errors")}
    if nets["routable nets"] != nets["fully routed nets"] or nets["nets with routing errors"] or "Fully Routed" not in drc:
        raise ValueError("Routing incomplete")
    if "xc7z020clg400-2" not in drc:
        raise ValueError("Unexpected device")

    def used(name):
        found = re.search(r"^\|\s*" + re.escape(name) + r"\*?\s*\|\s*([0-9.]+)\s*\|[^|]*\|\s*([0-9]+)\s*\|\s*([<0-9.]+)\s*\|", util, re.M)
        return dict(used=number(found.group(1)), available=int(found.group(2)), percent=float(found.group(3).lstrip("<")))
    worst = {"path": first(r"Data Path Delay:\s*(.*)", timing), "levels": first(r"Logic Levels:\s*(.*)", timing),
             "from": metrics["max.STARTPOINT_PIN"], "to": metrics["max.ENDPOINT_PIN"]}
    blocks = hierarchy(read(flow["hier"]))
    top = next(iter(blocks))
    report = dict(kind=kind, tool="Vivado 2018.3", part="xc7z020clg400-2", timing=values, worst_setup_path=worst, routing=nets,
                  utilization={k: used(k) for k in ("Slice LUTs", "LUT as Logic", "LUT as Memory", "Slice Registers", "Block RAM Tile", "DSPs", "Slice")},
                  wns_after_route=float(first(r"^ROUTE_PREOPT_SETUP=([-0-9.]+)", log)),
                  drc={k: len(re.findall(rf"^\S+#\d+ {k}\s*$", drc, re.M)) for k in ("Error", "Critical Warning", "Warning", "Advisory")},
                  rtl={Path(m["path"]).name: m["sha256"] for m in json.loads(read("manifest.json"))})
    if kind == "ooc":
        report["blocks"] = {k: blocks[f"{top}/{k}"] for k in ("cluster0", "cluster1")}
        report["blocks"] |= {f"cluster{c}/{b}": blocks[f"{top}/cluster{c}/{b}"] for c in (0, 1) for b in ("cores", "input_fifo", "result_fifo")}
    else:
        inside = f"{top}/sys_i"
        report["directives"] = first(r"^DIRECTIVES (.*)$", log)
        report["blocks"] = {k: blocks[f"{inside}/{k}"] for k in ("accel", "dma0", "dma1", "mem0", "mem1", "ctl", "rst", "ps7")}
        accel = next(k for k in blocks if re.fullmatch(re.escape(inside) + r"/accel/inst", k))
        report["blocks"] |= {f"accel/cluster{c}": blocks[f"{accel}/cluster{c}"] for c in (0, 1)}
        # Worst slack over the paths that start or end inside each block.
        slack = re.findall(r"^(\w+)\.(max|min)=(-?[0-9.]+) ", read("block_timing.txt"), re.M)
        report["block_slack"] = {b: {d: float(v) for k, d, v in slack if k == b} for b in dict.fromkeys(k for k, _, _ in slack)}
        report["block_slack"] = {b: dict(setup=v["max"], hold=v["min"]) for b, v in report["block_slack"].items()}
        if set(report["block_slack"]) != {"accel", "dma0", "dma1", "mem0", "mem1", "ctl"}:
            raise ValueError("Block timing incomplete")
        report["address_map"] = read("address_map.txt").splitlines()
        report["bitstream_sha256"] = sha(folder / "sys.bit") if (folder / "sys.bit").exists() else None
    return report


KEEP = ("*.rpt", "*.txt", "*.tcl", "*.tsv", "*.json", "*.xdc", "run.log")


def archive(kind, folder, name):
    target = BASE / "evidence" / name
    if target.exists():
        raise SystemExit("Choose a fresh evidence name")
    report = summarize(kind, folder)
    target.mkdir(parents=True)
    for pattern in KEEP:
        for path in folder.glob(pattern):
            if path.name != "console.txt":      # the same text as run.log
                shutil.copy2(path, target / path.name)
    report["files"] = {p.name: sha(p) for p in sorted(target.iterdir())}
    (target / "summary.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    return report


def verify(target):
    """Reread one evidence folder without Vivado."""
    summary = json.loads((target / "summary.json").read_text(encoding="utf-8"))
    if any(sha(target / n) != h for n, h in summary["files"].items()):
        raise ValueError(f"Changed evidence in {target.name}")
    again = summarize(summary["kind"], target)
    again["bitstream_sha256" if summary["kind"] == "system" else "files"] = summary["bitstream_sha256" if summary["kind"] == "system" else "files"]
    if {**again, "files": summary["files"]} != summary:
        raise ValueError(f"Summary and reports disagree in {target.name}")
    simulated = json.loads((ROOT / "Part3_Verification/multicore/results/dual-dma-v1/summary.json").read_text(encoding="utf-8"))
    if summary["rtl"] != simulated["rtl"]:
        raise ValueError("The implemented RTL is not the simulated RTL")
    return summary


def show(name, r):
    t, u = r["timing"], r["utilization"]
    print(f"{name}: WNS {t['wns']:+.3f} ns, WHS {t['whs']:+.3f} ns at 10 ns, {r['routing']['fully routed nets']} nets routed")
    print("  " + ", ".join(f"{k} {v['used']} ({v['percent']}%)" for k, v in u.items()))
    for k, v in r["blocks"].items():
        slack = r.get("block_slack", {}).get(k)
        print(f"  {k:22s} {v['lut']:6d} LUT {v['ff']:6d} FF {v['ramb36'] + v['ramb18'] / 2:5.1f} BRAM"
              + (f"  setup {slack['setup']:+.3f} hold {slack['hold']:+.3f} ns" if slack else ""))
    print(f"  worst path {r['worst_setup_path']['from']} -> {r['worst_setup_path']['to']}")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("action", choices=("ooc", "system", "verify"))
    p.add_argument("--tag", help="short folder name below work/")
    p.add_argument("--directives", nargs=3, metavar=("PLACE", "PHYS_OPT", "ROUTE"), help="system only, implementation directives")
    p.add_argument("--archive", metavar="NAME", help="copy the reports to evidence/NAME")
    p.add_argument("--reuse", action="store_true", help="summarize an existing work folder, do not run Vivado")
    a = p.parse_args()
    if a.action == "verify":
        for target in sorted(q.parent for q in (BASE / "evidence").glob("*/summary.json")):
            if json.loads((target / "summary.json").read_text(encoding="utf-8")).get("kind") in FLOWS:
                show(target.name, verify(target))
        return
    if not a.tag or not re.fullmatch(r"[a-z0-9]{1,8}", a.tag):
        p.error("Use a tag of at most 8 lower-case letters and digits")
    folder = BASE / "work" / a.tag
    if not a.reuse:
        if folder.exists():
            p.error("Choose a fresh tag")
        prepare(a.action, folder)
        command = [str(VIVADO), "-mode", "batch", "-nojournal", "-notrace", "-source", "run.tcl", "-log", "run.log"]
        command += ["-tclargs", *a.directives] if a.directives else []
        begin = time.time()
        with (folder / "console.txt").open("w", encoding="utf-8") as console:
            code = subprocess.run(command, cwd=folder, stdout=console, stderr=subprocess.STDOUT).returncode
        print(f"Vivado exit {code} after {(time.time() - begin) / 60:.1f} minutes")
    show(a.tag, archive(a.action, folder, a.archive) if a.archive else summarize(a.action, folder))


if __name__ == "__main__":
    main()
