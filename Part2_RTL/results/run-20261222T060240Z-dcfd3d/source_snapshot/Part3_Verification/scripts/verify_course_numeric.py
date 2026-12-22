"""Exhaustive S4/U4 by S4 arithmetic and public-core numeric boundary checks.

Synthetic directed verification of the current inst-bus core/corelet, not VGG
accuracy or real-layer evidence. Standalone PE/SFU checks cover signed-32 math;
current corelet checks additionally cover signed-32 wrapping before ReLU.
"""

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import sys
import uuid

from Part3_Verification.sim_tools import VerificationFailure, locate_tools, run_tool, write_json, read_filelist

ROOT = Path(__file__).resolve().parents[2]
BASES = (0, 1, -1, 2147483647, -2147483648, 2147483600, -2147483600)
WEIGHTS = (-8, -1, 0, 1, 7, -7, 3, -3)
SFU_SOURCE = (2147483647, -2147483648, 0, -1, 1, 2147483646, -2147483647, 12345678)
SFU_DESTINATION = (1, -1, 0, 1, -1, 2, -2, -12345678)
WRAP_SOURCE = (2147483647, -2147483648, 2147483640, -2147483640, -10, 10, 0, 123)
WRAP_DESTINATION = (1, -1, 20, -20, 5, -20, 0, -123)


def signed(value, bits):
    value &= (1 << bits) - 1
    return value - (1 << bits) if value & (1 << (bits - 1)) else value


def hex_value(token, width):
    if not re.fullmatch(r"[0-9a-fA-F]{" + str(width) + r"}", token):
        raise VerificationFailure(f"unknown/malformed numeric result: {token}", kind="unknown")
    return int(token, 16)


def read_rows(path, expected_count, fields):
    if not path.is_file():
        raise VerificationFailure(f"missing numeric trace: {path}", kind="completion")
    rows = [line.split() for line in path.read_text(encoding="ascii").splitlines()]
    if len(rows) != expected_count or any(len(row) != fields for row in rows):
        raise VerificationFailure(f"numeric trace count/field mismatch: {path}", kind="completion")
    return rows


def check_pe(path):
    rows = read_rows(path, 16 * 16 * len(BASES), 5)
    index = 0
    for a in range(16):
        for w in range(16):
            for base in BASES:
                row = rows[index]
                if tuple(map(int, row[:3])) != (a, w, base):
                    raise VerificationFailure(f"PE trace order mismatch at {index}", kind="comparison")
                observed = tuple(signed(hex_value(token, 8), 32) for token in row[3:])
                expected = tuple(signed(base + activation * signed(w, 4), 32)
                                 for activation in (signed(a, 4), a))
                if observed != expected:
                    raise VerificationFailure(f"PE mismatch a={a}, w={w}, base={base}: {observed} != {expected}",
                                              kind="comparison")
                index += 1
    return {"encoding_pairs_per_mode": 256, "modes": 2, "psum_inputs_per_pair": len(BASES),
            "pe_scalar_results": index * 2, "all_7_8_15_activation_encodings_included": True}


def check_core(path):
    rows = read_rows(path, 16 * 3, 4)
    for index, row in enumerate(rows):
        a, phase = divmod(index, 3)
        if tuple(map(int, row[:2])) != (a, phase):
            raise VerificationFailure(f"core numeric order mismatch at {index}", kind="comparison")
        for mode in range(2):
            word = hex_value(row[2+mode], 64)
            activation = signed(a, 4) if mode == 0 else a
            for lane, weight in enumerate(WEIGHTS):
                expected = 8 * activation * weight * (1 if phase == 0 else 2)
                if phase == 2:
                    expected = max(0, expected)
                observed = signed(word >> (32*lane), 32)
                if observed != expected:
                    raise VerificationFailure(f"core numeric mismatch a={a}, phase={phase}, mode={mode}, lane={lane}",
                                              kind="comparison")
    return {"public_core_modes": 2, "activation_encodings": 16, "read_vectors_per_mode": len(rows),
            "core_interface": "inst[33:0], inst_relu, D_xmem, ofifo_valid, sfp_out",
            "core_psum_bits": 32,
            "core_scalar_results": len(rows) * 8 * 2,
            "stages": ["L1", "L0", "array", "OFIFO", "psum SRAM", "SFU accumulation", "SFU ReLU"]}


