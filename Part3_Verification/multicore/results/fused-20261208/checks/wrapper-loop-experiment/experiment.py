"""One-off experiment: does splitting the wrapper's accept terms remove the loop?

A record of what was run on 2026-12-08, not a maintained tool. The modes "synth"
and "sim" use the frozen sources of finished official runs and only swap the
wrapper for a candidate copy kept in an ignored work folder; they write nothing
outside that folder. The mode "archive" copies the candidate, this script and
the small result files into one new evidence folder.

Usage: experiment.py <repository root> synth|sim|archive
"""
import difflib
import hashlib
import shutil
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(sys.argv[1])
MODE = sys.argv[2]            # "synth" or "sim"
X = ROOT / "Part3_Verification/work/fused_trial/loopfix"
RES = ROOT / "Part3_Verification/multicore/results"
CANDIDATE = X / "autonomous_multicore.v"
VIVADO = "F:/Vivado/Vivado/2018.3/bin/vivado.bat"
IVERILOG, VVP = "F:/iverilog/bin/iverilog.exe", "F:/iverilog/bin/vvp.exe"
TOP = "fused_perf_tb"


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def frozen(tag):
    summary = json.loads((RES / tag / "summary.json").read_text(encoding="utf-8"))
    paths = [ROOT / p for p in summary["source"]["compile_order"]]
    assert paths[-1].name == "autonomous_multicore.v", paths[-1]
    for p in paths:
        assert sha(p) == summary["source"]["compiled_rtl_sha256"][p.relative_to(ROOT).as_posix()], p
    return summary, paths[:-1] + [CANDIDATE], ROOT / summary["source"]["staged_testbench"]


def run(command, log, cwd=ROOT, timeout=3600):
    result = subprocess.run([str(c) for c in command], cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, encoding="utf-8", errors="replace", timeout=timeout)
    Path(log).write_text(result.stdout + f"\nEXIT_CODE: {result.returncode}\n", encoding="utf-8")
    return result.returncode, result.stdout


