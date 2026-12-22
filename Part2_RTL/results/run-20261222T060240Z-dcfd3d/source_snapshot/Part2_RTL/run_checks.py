"""Compile/elaborate Part2 and run bounded SRAM, core, and current-model checks.

Uses the existing team's Windows Job Object process helper and integer/reference
validators. No training, synthesis, Quartus, remote access, or Git mutations.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import re
import shutil
import sys
from pathlib import Path
from uuid import uuid4
import xml.etree.ElementTree as ET
import zipfile

PART = Path(__file__).resolve().parent
ROOT = PART.parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT))
from Part3_Verification.sim_tools import VerificationFailure, locate_tools, read_filelist, run_tool, write_json
from Part3_Verification.scripts.verify_course_numeric import simulate as simulate_numeric
from Part3_Verification.scripts.run_template_tb import DEFAULT_VECTORS

# Git's 2026 WK7 source blob uses LF. Accept CRLF checkouts, but no other edits.
# Keep sha() below byte-exact for all run snapshots and input manifests.
HW7_LF_SHA256 = "fb969e80d9706b63d518501d04ade58ef3e4aa59771eafe1b6f6205e00aa4669"
HW7_SOURCE_RECORD = PART / "provenance/wk7_sram_2026.json"


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def check(condition, message):
    if not condition:
        raise VerificationFailure(message, kind="acceptance")


def verify_hw7_source(path, record_path=HW7_SOURCE_RECORD):
    """Verify pinned course content without changing the source on disk.

    Only CRLF is mapped to LF. Spaces, BOM, bare CR, comments, logic and EOF
    changes remain detectable. Raw-byte hashes are still retained for provenance.
    """
    raw = Path(path).read_bytes()
    canonical = raw.replace(b"\r\n", b"\n")
    actual = hashlib.sha256(canonical).hexdigest()
    record_bytes = Path(record_path).read_bytes()
    record = json.loads(record_bytes.decode("utf-8"))
    check(record["reference"]["canonical_lf_sha256"] == HW7_LF_SHA256,
          "HW7 provenance record differs from pinned 2026 source digest")
    check(actual == HW7_LF_SHA256,
          f"HW7 source differs from verified 2026 WK7 content after CRLF-to-LF normalization: {actual}")
    return {
        "reference": record["reference"],
        "provenance_record": "Part2_RTL/provenance/wk7_sram_2026.json",
        "provenance_record_sha256": hashlib.sha256(record_bytes).hexdigest(),
        "actual_raw_sha256": hashlib.sha256(raw).hexdigest(),
        "actual_canonical_lf_sha256": actual,
        "expected_canonical_lf_sha256": HW7_LF_SHA256,
        "normalization": "CRLF-to-LF only; every other byte preserved",
        "crlf_pairs": raw.count(b"\r\n"),
        "raw_bytes": len(raw), "canonical_bytes": len(canonical),
        "content_matches_2026_source": True,
        "byte_identical_to_observed_2026_checkout":
            hashlib.sha256(raw).hexdigest() == record["reference"]["observed_checkout_raw_sha256"],
        "instances": {"core": {"xmem": 1, "pmem": 8}},
    }


def resolve_requirements(root, explicit=None):
    """Support the renamed document without silently choosing between two copies."""
    if explicit is not None:
        path = Path(explicit).resolve()
        check(path.is_file(), f"Requirements document not found: {path}")
        return path
    names = ("ECE 284 Final Project Requirements.docx", "ECE 284 Final Project要求.docx")
    found = [Path(root) / name for name in names if (Path(root) / name).is_file()]
    check(len(found) == 1,
          "Expected exactly one current/legacy requirements document; use --requirements PATH explicitly")
    return found[0]


def run_tb(run, tools, commands, snapshot, label, marker, injected=False):
    (run / f"{label}.tcl").write_text("run all\nquit\n", encoding="ascii")
    args = [tools["xsim"], snapshot, "--tclbatch", f"{label}.tcl", "--log", f"{label}.xsim.log",
            "--wdb", f"{label}.wdb"]
    if injected:
        args += ["--testplusarg", "INJECT_EXPECTED_ERROR=1"]
    output = run_tool(args, run, f"{label}.console.log", 120, commands)
    matches = re.findall(r"(?m)^" + re.escape(marker) + r" (.*)$", output)
    check(len(matches) == 1, f"Missing/duplicate completion marker {marker}")
    return {k: int(v) for k, v in re.findall(r"(\w+)=(\d+)", matches[0])}


def expected_failure(run, commands, action, log_name, required, forbidden):
    start = len(commands)
    try:
        action()
    except VerificationFailure as exc:
        log = (run / log_name).read_text(encoding="utf-8", errors="replace")
        check(len(commands) > start and not commands[-1].get("timed_out"), "Negative check did not reach simulator")
        check(all(token in log for token in required) and forbidden not in log,
              "Expected failure occurred for the wrong reason")
        return {"status": "PASS_EXPECTED_FAILURE", "native_exit": commands[-1].get("returncode"),
                "checked_log": log_name, "detected_by": exc.kind}
    raise VerificationFailure("Negative check falsely passed", kind="harness")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--vivado-bin", help="Vivado bin directory containing xvlog/xelab/xsim")
    parser.add_argument("--vectors", type=Path, default=DEFAULT_VECTORS,
                        help="Current course-template vectors; all samples and both naming schemes")
    parser.add_argument("--requirements", type=Path, help="Explicit requirements DOCX")
    args = parser.parse_args(argv)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid4().hex[:6]
    run = PART / "work" / ("run-" + stamp)
    run.mkdir(parents=True, exist_ok=False)
    report = PART / "results" / ("run-" + stamp)
    commands = []
    result = {"status": "RUNNING", "scope": "Current instruction-interface core/corelet and HW7 SRAM",
              "run_directory": str(run), "commands": commands, "tests": {}, "negative_checks": [],
              "limitations": ["Simulation and source checks do not replace Quartus or board validation",
                              "Vectors identify an existing Part1 export; training is not rerun"],
              "invocation": [sys.executable, str(Path(__file__)), *(argv if argv is not None else sys.argv[1:])]}
    tracked, before, protected = [], {}, {}
    code = 0
    print(f"Part2 run directory: {run}", flush=True)
    try:
        core_sources = read_filelist(PART / "filelists/core.f", ROOT)
        corelet_sources = read_filelist(PART / "filelists/corelet.f", ROOT)
        numeric_sources = read_filelist(ROOT / "Part3_Verification/filelists/course_numeric.f", ROOT)
        benches = [PART / "tb/tb_hw7_sram.sv", ROOT / "Part3_Verification/core_tb.v"]
        dependencies = [Path(__file__), HW7_SOURCE_RECORD, ROOT / "Part3_Verification/sim_tools.py",
                        ROOT / "Part3_Verification/scripts/verify_course_numeric.py",
                        ROOT / "Part3_Verification/scripts/run_template_tb.py",
                        ROOT / "Part3_Verification/scripts/gen_template_vectors.py",
                        PART / "filelists/core.f", PART / "filelists/corelet.f",
                        ROOT / "Part3_Verification/filelists/course_numeric.f"]
        tracked = sorted(set(core_sources + corelet_sources + numeric_sources + benches + dependencies))
        before = {p.relative_to(ROOT).as_posix(): sha(p) for p in tracked}
        result["source_sha256"] = before
        vectors = args.vectors.resolve()
        protected = {str(p): sha(p) for p in vectors.rglob("*") if p.is_file()}
        check(bool(protected), f"No vectors found: {vectors}")
        tools = locate_tools(args.vivado_bin)
        result["hw7_source"] = verify_hw7_source(PART / "rtl/sram_32b_w2048.v")
        check({p.stem for p in corelet_sources} == {"corelet", "ws_pe", "ws_array", "l0", "ofifo", "sfu"},
              "Invalid SRAM-free corelet closure")
        doc = resolve_requirements(ROOT, args.requirements)
        protected[str(doc)] = sha(doc)
        ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
        with zipfile.ZipFile(doc) as z:
            xml = ET.fromstring(z.read("word/document.xml"))
        paragraphs = ["".join(t.text or "" for t in p.findall(".//w:t", ns)) for p in xml.findall(".//w:body/w:p", ns)]
        start = next(i for i, p in enumerate(paragraphs) if p.strip().startswith("Part2."))
        end = next(i for i in range(start, len(paragraphs)) if "Measure of success:" in paragraphs[i])
        result["requirements"] = {"path": str(doc), "sha256": sha(doc), "part2_text": paragraphs[start:end+1]}
        result["tool_version"] = run_tool([tools["xvlog"], "--version"], run, "version.log", 30, commands).strip()
        for label, sources, top in (("core", core_sources, "core"), ("corelet", corelet_sources, "corelet")):
            folder = run / label
            folder.mkdir()
            run_tool([tools["xvlog"], *sources], folder, "compile.log", 120, commands)
            run_tool([tools["xelab"], "work." + top, "-s", label + "_sim", "--debug", "typical", "--mt", "off"],
                     folder, "elaborate.log", 180, commands)
            result["tests"][label] = "VERILOG2001_COMPILE_AND_ELABORATE_PASS"
        print("PASS current core/corelet Verilog-2001 compilation and elaboration", flush=True)
        run_tool([tools["xvlog"], "--sv", *numeric_sources, PART / "tb/tb_hw7_sram.sv"], run, "compile.log", 120, commands)
        for top, snapshot in (("tb_hw7_sram", "part2_sram_sim"), ("tb_course_numeric", "numeric_sim")):
            run_tool([tools["xelab"], "work." + top, "-s", snapshot, "--debug", "typical", "--mt", "off"],
                     run, f"elaborate-{top}.log", 180, commands)
        result["tests"]["sram"] = run_tb(run, tools, commands, "part2_sram_sim", "sram", "PART2_SRAM_PASS")
        result["negative_checks"].append(expected_failure(run, commands,
            lambda: run_tb(run, tools, commands, "part2_sram_sim", "sram-negative", "PART2_SRAM_PASS", injected=True),
            "sram-negative.console.log", ["PART2_SRAM_INJECTED_EXPECTED_ERROR", "PART2_SRAM_NARROW_MISMATCH"], "PART2_SRAM_PASS"))
        result["tests"]["signed_unsigned_numeric"] = simulate_numeric(run, tools, commands, 120)
        result["negative_checks"].append(expected_failure(run, commands,
            lambda: simulate_numeric(run, tools, commands, 120, injected=True),
            "injected.console.log", ["NUMERIC_INJECTED_MISMATCH", "NUMERIC_PE_MISMATCH"], "COURSE_NUMERIC_PASS"))
        print("PASS SRAM and current-core signed/unsigned numeric checks, including injected failures", flush=True)
        command = [sys.executable, "-B", str(ROOT / "Part3_Verification/scripts/run_template_tb.py"),
                   "--vectors", str(vectors), "--work-root", str(run / "template"),
                   "--evidence-root", str(run / "template-evidence")]
        if args.vivado_bin:
            command += ["--vivado-bin", args.vivado_bin]
        run_tool(command, ROOT, str(run / "template.console.log"), 900, commands)
        summaries = list((run / "template").glob("run-*/summary.json"))
        check(len(summaries) == 1, "Expected one current-course regression summary")
        template = json.loads(summaries[0].read_text(encoding="utf-8"))
        check(template["status"] == "PASS", "Current course regression failed")
        result["tests"]["course_template"] = {"status": template["status"], "cases": len(template["cases"]),
            "simulators": template["simulators"], "summary": str(summaries[0].relative_to(run))}
        print(f"PASS course-template regression: {len(template['cases'])} cases", flush=True)
        result["status"] = "PASS"
    except KeyboardInterrupt:
        code = 130
        result.update(status="ABORTED", failure={"type": "KeyboardInterrupt", "message": "Interrupted"})
    except (VerificationFailure, ValueError, OSError, KeyError, TypeError, StopIteration,
            zipfile.BadZipFile, ET.ParseError) as exc:
        code = exc.exit_code if isinstance(exc, VerificationFailure) else 2
        result.update(status="FAIL", failure={"type": type(exc).__name__, "message": str(exc)})
        print(f"FAIL: {exc}", flush=True)
    finally:
        after = {p.relative_to(ROOT).as_posix(): sha(p) if p.is_file() else None for p in tracked}
        result["source_snapshot_stable"] = before == after
        result["source_sha256_after"] = after
        changed_data = [path for path, expected in protected.items() if not Path(path).is_file() or sha(path) != expected]
        result["protected_data_file_count"] = len(protected)
        result["data_snapshot_stable"] = not changed_data if protected else None
        if before != after or changed_data:
            code = 3
            result.update(status="FAIL", failure={"type": "inputs_changed", "message": str(changed_data)})
        result["returncode"] = code
        result["finished_utc"] = datetime.now(timezone.utc).isoformat()
        write_json(run / "summary.json", result)
        report.mkdir(parents=True, exist_ok=False)
        for p in run.rglob("*"):
            if p.is_file() and not any(part in {"xsim.dir", ".Xil"} for part in p.relative_to(run).parts) and p.suffix in {".json", ".log", ".txt", ".csv", ".tcl"}:
                dest = report / p.relative_to(run)
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(p, dest)
        for p in tracked:
            if p.is_file():
                dest = report / "source_snapshot" / p.relative_to(ROOT)
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(p, dest)
        write_json(PART / "results/latest.json", {"status": result["status"], "returncode": code,
                   "summary": str((report / "summary.json").relative_to(PART)), "work_directory": str(run)})
    print(f"PART2_{result['status']} exit={code}; summary={report / 'summary.json'}", flush=True)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
