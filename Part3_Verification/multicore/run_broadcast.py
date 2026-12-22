#!/usr/bin/env python3
"""Measure the activation broadcast (host opcode WRITE_ALL) on the archived fixtures.

The wrapper Part2_RTL/designs/multicore/broadcast/rtl/autonomous_multicore.v
replaces the archived one. The fused per-core sequencer and the arithmetic core
are the files the archived fused measurement used. Two harnesses drive it:

  broadcast  tb/broadcast_perf_tb.v
             --input-mode broadcast  36 activation words once per group of tiles
             --input-mode resident   initial broadcast once per physical core set and job
             --input-mode legacy     the archived host procedure, 36 per tile
  fused      tb/fused_perf_tb.v, the archived harness itself; legacy only

A legacy run must reproduce every counter and readback byte of the archived
fused measurement that has the same host policy, gap and protocol setting. That
ties the new wrapper and the new harness to the previous result before any
broadcast number is trusted. Cycle-level RTL simulation only: no frequency,
power or board claim.
"""

from __future__ import annotations

import argparse
import csv
from datetime import datetime, timezone
import importlib.util
import json
from pathlib import Path
import re
import sys
import uuid

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import run_fused as fused

base = fused.base
ROOT = base.ROOT
WRAPPER = fused.DESIGNS / "broadcast/rtl/autonomous_multicore.v"
ARCHIVED_WRAPPER = fused.WRAPPER
SPEC = fused.SEQUENCERS["fused"]
SEQUENCER = SPEC["path"]
HARNESSES = {"broadcast": {"tb": HERE / "tb/broadcast_perf_tb.v", "top": "broadcast_perf_tb"},
             "fused": {"tb": fused.TB, "top": fused.TOP}}
TOP = HARNESSES["broadcast"]["top"]
HOST_POLICIES = fused.HOST_POLICIES
INPUT_MODES = {"legacy": 0, "broadcast": 1, "resident": 2}
PHASES = fused.PHASES
LOCAL_SPEC = {"busy_cycles_per_tile": 234, "issue_cycles_per_tile": 234,
              "positions_per_tap": 16, "phase_cycles_per_tile": dict(zip(PHASES, (0, 0, 0, 218, 16, 0)))}
DEFAULT_SOURCE = HERE / "results/fused-20261208/summary.json"
DEFAULT_FUSED = {"barrier": DEFAULT_SOURCE, "stream": HERE / "results/fused-stream-20261208/summary.json"}
EXTRA_FIELDS = frozenset("""input_mode write_all_commands input_words_delivered weight_words_delivered
    broadcast_targets peak_broadcast_targets""".split())
TOTAL_FIELDS = fused.TOTAL_FIELDS | EXTRA_FIELDS
CORE_FIELDS = fused.CORE_FIELDS
HOST_OPS = ("alloc_commands", "write_commands", "write_all_commands", "start_commands",
            "read_commands", "release_commands")
INPUT_POLICY = {
    "resident": "broadcast the common 36 words once to all cores in this job, retain across local reset, "
                "reload all weights on every allocation",
    "legacy": "each tile freshly loads 36 inputs and 72 weights inside the timer, one WRITE per word",
    "broadcast": "each group of tiles is allocated first; its 36 inputs are sent once by WRITE_ALL and stored "
                 "into every tile of the group in the same clock; each tile then loads its own 72 weights. "
                 "Every tile receives all 36 inputs between its own ALLOC and START, inside the timer",
}
SCHEDULES = {
    ("barrier", "resident"): "broadcast once, reuse the immutable input for subsequent complete waves",
    ("stream", "resident"): "broadcast once, reuse the immutable input on each single-core refill",
    ("barrier", "legacy"): fused.SCHEDULES["barrier"],
    ("stream", "legacy"): fused.SCHEDULES["stream"],
    ("barrier", "broadcast"): "allocate one tile per core, broadcast the inputs, then load weights and start the "
                              "cores in order; collect outputs and release after all cores in a wave complete",
    ("stream", "broadcast"): "load every tile that has an unowned core as one group (all cores at first, one "
                             "refilled core later), otherwise read and release the oldest tile as soon as its "
                             "own core is done; no wave barrier",
}


