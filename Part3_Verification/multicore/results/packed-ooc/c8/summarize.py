"""Read the Vivado reports in a completed packed-weights OOC run."""
from pathlib import Path
import argparse
import hashlib
import json
import re

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def first(pattern, text):
    found = re.search(pattern, text, re.M)
    if found is None:
        raise ValueError("Report field missing: " + pattern)
    return found.group(1)

def summarize(run):
    def read(name):
        return (run/name).read_text(encoding="utf-8", errors="replace")
    manifest = json.loads(read("manifest.json"))
    if len(manifest) != 11 or [f["path"] for f in manifest] != read("sources.txt").splitlines():
        raise ValueError("Unexpected or stale source order")
    for f in manifest:
        if sha(run/f["path"]) != f["sha256"]:
            raise ValueError("Changed RTL: " + f["path"])
    log=read("run.log")
    if "ROUTE_PROBE_COMPLETED" not in log or re.search("^ERROR:", log, re.M):
        raise ValueError("Vivado did not finish")
    timing=read("timing.rpt")
    checks=read("checks.rpt")
    util=read("util.rpt")
    routing=read("route_status.rpt")
    drc=read("drc.rpt")
    if "Fully Routed" not in drc:
        raise ValueError("Missing fully routed state")
    if "autonomous_multicore" not in drc or "NUM_CORES=8" not in log:
        raise ValueError("Unexpected top or core count")
    metrics=dict(r.split("=",1) for r in read("metrics.txt").splitlines() if r)
    summary=[float(s) for s in first(r"^[ \t]*WNS\(ns\).*\n.*\n(.*)",timing).split()]
    if float(metrics["max.SLACK"])!=summary[0] or float(metrics["min.SLACK"])!=summary[4]:
        raise ValueError("Inconsistent timing reports")
    if float(metrics["clock_period_ns"])!=10.0:
        raise ValueError("Unexpected clock")
    if metrics["version"]!="2018.3" or "xc7z020clg400-2" not in drc:
        raise ValueError("Unexpected Vivado version or device")
    def number(s):
        return float(s) if "." in s else int(s)
    fields={k:number(first(r"^\|\s*"+re.escape(k)+r"\*?\s*\|\s*([0-9]+(?:\.[0-9]+)?)\s*\|",util))
            for k in ("Slice LUTs","Slice Registers","Block RAM Tile","DSPs")}
    nets={k:int(first(r"# of "+re.escape(k)+r"\.+\s*:\s*(\d+)",routing))
          for k in ("routable nets","fully routed nets","nets with routing errors")}
    path=first(r"Data Path Delay:\s*(.*)",timing)
    warnings=re.findall(r"^(\S+?)#\d+ Warning\s*\n(.*)$",drc,re.M)
    cautions=["HD.CLK_SRC and HD.PARTPIN_LOCS absent. Integrated clock delay, skew and external I/O timing remain unverified.",
              "A standalone OOC run at 10 ns cannot establish Fmax or operation on AX7020."]
    if "[Common 17-741]" in log:
        cautions.append("Common 17-741 reported a read-only local Tcl store. Vivado used its installation area.")
    report={"design":"autonomous_multicore","variant":"packed weights with local accumulation, default ReLU",
        "part":first(r"\|\s*Device\s*:\s*(\S+)",drc),"cores":8,
        "flow":"Vivado 2018.3 synth_design OOC, opt_design, place_design, route_design",
        "command":"vivado.bat -mode batch -nojournal -notrace -source run.tcl -log run.log",
        "scope":"OOC internal paths only, excludes board clock and I/O constraints, host, self-test and board measurement.",
        "source_hashes_verified_after_run":True,"measured_paths":metrics,"log_completion_marker":True,
        "reports":{p.name:sha(p) for p in sorted(run.iterdir()) if p.is_file() and p.name not in ("console.txt","summary.json","summarize.py")},
        "utilization":fields,"routing":nets,
        "timing_ns":{"period":float(metrics["clock_period_ns"]),"wns":summary[0],"whs":summary[4],"tns":summary[1],"ths":summary[5],
                    "setup_worst_path_logic_ns":float(first(r"logic ([0-9.]+)ns",path)),
                    "setup_worst_path_routing_ns":float(first(r"route ([0-9.]+)ns",path)),
                    "setup_worst_path_logic_levels":int(first(r"Logic Levels:\s*(\d+)",timing))},
        "coverage":{"unconstrained_internal_endpoints":int(first(r"There are (\d+) pins that are not constrained for maximum delay\.",checks)),
                   "inputs_without_delay":int(first(r"There are (\d+) input ports with no input delay specified",checks)),
                   "outputs_without_delay":int(first(r"There are (\d+) ports with no output delay specified",checks)),
                   "clock_source_bound": "HD.CLK_SRC" not in log,
                   "partition_pins_assigned":"HD.PARTPIN_LOCS" not in log},
        "lutlp1":int(first(r"Violations found:\s*(\d+)",read("loops.rpt"))),
        "synth_lutlp1":int(first(r"Violations found:\s*(\d+)",read("synth_loops.rpt"))),
        "drc_warnings":[a+" "+b.strip() for a,b in warnings],
        "drc_violations":int(first(r"Violations found:\s*(\d+)",drc)),
        "cautions":cautions}
    print(json.dumps(report,indent=2))
    (run/"summary.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory",type=Path,nargs="?",default=Path.cwd())
    summarize(parser.parse_args().directory)
