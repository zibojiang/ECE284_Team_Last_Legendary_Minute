#!/usr/bin/env python3
"""Show that the fused-schedule harness rejects wrong numbers and broken schedules.

Requires the disposable work directory kept by a passing run_fused.py run of the
fused sequencer. Two kinds of probe; neither touches design RTL or evidence:

  golden   one bit of a COPY of the raw/ReLU golden data is flipped and the
           measured executable is rerun;
  mutant   one line of a COPY of the frozen sequencer is changed, compiled with
           the otherwise identical frozen sources, and simulated.

Each probe must end with a nonzero exit status and the expected testbench
failure, without a PASS line. An unmodified copy sent through the same mutant
flow must still pass with the measured cycle count, so a broken flow cannot
pass for detection.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import run_fused as fused

perf = fused.base
TOP = fused.TOP
# Every "old" text must occur exactly once in the frozen fused sequencer.
MUTANTS = (
    {"name": "activation_row_uses_kx",
     "meaning": "activation row offset taken from kx instead of ky: operands of the wrong pixel",
     "old": "{rd_token[4], rd_token[2]} + rd_ky;", "new": "{rd_token[4], rd_token[2]} + rd_kx;",
     "expect": "relu=0 tile=0 pixel=0"},
    {"name": "weights_of_neighbour_tap",
     "meaning": "weight words fetched for a neighbouring tap: activations paired with the wrong kernel",
     "old": "{1'b1, 3'b000, rd_tap, rd_token[2:0]};", "new": "{1'b1, 3'b000, rd_tap ^ 4'd1, rd_token[2:0]};",
     "expect": "relu=0 tile=0 pixel=0"},
    {"name": "pop_one_clock_early",
     "meaning": "L0 pop issued in the push clock instead of one clock later: pipeline stage skipped",
     "old": "pop_valid <= push_valid;", "new": "pop_valid <= rd_active;",
     "expect": "core or sequencer control error"},
    {"name": "one_vector_never_stored",
     "meaning": "partial writeback stops one vector short: the last tap of the last pixel is lost",
     "old": "localparam [7:0] STORES = 8'd144;", "new": "localparam [7:0] STORES = 8'd143;",
     "expect": "relu=0 tile=0 pixel=15"},
    {"name": "partials_stored_swapped",
     "meaning": "neighbouring partial sums stored in each other's PMEM word",
     "old": "inst[30:20] = {3'd0, store_count};", "new": "inst[30:20] = {3'd0, store_count ^ 8'd1};",
     "expect": "relu=0 tile=0 pixel=0"},
    {"name": "last_tap_not_accumulated",
     "meaning": "ninth SFU add dropped: eight of nine taps summed",
     "old": "4'd9: begin\n                            inst[33] = 1'b1;",
     "new": "4'd9: begin\n                            inst[33] = 1'b0;",
     "expect": "relu=0 tile=0 pixel=0"},
    {"name": "relu_stored_to_wrong_word",
     "meaning": "ReLU value written to the current instead of the previous pixel: raw sums are right, "
                "but the host reads unrectified outputs",
     "old": "inst[30:20] = previous_output_address;", "new": "inst[30:20] = output_address;",
     "expect": "relu=1 tile=0 pixel=0"},
)


def simulate(command: list, log: Path, timeout: int) -> tuple[int, str]:
    command = [str(item) for item in command]
    result = subprocess.run(command, cwd=perf.ROOT, text=True, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, timeout=timeout)
    log.write_text(json.dumps(command) + "\n" + result.stdout + f"\nEXIT_CODE: {result.returncode}\n",
                   encoding="utf-8")
    return result.returncode, result.stdout


def detected(returncode: int, text: str, expect: str) -> tuple[bool, str | None]:
    failures = [line for line in text.splitlines() if line.startswith(f"FAIL {TOP}: ")]
    found = (returncode != 0 and len(failures) == 1 and expect in failures[0] and
             f"PASS {TOP}" not in text)
    return found, failures[0] if failures else None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("summary", type=Path)
    parser.add_argument("--tag", default="fault-detection")
    parser.add_argument("--timeout", type=int, default=180)
    args = parser.parse_args()
    summary = json.loads(args.summary.read_text(encoding="utf-8"))
    if not summary.get("ok") or summary.get("sequencer") != "fused" or summary.get("mode") != "performance":
        parser.error("Requires a passing performance summary of the fused sequencer from run_fused.py")
    if not args.tag or Path(args.tag).name != args.tag or args.tag in {".", ".."} or args.timeout <= 0:
        parser.error("--tag must be a simple directory name and --timeout positive")
    source, work = summary["source"], perf.ROOT / summary["work"]
    testbench = perf.ROOT / source["staged_testbench"]
    compiled = [perf.ROOT / path for path in source["compile_order"]]
    frozen = [path for path in compiled if path.name == "tile_sequencer.v"]
    first = summary["fixtures"][0]
    fixture = perf.ROOT / first["directory"]
    channels, tiles = first["shape"]["output_channels"], first["tiles"]
    executable = work / f"cout{channels}_c1.vvp"
    try:
        if len(frozen) != 1 or not executable.is_file():
            raise ValueError("compiled work files are missing")
        for path in compiled:
            if perf.sha256(path) != source["compiled_rtl_sha256"][perf.relative(path)]:
                raise ValueError(f"{perf.relative(path)} changed since the measured run")
        if perf.sha256(testbench) != source["personal_source_sha256"][summary["testbench"]["path"]]:
            raise ValueError("frozen testbench changed since the measured run")
        original = frozen[0].read_text(encoding="ascii")
        if any(original.count(mutant["old"]) != 1 or mutant["old"] == mutant["new"] for mutant in MUTANTS):
            raise ValueError("a mutation no longer matches exactly one place in the sequencer")
    except (OSError, KeyError, ValueError) as error:
        parser.error(f"Cannot probe this run: {error}; rerun the benchmark first")
    measured = {r["metrics"]["totals"]["cycles"] for r in summary["runs"]
                if r["output_channels"] == channels and r["metrics"]["totals"]["cores"] == 1}
    evidence = args.summary.resolve().parent / "checks" / args.tag
    scratch = work / args.tag
    if evidence.exists() or scratch.exists() or len(measured) != 1:
        parser.error("Probe output already exists (choose another --tag) or the summary lacks a one-core run")
    evidence.mkdir(parents=True)
    scratch.mkdir()
    spec = fused.SEQUENCERS["fused"]
    plusargs = ["+HOST_GAP=0", "+PROTOCOL_CHECK=0", f"+HOST_POLICY={fused.HOST_POLICIES[summary['host_policy']]}"]
    vvp, iverilog = summary["simulator"]["vvp"], summary["simulator"]["iverilog"]
    report = {"benchmark": perf.relative(args.summary), "top": TOP,
              "testbench_sha256": perf.sha256(testbench),
              "frozen_sequencer_sha256": perf.sha256(frozen[0]),
              "checker_sha256": perf.sha256(Path(__file__)),
              "executable_sha256": perf.sha256(executable),
              "case": {"output_channels": channels, "seed": first["seed"], "cores": 1,
                       "host_policy": summary["host_policy"]},
              "golden_probes": [], "control": None, "mutant_probes": [], "ok": False}

    for relu_flag, stage in enumerate(("raw", "relu")):
        perf.verify_fixture(fixture, first)
        vectors, output = scratch / f"golden_{stage}/vectors", scratch / f"golden_{stage}/output"
        shutil.copytree(fixture, vectors)
        output.mkdir()
        target = vectors / f"{stage}.hex"
        words = target.read_text(encoding="ascii").splitlines()
        before = words[0]
        words[0] = f"{int(before, 16) ^ 1:064x}"
        target.write_text("\n".join(words) + "\n", encoding="ascii", newline="\n")
        returncode, text = simulate([vvp, "-N", executable, f"+VECTOR_DIR={vectors.as_posix()}",
                                     f"+OUTPUT_DIR={output.as_posix()}", *plusargs],
                                    evidence / f"golden_{stage}.log", args.timeout)
        expect = f"relu={relu_flag} tile=0 pixel=0 lane=0"
        found, line = detected(returncode, text, expect)
        report["golden_probes"].append({"stage": stage, "fault": "golden first word, lane 0, bit 0",
                                         "before": before, "after": words[0], "returncode": returncode,
                                         "expected_failure": expect, "reported": line, "detected": found})
        perf.verify_fixture(fixture, first)
        print(f"{'PASS' if found else 'FAIL'} golden {stage} corruption detection", flush=True)

    def build_and_run(name: str, text: str) -> tuple[int, str, str]:
        directory = scratch / name
        (directory / "output").mkdir(parents=True)
        mutant = directory / "tile_sequencer.v"
        mutant.write_text(text, encoding="ascii", newline="\n")
        sources = [mutant if path == frozen[0] else path for path in compiled]
        build, messages = simulate(
            [iverilog, "-g2012", "-Wall", "-s", TOP, f"-P{TOP}.NUM_CORES=1", f"-P{TOP}.TILES={tiles}",
             f"-P{TOP}.POSITIONS_PER_TAP={spec['positions_per_tap']}",
             f"-P{TOP}.ISSUE_CYCLES_PER_TILE={spec['issue_cycles_per_tile']}",
             "-o", directory / "sim.vvp", *sources, testbench], evidence / f"{name}.compile.log", args.timeout)
        if build:
            raise RuntimeError(f"{name} does not compile: {messages[-400:]}")
        returncode, output = simulate([vvp, "-N", directory / "sim.vvp", f"+VECTOR_DIR={fixture.as_posix()}",
                                       f"+OUTPUT_DIR={(directory / 'output').as_posix()}", *plusargs],
                                      evidence / f"{name}.log", args.timeout)
        return returncode, output, perf.sha256(mutant)

    try:
        returncode, text, digest = build_and_run("control_unmodified", original)
        cycles = None
        if returncode == 0:
            cycles = fused.parse_metrics(text, 1, tiles, "fused", summary["host_policy"])["totals"]["cycles"]
        report["control"] = {"returncode": returncode, "cycles": cycles, "measured_cycles": measured.pop(),
                             "source_sha256": digest}
        report["control"]["passed"] = (returncode == 0 and digest == report["frozen_sequencer_sha256"] and
                                       cycles == report["control"]["measured_cycles"])
        print(f"{'PASS' if report['control']['passed'] else 'FAIL'} unmodified control through the mutant flow", flush=True)
        for mutant in MUTANTS:
            perf.verify_fixture(fixture, first)
            returncode, text, digest = build_and_run(mutant["name"], original.replace(mutant["old"], mutant["new"]))
            found, line = detected(returncode, text, mutant["expect"])
            report["mutant_probes"].append({**mutant, "returncode": returncode, "reported": line,
                                             "source_sha256": digest, "detected": found})
            print(f"{'PASS' if found else 'FAIL'} mutant {mutant['name']}: {line}", flush=True)
        perf.verify_fixture(fixture, first)
        report["ok"] = (bool(report["control"]["passed"]) and len(report["mutant_probes"]) == len(MUTANTS) and
                        all(probe["detected"] for probe in report["golden_probes"] + report["mutant_probes"]))
    except (Exception, SystemExit) as error:
        report["error"] = f"{type(error).__name__}: {error}"
        print(f"FAULT_CHECK_ERROR {report['error']}", file=sys.stderr, flush=True)
    finally:
        perf.write_json(evidence / "summary.json", report)
    print(f"FAULT_CHECK_{'PASS' if report['ok'] else 'FAIL'} golden={len(report['golden_probes'])} "
          f"mutants={len(report['mutant_probes'])} evidence={perf.relative(evidence)}", flush=True)
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