report = {"candidate_sha256": sha(CANDIDATE), "results": []}
if MODE == "archive":
    archived = ROOT / "Part2_RTL/designs/multicore/autonomous/rtl/autonomous_multicore.v"
    dest = RES / "fused-20261208/checks/wrapper-loop-experiment"
    dest.mkdir()
    shutil.copyfile(CANDIDATE, dest / "autonomous_multicore_candidate.v")
    shutil.copyfile(Path(__file__), dest / "experiment.py")
    diff = difflib.unified_diff(archived.read_text(encoding="ascii").splitlines(keepends=True),
                                CANDIDATE.read_text(encoding="ascii").splitlines(keepends=True),
                                fromfile=archived.relative_to(ROOT).as_posix(), tofile="autonomous_multicore_candidate.v")
    (dest / "candidate.diff").write_text("".join(diff), encoding="ascii", newline="\n")
    parts = {mode: json.loads((X / f"experiment_{mode}.json").read_text(encoding="utf-8")) for mode in ("synth", "sim")}
    assert parts["synth"]["candidate_sha256"] == parts["sim"]["candidate_sha256"] == sha(CANDIDATE)
    for folder in sorted(X.glob("synth-*-c[124]")):
        (dest / folder.name).mkdir()
        for name in ("synthesis_metrics.json", "combinational_loops.rpt", "utilization.rpt"):
            shutil.copyfile(folder / name, dest / folder.name / name)
    (dest / "simulation").mkdir()
    for log in sorted(X.glob("sim_*.log")):
        shutil.copyfile(log, dest / "simulation" / log.name)
    summary = {
        "scope": "One-off experiment with a candidate change to the shared wrapper. The candidate is not a design "
                 "file, was not used for any reported measurement, and was run on the cases listed here only.",
        "question": "Does deriving the WRITE/START/READ accept terms without the RELEASE array-status term remove "
                    "the LUTLP-1 combinational loop of multi-core synthesis, without changing cycles or outputs?",
        "archived_wrapper": {"path": archived.relative_to(ROOT).as_posix(), "sha256": sha(archived)},
        "candidate_wrapper": {"path": "autonomous_multicore_candidate.v", "sha256": sha(CANDIDATE)},
        "frozen_sources_from": ["fused-20261208", "fused-ref-staged-20261208"],
        "synthesis": parts["synth"]["results"], "simulation": parts["sim"]["results"],
        "files": {p.relative_to(dest).as_posix(): sha(p) for p in sorted(dest.rglob("*")) if p.is_file()}}
    (dest / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8", newline="\n")
    print("ARCHIVED", dest.relative_to(ROOT).as_posix(), len(summary["files"]), "files", flush=True)
    raise SystemExit(0)
if MODE == "synth":
    for tag, name, cores in (("fused-20261208", "fused", 2), ("fused-20261208", "fused", 4),
                             ("fused-ref-staged-20261208", "staged", 2), ("fused-ref-staged-20261208", "staged", 4),
                             ("fused-20261208", "fused", 1)):
        _, sources, _ = frozen(tag)
        evidence, work = X / f"synth-{name}-c{cores}", X / f"synth-{name}-c{cores}-work"
        evidence.mkdir()
        work.mkdir()
        listing = work / "sources.txt"
        listing.write_text("".join(p.as_posix() + "\n" for p in sources), encoding="ascii", newline="\n")
        code, _ = run([VIVADO, "-mode", "batch", "-nojournal", "-nolog", "-notrace", "-source",
                       (ROOT / "Part3_Verification/multicore/synthesis_check.tcl").as_posix(), "-tclargs",
                       listing.as_posix(), evidence.as_posix(), work.as_posix(), cores], evidence / "vivado.log", cwd=work)
        metrics = json.loads((evidence / "synthesis_metrics.json").read_text(encoding="utf-8"))
        row = {"sequencer": name, "cores": cores, "exit_code": code, **metrics}
        report["results"].append(row)
        print("SYNTH", json.dumps(row), flush=True)
else:
    cases = (("fused-20261208", "fused", 16, 428, 4, 0, 0, 0, "fused-20261208"),
             ("fused-20261208", "fused", 16, 428, 4, 1, 0, 0, "fused-stream-20261208"),
             ("fused-20261208", "fused", 16, 428, 4, 0, 2, 1, "fused-protocol-20261208"),
             ("fused-20261208", "fused", 16, 428, 1, 0, 2, 1, "fused-protocol-20261208"),
             ("fused-20261208", "fused", 16, 428, 2, 1, 0, 0, "fused-stream-20261208"),
             ("fused-ref-staged-20261208", "staged", 36, 1880, 4, 0, 0, 0, "fused-ref-staged-20261208"))
    built = {}
    for tag, name, positions, issue, cores, policy, gap, protocol, official_tag in cases:
        _, sources, testbench = frozen(tag)
        key = (name, cores)
        if key not in built:
            exe = X / f"sim_{name}_c{cores}.vvp"
            code, text = run([IVERILOG, "-g2012", "-Wall", "-s", TOP, f"-P{TOP}.NUM_CORES={cores}", f"-P{TOP}.TILES=4",
                              f"-P{TOP}.POSITIONS_PER_TAP={positions}", f"-P{TOP}.ISSUE_CYCLES_PER_TILE={issue}",
                              "-o", exe, *sources, testbench], X / f"compile_{name}_c{cores}.log")
            assert code == 0 and not text.strip(), text[-600:]
            built[key] = exe
        label = f"{name}_c{cores}_p{policy}_g{gap}_k{protocol}"
        out = X / f"out_{label}"
        out.mkdir()
        fixture = RES / "fused-20261208/fixtures/cout32_seed7"
        code, text = run([VVP, "-N", built[key], f"+VECTOR_DIR={fixture.as_posix()}", f"+OUTPUT_DIR={out.as_posix()}",
                          f"+HOST_GAP={gap}", f"+PROTOCOL_CHECK={protocol}", f"+HOST_POLICY={policy}"], X / f"sim_{label}.log")
        cycles = re.search(r"FUSED_PERF_RESULT .*?cycles=(\d+)", text)
        checks = re.search(r"protocol_checks=(\d+)", text)
        official_dir = RES / official_tag / "runs" / f"cout32_seed7_c{cores}"
        official = None
        same_bytes = None
        if (official_dir / "metrics.json").is_file():
            official = json.loads((official_dir / "metrics.json").read_text(encoding="utf-8"))["metrics"]["totals"]
            same_bytes = all(sha(out / f) == sha(official_dir / f) for f in ("raw_readback.txt", "relu_readback.txt"))
        row = {"case": label, "exit_code": code, "pass": f"PASS {TOP}" in text and "FAIL" not in text,
               "cycles": int(cycles.group(1)) if cycles else None,
               "protocol_checks": int(checks.group(1)) if checks else None,
               "official_cycles": official["cycles"] if official else None,
               "official_protocol_checks": official["protocol_checks"] if official else None,
               "readbacks_identical_to_official": same_bytes}
        report["results"].append(row)
        print("SIM", json.dumps(row), flush=True)
(X / f"experiment_{MODE}.json").write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
print("EXPERIMENT_DONE", MODE, flush=True)