def host_plan(cores: int, tiles: int, policy: str, input_mode: str) -> dict:
    """Host transactions and delivered words; fixed by the workload and the host order."""
    if input_mode not in INPUT_MODES or policy not in HOST_POLICIES or cores < 1 or tiles < cores or tiles % cores:
        raise ValueError("Expected a known input mode and host policy with complete waves")
    deliveries = 36 * (cores if input_mode == "resident" else tiles)
    if input_mode == "legacy":
        groups = 0
    elif input_mode == "resident":
        groups = 1
    else:
        # One 36-word broadcast per wave, or the first fill plus one per refilled core.
        groups = tiles // cores if policy == "barrier" else tiles - cores + 1
    broadcast = 36 * groups
    inputs = tiles * 36 if input_mode == "legacy" else broadcast
    return {"alloc_commands": tiles, "start_commands": tiles, "read_commands": tiles * 16,
            "release_commands": tiles, "weight_writes": tiles * 72, "input_writes": inputs,
            "write_all_commands": broadcast, "write_commands": tiles * 72 + inputs - broadcast,
            "host_transactions": tiles * 91 + inputs,
            "input_words_delivered": deliveries, "weight_words_delivered": tiles * 72,
            "broadcast_targets": 0 if input_mode == "legacy" else deliveries,
            "peak_broadcast_targets": 0 if input_mode == "legacy" else cores}