def check_sfu(path):
    rows = read_rows(path, 3 * 8, 3)
    for index, row in enumerate(rows):
        phase, lane = divmod(index, 8)
        if tuple(map(int, row[:2])) != (phase, lane):
            raise VerificationFailure(f"SFU trace order mismatch at {index}", kind="comparison")
        expected = signed(SFU_SOURCE[lane] + (SFU_DESTINATION[lane] if phase != 1 else 0), 32)
        if phase != 0:
            expected = max(0, expected)
        if signed(hex_value(row[2], 8), 32) != expected:
            raise VerificationFailure(f"SFU mismatch phase={phase}, lane={lane}", kind="comparison")
    return {"sfu_scalar_results": len(rows), "phases": ["wrapping_add", "source_relu", "wrapped_add_relu"]}


def check_wrap(path):
    rows = read_rows(path, 3 * 8, 3)
    for index, row in enumerate(rows):
        phase, lane = divmod(index, 8)
        if tuple(map(int, row[:2])) != (phase, lane):
            raise VerificationFailure(f"32-bit trace order mismatch at {index}", kind="comparison")
        expected = signed(WRAP_SOURCE[lane] + (WRAP_DESTINATION[lane] if phase else 0), 32)
        if phase == 2:
            expected = max(0, expected)
        if signed(hex_value(row[2], 8), 32) != expected:
            raise VerificationFailure(f"corelet wrap/ReLU mismatch phase={phase}, lane={lane}", kind="comparison")
    return {"corelet_wrap32_scalar_results": len(rows), "corelet_wrap32_phases":
            ["signed_input", "wrapping_add", "wrap_then_relu"]}


