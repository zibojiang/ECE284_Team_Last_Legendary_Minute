#!/usr/bin/env python3
"""Out-of-context synthesis check and cost reports for one per-core sequencer.

Step 1 runs the unchanged synthesis_check.tcl (latches, black boxes, LUT loops)
on frozen sources staged exactly as run_fused.py stages them. Step 2 opens the
checkpoint it wrote and adds per-instance utilization and post-synthesis timing.
A netlist that step 1 rejects fails the run: its size and the finding are kept,
step 2 is skipped, because timing through a combinational loop means nothing.

Nothing is placed or routed. The timing figures are estimates on an unplaced
netlist, useful only to compare the fused and the staged controller under one
script; they are not an achieved frequency.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import run_fused as fused

base = fused.base
ROOT = base.ROOT
CHECK_TCL = HERE / "synthesis_check.tcl"
REPORT_TCL = HERE / "synthesis_reports.tcl"
DEFAULT_VIVADO = Path("F:/Vivado/Vivado/2018.3/bin/vivado.bat")
TOTAL_ROWS = {"Slice LUTs": "slice_luts", "LUT as Logic": "lut_as_logic", "LUT as Memory": "lut_as_memory",
              "Slice Registers": "slice_registers", "Register as Latch": "register_as_latch",
              "Block RAM Tile": "block_ram_tiles", "DSPs": "dsps"}


def table_rows(text: str) -> list[list[str]]:
    return [[cell.strip() for cell in line.strip().strip("|").split("|")]
            for line in text.splitlines() if line.startswith("|")]


def parse_totals(text: str) -> dict:
    totals = {}
    for row in table_rows(text):
        name = row[0].rstrip("*").strip()
        if name in TOTAL_ROWS and len(row) > 1 and re.fullmatch(r"[0-9.]+", row[1]):
            if TOTAL_ROWS[name] in totals:
                raise ValueError(f"Duplicate utilization row: {name}")
            totals[TOTAL_ROWS[name]] = float(row[1]) if "." in row[1] else int(row[1])
    if set(totals) != set(TOTAL_ROWS.values()):
        raise ValueError("Utilization report lacks an expected total")
    return totals


def parse_hierarchy(text: str) -> list[dict]:
    rows = table_rows(text)
    headers = [index for index, row in enumerate(rows) if row and row[0] == "Instance"]
    if len(headers) != 1:
        raise ValueError("Hierarchical utilization report has no unique table")
    names = [re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_") for name in rows[headers[0]]]
    records = []
    for row in rows[headers[0] + 1:]:
        if len(row) != len(names):
            raise ValueError("Malformed hierarchical utilization row")
        records.append({name: int(value) if re.fullmatch(r"[0-9]+", value) else value
                        for name, value in zip(names, row)})
    return records


def loop_alerts(text: str) -> list[str]:
    """Description line of every LUTLP-1 violation in a report_drc file."""
    lines = text.splitlines()
    return [lines[index + 2].strip()[:900] for index, line in enumerate(lines)
            if line.startswith("LUTLP-1#") and index + 2 < len(lines)]


def run_vivado(vivado: Path, script: Path, arguments: list, log: Path, cwd: Path, timeout: int) -> tuple[list, int]:
    command = [str(vivado), "-mode", "batch", "-nojournal", "-nolog", "-notrace",
               "-source", script.as_posix(), "-tclargs", *[str(item) for item in arguments]]
    result = subprocess.run(command, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, encoding="utf-8", errors="replace", timeout=timeout)
    log.write_text(result.stdout + f"\nEXIT_CODE: {result.returncode}\n", encoding="utf-8")
    return command, result.returncode


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--sequencer", choices=sorted(fused.SEQUENCERS), default="fused")
    parser.add_argument("--cores", type=int, choices=(1, 2, 4), default=1)
    parser.add_argument("--evidence", type=Path, required=True, help="new evidence directory")
    parser.add_argument("--tag", required=True, help="new work directory name")
    parser.add_argument("--work-root", type=Path, default=ROOT / "Part3_Verification/work/fused_synthesis")
    parser.add_argument("--vivado", type=Path, default=DEFAULT_VIVADO)
    parser.add_argument("--timeout", type=int, default=3600)
    args = parser.parse_args(argv)
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", args.tag) or args.tag in {".", ".."} or args.timeout <= 0:
        parser.error("Invalid tag or timeout")
    work, evidence = (args.work_root / args.tag).resolve(), args.evidence.resolve()
    if work.exists() or evidence.exists() or work == evidence or work.is_relative_to(evidence) or evidence.is_relative_to(work):
        parser.error("Work/evidence must be separate, new directories")
    if not args.vivado.is_file():
        parser.error("Cannot locate Vivado; use --vivado")
    work.mkdir(parents=True)
    evidence.mkdir(parents=True)
    summary = {"ok": False, "sequencer": args.sequencer, "cores": args.cores,
               "scope": "Vivado out-of-context synthesis; no placement, routing, achieved-frequency, "
                        "power, or board validation",
               "started_utc": datetime.now(timezone.utc).isoformat(),
               "work": base.relative(work), "evidence": base.relative(evidence),
               "scripts": {base.relative(path): base.sha256(path) for path in (CHECK_TCL, REPORT_TCL, Path(__file__))},
               "errors": []}
    try:
        compiled, source = fused.stage_sources(work, args.sequencer)
        source_list = work / "sources.txt"
        source_list.write_text("".join(path.as_posix() + "\n" for path in compiled), encoding="ascii", newline="\n")
        command, code = run_vivado(args.vivado, CHECK_TCL, [source_list.as_posix(), evidence.as_posix(),
                                                            work.as_posix(), args.cores],
                                   evidence / "vivado.log", work, args.timeout)
        base.write_json(evidence / "source-and-command.json", {"command": command, "exit_code": code, "source": source})
        if not (evidence / "synthesis_metrics.json").is_file():
            raise RuntimeError("Synthesis did not complete; see vivado.log")
        # The check script writes its metrics before it rejects a structural
        # finding, so a rejected netlist still leaves its size and the finding.
        metrics = json.loads((evidence / "synthesis_metrics.json").read_text(encoding="utf-8"))
        summary.update({
            "part": metrics["part"], "synthesis": metrics,
            "utilization": {"total": parse_totals((evidence / "utilization.rpt").read_text(encoding="utf-8", errors="replace"))},
            "current_personal_rtl_matches_frozen_inputs": {
                name: base.sha256(ROOT / name) == digest for name, digest in source["personal_source_sha256"].items()
                if not name.endswith("_tb.v")}})
        findings = {name: metrics[name] for name in ("latch_cells", "black_boxes", "lutlp1_violations") if metrics[name]}
        if code or findings:
            summary["structural_findings"] = {
                **findings, "report": "combinational_loops.rpt",
                "loop_alerts": loop_alerts((evidence / "combinational_loops.rpt").read_text(encoding="utf-8", errors="replace"))}
            raise RuntimeError(f"Structural check rejected the netlist: {findings or 'see vivado.log'}; "
                               "per-instance cost and timing reports were not produced")
        report_command, code = run_vivado(args.vivado, REPORT_TCL, [(work / "synthesis.dcp").as_posix(), evidence.as_posix()],
                                          evidence / "vivado-reports.log", work, args.timeout)
        summary["report_command"] = report_command
        if code:
            raise RuntimeError("Cost reports failed; see vivado-reports.log")
        timing = json.loads((evidence / "timing_metrics.json").read_text(encoding="utf-8"))
        hierarchy = parse_hierarchy((evidence / "utilization_hierarchical.rpt").read_text(encoding="utf-8", errors="replace"))
        controllers = [row for row in hierarchy if str(row["module"]).startswith("tile_sequencer")]
        if len(controllers) != args.cores:
            raise ValueError("Per-instance report does not list one sequencer per core")
        for name in ("worst_setup_path", "worst_setup_path_from_sequencer", "worst_setup_path_to_sequencer"):
            path = timing[name]
            if path is not None:
                path["estimated_fmax_mhz"] = 1000.0 / (timing["clock_period_ns"] - path["slack_ns"])
        summary["utilization"].update({"top": hierarchy[0], "sequencers": controllers})
        summary.update({
            "post_synthesis_timing_estimate": timing,
            "limitations": [
                "Host input and output ports have no external timing delays; only register-to-register paths are timed.",
                "Timing is estimated on an unplaced, unrouted netlist without clock skew: an indicator for "
                "comparing controllers under one script, not an achieved Fmax.",
                f"This run synthesized NUM_CORES={args.cores} only; behaviour at every core count is assessed by RTL simulation.",
                "The sequencer cost includes its 261 diagnostic raw-observation registers.",
            ]})
        summary["ok"] = (metrics["out_of_context_synthesis_completed"] is True and metrics["latch_cells"] == 0 and
                         metrics["black_boxes"] == 0 and metrics["lutlp1_violations"] == 0 and
                         all(summary["current_personal_rtl_matches_frozen_inputs"].values()))
    except (Exception, SystemExit) as error:
        summary["errors"].append(f"{type(error).__name__}: {error}")
        print(f"FUSED_SYNTHESIS_ERROR {summary['errors'][-1]}", file=sys.stderr, flush=True)
    finally:
        summary["finished_utc"] = datetime.now(timezone.utc).isoformat()
        summary["reports"] = {path.name: base.sha256(path) for path in sorted(evidence.iterdir())
                              if path.name != "summary.json"}
        base.write_json(evidence / "summary.json", summary)
    print(f"FUSED_SYNTHESIS_{'PASS' if summary['ok'] else 'FAIL'} sequencer={args.sequencer} cores={args.cores} "
          f"evidence={base.relative(evidence)}", flush=True)
    return 0 if summary["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