def parse_metrics(text: str, cores: int, tiles: int, policy: str = "barrier", input_mode: str = "broadcast",
                  host_gap: int = 0, protocol_check: bool = False, *, local_accum: bool = False) -> dict:
    lines = text.splitlines()
    spec = LOCAL_SPEC if local_accum else SPEC
    work = fused.workload_per_tile(spec["positions_per_tap"])
    extra = [line for line in lines if line.startswith("LOCAL_ACCUM_RESULT ")]
    if local_accum:
        record = re.fullmatch(r"LOCAL_ACCUM_RESULT updates=(\d+) concurrent_reads=(\d+)", extra[0]) if len(extra) == 1 else None
        if record is None or int(record[1]) != tiles * 144:
            raise ValueError("Missing or incorrect local accumulator counters")
        work.update(pmem_writes=0, pmem_reads=0, sfu_adds=0, sfu_clears=0, sfu_relus=0)
    elif extra:
        raise ValueError("Local accumulator output supplied as a fused run")
    totals, rows = None, {}
    for line in lines:
        if not line.startswith(("BCAST_PERF_RESULT ", "BCAST_PERF_CORE ")):
            continue
        kind, *tokens = line.split()
        pairs = [token.split("=", 1) for token in tokens]
        if any(len(pair) != 2 for pair in pairs) or len({p[0] for p in pairs}) != len(pairs):
            raise ValueError(f"Malformed counter row: {line}")
        data = {key: int(value) for key, value in pairs}
        if any(value < 0 for value in data.values()):
            raise ValueError("Negative counter")
        if kind == "BCAST_PERF_RESULT":
            if totals is not None:
                raise ValueError("Duplicate result record")
            if set(data) != TOTAL_FIELDS:
                raise ValueError("Unexpected or missing total counters")
            totals = data
        else:
            if set(data) != CORE_FIELDS:
                raise ValueError("Unexpected or missing per-core counters")
            if data["core"] in rows:
                raise ValueError("Duplicate core record")
            rows[data["core"]] = data
    if lines.count(f"PASS {TOP}") != 1 or totals is None:
        raise ValueError("Missing unique testbench PASS/result")
    if any(line.startswith(f"FAIL {TOP}") for line in lines):
        raise ValueError("Testbench reported failure")
    share, waves = tiles // cores, tiles // cores
    plan = host_plan(cores, tiles, policy, input_mode)
    expected = {"cores": cores, "tiles": tiles, "waves": waves, "responses": tiles * 16,
                "raw_lanes": tiles * 128, "relu_lanes": tiles * 128,
                "host_policy": HOST_POLICIES[policy], "input_mode": INPUT_MODES[input_mode],
                "host_gap": host_gap, "host_gap_cycles": plan["host_transactions"] * host_gap,
                "positions_per_tap": spec["positions_per_tap"],
                "issue_cycles_per_tile": spec["issue_cycles_per_tile"],
                "local_commands": tiles * spec["issue_cycles_per_tile"],
                "busy_core_cycles": tiles * spec["busy_cycles_per_tile"], **plan,
                **{key: tiles * value for key, value in work.items()}}
    for key, value in expected.items():
        if totals[key] != value:
            raise ValueError(f"{key}: {totals[key]} != {value}")
    if totals["cycles"] <= 0 or totals["cycles"] != totals["host_transactions"] + totals["idle_cycles"]:
        raise ValueError("Host/idle/total cycle conservation failed")
    if sum(totals[key] for key in HOST_OPS) != totals["host_transactions"]:
        raise ValueError("Host operation counts disagree")
    if set(rows) != set(range(cores)):
        raise ValueError("Missing or extra per-core counters")
    for name, total_name in (("local_commands", "local_commands"), ("execute_commands", "execute_commands"),
                              ("busy_cycles", "busy_core_cycles"), ("array_busy_cycles", "array_busy_core_cycles"),
                              ("allocated_cycles", "allocated_core_cycles")):
        if sum(row[name] for row in rows.values()) != totals[total_name]:
            raise ValueError(f"Per-core {name} sum mismatch")
    for row in rows.values():
        if (row["local_commands"] != share * spec["issue_cycles_per_tile"] or
                row["execute_commands"] != share * 9 * spec["positions_per_tap"]):
            raise ValueError("Unequal full-tile work per core")
        if row["busy_cycles"] != share * spec["busy_cycles_per_tile"]:
            raise ValueError("Controller busy clocks differ from the pinned schedule")
        if any(row[phase] != share * clocks for phase, clocks in spec["phase_cycles_per_tile"].items()):
            raise ValueError("Controller phase clocks differ from the pinned schedule")
        if sum(row[phase] for phase in PHASES) != row["busy_cycles"]:
            raise ValueError("Controller phase clocks do not sum to busy clocks")
        if not 0 <= row["array_busy_cycles"] <= row["busy_cycles"] <= row["allocated_cycles"] <= totals["cycles"]:
            raise ValueError("Invalid per-core activity bounds")
        if not row["execute_commands"] <= row["local_commands"] <= row["busy_cycles"]:
            raise ValueError("Local issue clocks exceed autonomous controller busy clocks")
    if not 0 <= totals["multi_local_issue_cycles"] <= totals["any_local_issue_cycles"] <= totals["cycles"]:
        raise ValueError("Invalid local instruction concurrency")
    if not 1 <= totals["peak_local_issue"] <= cores:
        raise ValueError("Local issue width exceeds actual core count")
    if cores == 1 and (totals["multi_local_issue_cycles"] or totals["peak_local_issue"] != 1):
        raise ValueError("A single core claims parallel issue")
    if cores == 1 and totals["all_local_issue_cycles"] != totals["any_local_issue_cycles"]:
        raise ValueError("Single-core all/any instruction counts disagree")
    if cores > 1 and totals["all_local_issue_cycles"] > totals["multi_local_issue_cycles"]:
        raise ValueError("All-core instruction cycles exceed multicore instruction cycles")
    # A slowed host can legitimately finish one short tile before it has loaded
    # the next, so concurrency is demanded of performance runs only.
    if cores > 1 and not host_gap and not protocol_check and not totals["multi_local_issue_cycles"]:
        raise ValueError("No independently concurrent core instructions observed")
    for name in ("host_backpressure_cycles", "host_gap_cycles", "wait_done_cycles"):
        if totals[name] > totals["idle_cycles"]:
            raise ValueError(f"{name} exceeds idle cycles")
    early, overlap = totals["early_read_commands"], totals["overlapping_host_read_with_local_pmem_reads"]
    if local_accum:
        if overlap:
            raise ValueError("A local accumulator has no internal PMEM reads")
        overlap = int(record[2])
        totals.update(local_updates=int(record[1]), overlapping_host_read_with_updates=overlap)
    if early > totals["read_commands"] or overlap > totals["read_commands"]:
        raise ValueError("Early/overlapping reads exceed all host reads")
    if protocol_check:
        if policy != "barrier" or not totals["protocol_checks"]:
            raise ValueError("Requested protocol rejection tests did not execute")
        if cores > 1 and (early != waves * 16 or overlap < waves):
            raise ValueError("Concurrent host/local access validation did not execute")
        if cores == 1 and (early or overlap):
            raise ValueError("A single core cannot read ahead of itself")
    else:
        if totals["protocol_checks"]:
            raise ValueError("Protocol probes ran in a run that did not request them")
        if (policy == "barrier" or cores == 1) and (early or overlap):
            raise ValueError("Host reads preceded a barrier that must hold them")
    return {"totals": totals, "per_core": [rows[i] for i in range(cores)]}