def simulate(directory, tools, commands, timeout, injected=False):
    label = "injected" if injected else "numeric"
    (directory / f"{label}.tcl").write_text("run all\nquit\n", encoding="ascii")
    argv = [tools["xsim"], "numeric_sim", "--tclbatch", f"{label}.tcl", "--wdb", f"{label}.wdb",
            "--log", f"{label}.xsim.log"]
    if injected:
        argv += ["--testplusarg", "INJECT_MISMATCH=1", "--testplusarg", "TRACE_PREFIX=fault-"]
    output = run_tool(argv, directory, f"{label}.console.log", timeout, commands)
    if not re.search(r"COURSE_NUMERIC_PASS pe_cases=1792 modes=2 core_vectors=48 sfu_values=24 wrap_values=24", output):
        raise VerificationFailure("missing numeric completion marker", kind="completion")
    if injected:
        raise VerificationFailure("numeric injected mismatch unexpectedly passed", kind="harness")
    return {**check_pe(directory / "pe.trace.txt"), **check_core(directory / "core.trace.txt"),
            **check_sfu(directory / "sfu.trace.txt"), **check_wrap(directory / "wrap.trace.txt")}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--vivado-bin")
    parser.add_argument("--sim-timeout", type=int, default=90)
    parser.add_argument("--check-failure-paths", action="store_true")
    parser.add_argument("--work-root", type=Path, default=ROOT / "Part3_Verification/work/numeric")
    args = parser.parse_args(argv)
    directory = args.work_root.resolve() / ("run-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
                                                 + "-" + uuid.uuid4().hex[:6])
    directory.mkdir(parents=True)
    summary = {"status": "RUNNING", "scope": "synthetic signed/unsigned course arithmetic, no model accuracy claim",
               "directory": str(directory), "commands": [], "failure_path_checks": [],
               "invocation": [sys.executable, "-m", "Part3_Verification.scripts.verify_course_numeric", *(argv if argv is not None else sys.argv[1:])],
               "python": sys.version}
    print(f"Artifacts: {directory}", flush=True)
    code = 0
    sources = read_filelist(ROOT / "Part3_Verification/filelists/course_numeric.f", ROOT)
    hashed_sources = [*sources, ROOT / "Part3_Verification/filelists/course_numeric.f", Path(__file__).resolve(), ROOT / "Part3_Verification/sim_tools.py"]
    try:
        summary["source_sha256"] = {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in hashed_sources}
        tools = locate_tools(args.vivado_bin)
        commands = summary["commands"]
        summary["simulator_version"] = run_tool([tools["xvlog"], "--version"], directory, "version.log", 30, commands).strip()
        run_tool([tools["xvlog"], "--sv", *sources], directory, "compile.log", 90, commands)
        run_tool([tools["xelab"], "work.tb_course_numeric", "-s", "numeric_sim", "--debug", "all", "--mt", "off"],
                 directory, "elaborate.log", 180, commands)
        summary["result"] = simulate(directory, tools, commands, args.sim_timeout)
        if args.check_failure_paths:
            try:
                simulate(directory, tools, commands, args.sim_timeout, injected=True)
            except VerificationFailure as error:
                output = (directory / "injected.console.log").read_text(encoding="utf-8", errors="replace")
                if "NUMERIC_INJECTED_MISMATCH" not in output or "NUMERIC_PE_MISMATCH" not in output:
                    raise VerificationFailure("numeric mismatch probe failed for unrelated reason", kind="harness")
                summary["failure_path_checks"].append({"probe": "injected_mismatch", "status": "PASS_EXPECTED_FAILURE",
                                                        "runner_exit_code": error.exit_code,
                                                        "tool_exit_code": commands[-1].get("returncode")})
            else:
                raise VerificationFailure("numeric mismatch probe falsely passed", kind="harness")
            lines = (directory / "pe.trace.txt").read_text(encoding="ascii").splitlines()
            probes = {"truncated": (lines[:-1], "completion"),
                      "unknown_x": ([lines[0][:-1] + "x", *lines[1:]], "unknown"),
                      "unknown_z": ([lines[0][:-1] + "z", *lines[1:]], "unknown")}
            for label, (bad_lines, kind) in probes.items():
                path = directory / f"{label}.trace.txt"
                path.write_text("\n".join(bad_lines) + "\n", encoding="ascii")
                try:
                    check_pe(path)
                except VerificationFailure as error:
                    if error.kind != kind:
                        raise VerificationFailure(f"unexpected {label} failure kind", kind="harness")
                    summary["failure_path_checks"].append({"probe": label, "status": "PASS_EXPECTED_FAILURE",
                                                            "runner_exit_code": error.exit_code, "kind": kind})
                else:
                    raise VerificationFailure(f"{label} trace falsely passed", kind="harness")
        summary["status"] = "PASS"
    except VerificationFailure as error:
        code = error.exit_code
        summary.update(status="FAIL", failure={"kind": error.kind, "message": str(error), "detail": error.detail})
    except (OSError, ValueError, KeyError, TypeError) as error:
        code = 2
        summary.update(status="FAIL", failure={"kind": "setup_or_reference", "message": str(error)})
    if "source_sha256" in summary:
        summary["source_sha256_after"] = {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in hashed_sources}
        summary["source_snapshot_stable"] = summary["source_sha256"] == summary["source_sha256_after"]
        if not summary["source_snapshot_stable"]:
            code = 3
            summary.update(status="FAIL", failure={"kind": "source_changed", "message": "numeric source changed during run"})
    summary["returncode"] = code
    write_json(directory / "summary.json", summary)
    write_json(args.work_root.resolve() / "latest.json", {"directory": str(directory), "status": summary["status"], "returncode": code})
    print(f"{summary['status']} exit={code}; summary={directory / 'summary.json'}", flush=True)
    if "failure" in summary:
        print(json.dumps(summary["failure"], ensure_ascii=False), flush=True)
    else:
        print(json.dumps(summary["result"], ensure_ascii=False), flush=True)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