def stage_sources(work: Path, harness: str) -> tuple[list[Path], dict]:
    spec = importlib.util.spec_from_file_location("broadcast_board_helpers", base.BOARD_HELPER)
    helper = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helper)
    paths = [p for p in helper.CORE_RTL if p != helper.SCALABLE]
    source = work / "src"
    source.mkdir()
    provenance = helper.base.integration.copy_design_sources("multicore", paths, source)
    patched, fixes = helper.patch_srams(work / "rtl_fix", source)
    compiled = [patched.get(path, source / path) for path in paths]
    # Freeze personal RTL and testbench too, so a running simulation cannot
    # silently switch to an edited implementation halfway through the matrix.
    personal = work / "personal"
    personal.mkdir()
    testbench = HARNESSES[harness]["tb"]
    rtl = [SEQUENCER, WRAPPER]
    originals = {}
    for path in [*rtl, testbench]:
        target = personal / path.name
        target.write_bytes(path.read_bytes())
        originals[base.relative(path)] = base.sha256(path)
        if path in rtl:
            compiled.append(target)
    return compiled, {"imported_design": provenance, "sram_port_fixes": fixes,
                      "original_wrapper_used": False,
                      "personal_source_sha256": originals,
                      "compile_order": [base.relative(p) for p in compiled],
                      "compiled_rtl_sha256": {base.relative(p): base.sha256(p) for p in compiled},
                      "staged_testbench": base.relative(personal / testbench.name),
                      "runner_sha256": base.sha256(Path(__file__)),
                      "fused_runner_sha256": base.sha256(Path(fused.__file__)),
                      "fixture_and_checker_sha256": base.sha256(Path(base.__file__)),
                      "helper_sha256": {base.relative(p): base.sha256(p) for p in
                          [base.BOARD_HELPER, base.BOARD_HELPER.parents[2] / "baseline/scripts/common.py",
                           ROOT / "Part4_FPGA/team/integration_sources.py"]}}


def check_unchanged_sources(source: dict, harness: str, legacy: dict, archives: list[dict]) -> dict:
    """Only the wrapper (and, for the broadcast harness, the testbench) may differ from the archive."""
    same = [SEQUENCER] + ([fused.TB] if harness == "fused" else [])
    for name, value in source["imported_design"]["sha256"].items():
        if legacy["source"]["imported_design"]["sha256"].get(name) != value:
            raise ValueError(f"Arithmetic core changed relative to the legacy baseline: {name}")
    for archive in archives:
        if archive.get("sequencer") != "fused":
            raise ValueError("A reference measurement does not use the fused sequencer")
        for name, value in source["imported_design"]["sha256"].items():
            if archive["source"]["imported_design"]["sha256"].get(name) != value:
                raise ValueError(f"Arithmetic core changed relative to the fused reference: {name}")
        for name, record in source["sram_port_fixes"].items():
            if archive["source"]["sram_port_fixes"].get(name, {}).get("patched_sha256") != record["patched_sha256"]:
                raise ValueError(f"Patched SRAM differs from the fused reference: {name}")
        for path in same:
            name = base.relative(path)
            if archive["source"]["personal_source_sha256"].get(name) != source["personal_source_sha256"][name]:
                raise ValueError(f"{name} differs from the fused reference measurement")
        # The archived wrapper must still be the file the references measured.
        name = base.relative(ARCHIVED_WRAPPER)
        if archive["source"]["personal_source_sha256"].get(name) != base.sha256(ARCHIVED_WRAPPER):
            raise ValueError("The archived wrapper changed since the fused reference measurement")
    return {"arithmetic_core_files": len(source["imported_design"]["sha256"]),
            "patched_srams": len(source["sram_port_fixes"]),
            "identical_to_fused_reference": [base.relative(p) for p in same],
            "replaced": {"archived_wrapper": {"path": base.relative(ARCHIVED_WRAPPER),
                                              "sha256": base.sha256(ARCHIVED_WRAPPER)},
                         "wrapper": {"path": base.relative(WRAPPER), "sha256": base.sha256(WRAPPER)}}}


def write_csv(path: Path, runs: list[dict]) -> None:
    fields = ["output_channels", "seed", "cores", "cycles", "speedup", "parallel_efficiency",
              "vs_legacy_single_core", "vs_legacy_same_cores", "vs_fused_single_core", "vs_fused_same_cores",
              "host_transactions", "write_all_commands", "broadcast_targets", "host_port_fraction",
              "controller_busy_fraction", "dense_mac_utilization", "busy_core_cycles", "local_commands",
              "execute_commands", "peak_local_issue", "multi_local_issue_cycles", "idle_cycles",
              "wait_done_cycles", "host_backpressure_cycles", "early_read_commands", "raw_mismatches",
              "relu_mismatches"]
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        for run in runs:
            combined = {**run["metrics"]["totals"], **run["derived"],
                        "output_channels": run["output_channels"], "seed": run["seed"],
                        "raw_mismatches": run["correctness"]["raw"]["mismatches"],
                        "relu_mismatches": run["correctness"]["relu"]["mismatches"]}
            writer.writerow({name: combined.get(name) for name in fields})


def load_fused(path: Path, policy: str, host_gap: int, protocol_check: bool) -> tuple[dict, dict]:
    """An archived run_fused.py measurement of the fused sequencer with exactly these host settings."""
    summary, runs = fused.load_reference(path, not (host_gap or protocol_check))
    requested = summary["requested"]
    if (summary.get("sequencer") != "fused" or summary.get("host_policy") != policy or
            requested.get("host_gap", 0) != host_gap or bool(requested.get("protocol_check")) != protocol_check):
        raise ValueError(f"{path} is not a fused-sequencer measurement with the same host policy, gap and protocol setting")
    return summary, runs


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--input-mode", choices=sorted(INPUT_MODES), default="broadcast")
    parser.add_argument("--harness", choices=sorted(HARNESSES), default="broadcast")
    parser.add_argument("--host-policy", choices=sorted(HOST_POLICIES), default="barrier")
    parser.add_argument("--output-channels", type=base.int_list, default=[32, 64])
    parser.add_argument("--seeds", type=base.int_list, default=[7, 23, 284])
    parser.add_argument("--cores", type=base.int_list, default=[1, 2, 4])
    parser.add_argument("--host-gap", type=int, default=0)
    parser.add_argument("--protocol-check", action="store_true")
    parser.add_argument("--legacy-baseline", type=Path, default=fused.DEFAULT_LEGACY,
                        help="passing run_perf.py summary: the original direct-command design")
    parser.add_argument("--fused-reference", type=Path,
                        help="passing run_fused.py summary of the fused sequencer with the same host policy, gap "
                             "and protocol setting. Compared with in broadcast performance runs, reproduced item "
                             "by item in legacy runs. Default for performance runs: the archived measurement")
    parser.add_argument("--source-reference", type=Path, default=DEFAULT_SOURCE,
                        help="passing run_fused.py summary whose frozen sequencer and arithmetic core must be reused")
    parser.add_argument("--iverilog-bin")
    parser.add_argument("--timeout", type=int, default=300)
    parser.add_argument("--tag", default=datetime.now(timezone.utc).strftime("broadcast-%Y%m%dT%H%M%SZ-") + uuid.uuid4().hex[:6])
    parser.add_argument("--work-root", type=Path, default=ROOT / "Part3_Verification/work/multicore_broadcast")
    parser.add_argument("--evidence-root", type=Path, default=HERE / "results")
    args = parser.parse_args(argv)
    if set(args.output_channels) - {32, 64} or set(args.cores) - {1, 2, 4} or 1 not in args.cores:
        parser.error("Use Cout=32,64 and core counts from 1,2,4 including the one-core run")
    if not 0 <= args.host_gap <= 16 or args.timeout <= 0 or not re.fullmatch(r"[A-Za-z0-9_.-]+", args.tag) or args.tag in {".", ".."}:
        parser.error("Invalid gap, timeout, or tag")
    if args.protocol_check and args.host_policy != "barrier":
        parser.error("--protocol-check scenarios are defined for the wave barrier only")
    if args.harness == "fused" and args.input_mode != "legacy":
        parser.error("The archived fused harness knows the legacy input procedure only")
    args.cores.sort()
    performance = not (args.host_gap or args.protocol_check)
    legacy_order = args.input_mode == "legacy"
    if args.fused_reference is None and performance:
        args.fused_reference = DEFAULT_FUSED[args.host_policy]
    if legacy_order and args.fused_reference is None:
        parser.error("A legacy run must name the archived fused measurement it reproduces (--fused-reference)")
    if not legacy_order and not performance and args.fused_reference is not None:
        parser.error("A broadcast validation run is compared with no archive; omit --fused-reference")
    top, testbench = HARNESSES[args.harness]["top"], HARNESSES[args.harness]["tb"]
    try:
        legacy, legacy_runs = fused.load_reference(args.legacy_baseline, False)
        source_reference, _ = load_fused(args.source_reference, "barrier", 0, False)
        reference, reference_runs = None, {}
        if args.fused_reference is not None:
            reference, reference_runs = load_fused(args.fused_reference, args.host_policy, args.host_gap,
                                                   args.protocol_check)
    except (OSError, ValueError, KeyError) as error:
        parser.error(f"Unusable comparison measurement: {error}")
    for channels in args.output_channels:
        for seed in args.seeds:
            for cores in args.cores:
                if (channels, seed, cores) not in legacy_runs or (reference is not None and
                                                                  (channels, seed, cores) not in reference_runs):
                    parser.error("Requested case is absent from a comparison measurement")
    work, evidence = (args.work_root / args.tag).resolve(), (args.evidence_root / args.tag).resolve()
    if work.exists() or evidence.exists() or work == evidence or work.is_relative_to(evidence) or evidence.is_relative_to(work):
        parser.error("Work/evidence must be separate, new directories")
    work.mkdir(parents=True)
    evidence.mkdir(parents=True)
    plan = host_plan(1, 1, "barrier", args.input_mode)
    summary = {"schema_version": 1, "created_utc": datetime.now(timezone.utc).isoformat(),
               "variant": "fused per-core hardware sequencers; one shared host transaction port with WRITE_ALL",
               "sequencer": "fused", "wrapper": "broadcast", "harness": args.harness,
               "input_mode": args.input_mode, "host_policy": args.host_policy,
               "mode": "performance" if performance else "validation",
               "measurement": "RTL cycles only; frequency and physical power not measured",
               "timing_scope": "first allocation through all input/weight transfers, local execution, final ReLU reads, releases and reset drain; initial reset excluded",
               "raw_observation": "registered diagnostic event at the required local raw-read/ReLU consume edge; no host output bandwidth credit",
               "input_policy": INPUT_POLICY[args.input_mode],
               "schedule": SCHEDULES[args.host_policy, args.input_mode],
               "pinned_per_tile": {"busy_cycles": SPEC["busy_cycles_per_tile"],
                                   "issue_cycles": SPEC["issue_cycles_per_tile"],
                                   "phase_cycles": SPEC["phase_cycles_per_tile"],
                                   "micro_operations": fused.workload_per_tile(SPEC["positions_per_tap"]),
                                   "host_transactions": plan["host_transactions"] - plan["write_all_commands"],
                                   "host_transactions_per_broadcast_group": plan["write_all_commands"],
                                   "payload_words_delivered": 72 if args.input_mode == "resident" else 108,
                                   "initial_input_words_per_core": 36 if args.input_mode == "resident" else 0},
               "geometry": base.SHAPE,
               "testbench": {"path": base.relative(testbench), "top": top},
               "comparison": {"legacy": {"path": base.relative(args.legacy_baseline), "sha256": base.sha256(args.legacy_baseline),
                                         "meaning": "original direct-command design; every micro-instruction through the host port"},
                              "fused": None if reference is None else {
                                  "path": base.relative(args.fused_reference), "sha256": base.sha256(args.fused_reference),
                                  "meaning": "fused sequencer through the archived wrapper with the same host policy, "
                                             "gap and protocol setting; every activation word written once per tile"},
                              "source": {"path": base.relative(args.source_reference), "sha256": base.sha256(args.source_reference),
                                         "meaning": "measurement whose frozen sequencer and arithmetic core are reused"},
                              "reported": performance and not legacy_order, "reproduced": legacy_order},
               "requested": {"input_mode": args.input_mode, "harness": args.harness, "host_policy": args.host_policy,
                              "output_channels": args.output_channels, "seeds": args.seeds, "cores": args.cores,
                              "host_gap": args.host_gap, "protocol_check": args.protocol_check},
               "work": base.relative(work), "evidence": base.relative(evidence),
               "fixtures": [], "runs": [], "cycles": {}, "errors": [], "ok": False}
    try:
        iverilog, vvp = base.find_tool("iverilog", args.iverilog_bin), base.find_tool("vvp", args.iverilog_bin)
        version = base.run_command([iverilog, "-V"], evidence / "logs/iverilog_version.log", cwd=ROOT, timeout=args.timeout)
        summary["simulator"] = {"iverilog": str(iverilog), "vvp": str(vvp), "version": version.splitlines()[0]}
        compiled, summary["source"] = stage_sources(work, args.harness)
        archives = [source_reference] + ([reference] if reference is not None else [])
        summary["source"]["unchanged"] = check_unchanged_sources(summary["source"], args.harness, legacy, archives)
        plusargs = [f"+HOST_GAP={args.host_gap}", f"+PROTOCOL_CHECK={int(args.protocol_check)}",
                    f"+HOST_POLICY={HOST_POLICIES[args.host_policy]}"]
        if args.harness == "broadcast":
            plusargs.append(f"+INPUT_MODE={INPUT_MODES[args.input_mode]}")
        items_compared = 0
        for channels in args.output_channels:
            tiles = channels // 8
            executables = {}
            for cores in args.cores:
                executable = work / f"cout{channels}_c{cores}.vvp"
                messages = base.run_command(
                    [iverilog, "-g2012", "-Wall", "-s", top, f"-P{top}.NUM_CORES={cores}", f"-P{top}.TILES={tiles}",
                     f"-P{top}.POSITIONS_PER_TAP={SPEC['positions_per_tap']}",
                     f"-P{top}.ISSUE_CYCLES_PER_TILE={SPEC['issue_cycles_per_tile']}",
                     "-o", executable, *compiled, work / "personal" / testbench.name],
                    evidence / f"logs/compile_cout{channels}_c{cores}.log", cwd=ROOT, timeout=args.timeout)
                if messages.strip():
                    raise ValueError(f"Compilation is not warning-free for cout{channels}_c{cores}")
                executables[cores] = executable
            for seed in args.seeds:
                fixture_dir = evidence / "fixtures" / f"cout{channels}_seed{seed}"
                fixture = base.generate_fixture(fixture_dir, channels, seed)
                summary["fixtures"].append({"directory": base.relative(fixture_dir), **fixture})
                one_core_cycles = None
                for cores in args.cores:
                    old, archived = legacy_runs[channels, seed, cores], reference_runs.get((channels, seed, cores))
                    if fixture["fixture_sha256"] != old["fixture_sha256"] or (
                            archived is not None and fixture["fixture_sha256"] != archived["fixture_sha256"]):
                        raise ValueError("New fixture differs from a comparison measurement")
                    base.verify_fixture(fixture_dir, fixture)
                    output = evidence / "runs" / f"cout{channels}_seed{seed}_c{cores}"
                    output.mkdir(parents=True)
                    text = base.run_command([vvp, "-N", executables[cores], f"+VECTOR_DIR={fixture_dir.as_posix()}",
                                             f"+OUTPUT_DIR={output.as_posix()}", *plusargs],
                                            output / "simulation.log", cwd=ROOT, timeout=args.timeout)
                    if args.harness == "fused":
                        metrics = fused.parse_metrics(text, cores, tiles, "fused", args.host_policy,
                                                      args.host_gap, args.protocol_check)
                    else:
                        metrics = parse_metrics(text, cores, tiles, args.host_policy, args.input_mode,
                                                args.host_gap, args.protocol_check)
                    base.verify_fixture(fixture_dir, fixture)
                    correctness = {stage: base.check_readback(output / f"{stage}_readback.txt", fixture_dir / f"{stage}.hex", tiles)
                                   for stage in ("raw", "relu")}
                    totals, cycles = metrics["totals"], metrics["totals"]["cycles"]
                    if cores == 1:
                        one_core_cycles = cycles
                    derived = {"speedup": one_core_cycles / cycles, "parallel_efficiency": one_core_cycles / cycles / cores,
                               "host_port_fraction": totals["host_transactions"] / cycles,
                               "controller_busy_fraction": totals["busy_core_cycles"] / (cores * cycles),
                               "local_issue_clocks_per_cycle": totals["local_commands"] / cycles,
                               "dense_conv_macs_per_cycle": fixture["dense_convolution_macs"] / cycles,
                               "dense_mac_utilization": fixture["dense_convolution_macs"] / (cores * fused.PES_PER_CORE * cycles),
                               "issued_array_macs": totals["execute_commands"] * fused.PES_PER_CORE}
                    if performance:
                        # Validation runs count deliberate gaps and probe edges,
                        # so they are never compared with performance archives.
                        derived.update({
                            "vs_legacy_single_core": legacy_runs[channels, seed, 1]["metrics"]["totals"]["cycles"] / cycles,
                            "vs_legacy_same_cores": old["metrics"]["totals"]["cycles"] / cycles})
                        if not legacy_order:
                            fused_totals = archived["metrics"]["totals"]
                            derived.update({
                                "vs_fused_single_core": reference_runs[channels, seed, 1]["metrics"]["totals"]["cycles"] / cycles,
                                "vs_fused_same_cores": fused_totals["cycles"] / cycles,
                                "cycles_saved_vs_fused": fused_totals["cycles"] - cycles,
                                "host_transactions_saved_vs_fused": fused_totals["host_transactions"] - totals["host_transactions"]})
                    result = {"output_channels": channels, "seed": seed, "fixture_sha256": fixture["fixture_sha256"],
                              "directory": base.relative(output), "metrics": metrics, "derived": derived,
                              "correctness": correctness, "ok": True}
                    if legacy_order:
                        result["harness_equivalence"] = fused.harness_equivalence(metrics, correctness, archived)
                        items_compared += result["harness_equivalence"]["items_compared"]
                    # The schedule is data independent: a seed may not change it.
                    previous = summary["cycles"].setdefault(f"cout{channels}", {}).setdefault(f"c{cores}", cycles)
                    if previous != cycles:
                        raise ValueError(f"Cycle count depends on the data: {previous} != {cycles}")
                    summary["runs"].append(result)
                    base.write_json(output / "metrics.json", result)
                    print(f"BCAST_OK harness={args.harness} input={args.input_mode} policy={args.host_policy} cout={channels} "
                          f"seed={seed} cores={cores} cycles={cycles} scaling={derived['speedup']:.4f} mismatches=0", flush=True)
                    base.write_json(evidence / "summary.json", summary)
        if legacy_order:
            summary["reproduction"] = {"archived_measurement": base.relative(args.fused_reference),
                                       "runs": len(summary["runs"]), "items_compared": items_compared,
                                       "identical": True}
        summary["ok"] = len(summary["runs"]) == len(args.output_channels) * len(args.seeds) * len(args.cores)
    except (Exception, SystemExit) as error:
        summary["errors"].append(f"{type(error).__name__}: {error}")
        print(f"BCAST_ERROR {summary['errors'][-1]}", file=sys.stderr, flush=True)
    finally:
        base.write_json(evidence / "summary.json", summary)
        write_csv(evidence / "summary.csv", summary["runs"])
    print(f"BCAST_{'PASS' if summary['ok'] else 'FAIL'} runs={len(summary['runs'])} evidence={base.relative(evidence)}", flush=True)
    return 0 if summary["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
