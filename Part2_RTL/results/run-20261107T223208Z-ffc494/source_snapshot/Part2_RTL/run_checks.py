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
from Part3_TB.sim_tools import VerificationFailure, locate_tools, read_filelist, run_tool, write_json
from Part4_Verification.scripts.verify_course_vgg import simulate as simulate_layer
from Part4_Verification.scripts.verify_course_numeric import simulate as simulate_numeric
from Part2_RTL.scripts.prepare_part1_vectors import prepare, DEFAULT_SOURCE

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
        "instances": {"course_core": {"xmem": 1, "pmem": 4},
                      "cmd_core": {"l1": 1, "psum": 8}},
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
    parser.add_argument("--source-dir", type=Path, default=DEFAULT_SOURCE,
                        help="Existing Part1 three-image export; no new inference or training")
    parser.add_argument("--requirements", type=Path,
                        help="Explicit requirements DOCX; otherwise locate the current or legacy filename")
    args = parser.parse_args(argv)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid4().hex[:6]
    run = PART / "work" / ("run-" + stamp)
    run.mkdir(parents=True, exist_ok=False)
    report = PART / "results" / ("run-" + stamp)
    commands = []
    result = {"status": "RUNNING", "scope": "Part2 HW7 integration; no Quartus or training",
              "run_directory": str(run), "commands": commands, "tests": {}, "negative_checks": [],
              "limitations": ["HW7 SRAM verified against the supplied 2026 course repository; this does not identify a new final-project core_tb release",
                              "Command-bus design renamed cmd_core/cmd_corelet on 2026-11-02; template core/corelet compiled separately",
                              "Changed corelet interface is not covered by prior frozen FPGA reports"],
              "invocation": [sys.executable, str(Path(__file__)), *(argv if argv is not None else sys.argv[1:])]}
    core_sources = read_filelist(PART / "filelists/cmd_core.f", ROOT)
    corelet_sources = read_filelist(PART / "filelists/cmd_corelet.f", ROOT)
    template_core_sources = read_filelist(PART / "filelists/core.f", ROOT)
    template_corelet_sources = read_filelist(PART / "filelists/corelet.f", ROOT)
    benches = [PART / "tb/tb_hw7_sram.sv", PART / "tb/tb_part2_integration.sv",
               ROOT / "Part3_TB/tb/tb_course_numeric.sv", ROOT / "Part3_TB/tb/tb_course_vgg.sv"]
    dependencies = [Path(__file__), HW7_SOURCE_RECORD, PART / "scripts/prepare_part1_vectors.py",
                    ROOT / "Part3_TB/sim_tools.py", ROOT / "Part4_Verification/scripts/verify_course_vgg.py",
                    ROOT / "Part4_Verification/scripts/verify_course_numeric.py",
                    ROOT / "Part4_Verification/model/course_integer.py", ROOT / "Part4_Verification/model/course_performance.py",
                    PART / "filelists/core.f", PART / "filelists/corelet.f",
                    PART / "filelists/cmd_core.f", PART / "filelists/cmd_corelet.f"]
    tracked = sorted(set(core_sources + corelet_sources + template_core_sources +
                         template_corelet_sources + benches + dependencies))
    before = {p.relative_to(ROOT).as_posix(): sha(p) for p in tracked}
    result["source_sha256"] = before
    code = 0
    vector_snapshots = {}
    print(f"Part2 run directory: {run}", flush=True)
    try:
        tools = locate_tools(args.vivado_bin)
        result["hw7_source"] = verify_hw7_source(PART / "rtl/sram_32b_w2048.v")
        check({p.stem for p in corelet_sources} == {"cmd_corelet", "course_ws_pe", "course_ws_array", "course_l0", "course_ofifo", "course_sfu"},
              "Invalid SRAM-free cmd_corelet closure")
        check({p.stem for p in template_corelet_sources} == {"corelet", "course_ws_pe", "course_ws_array", "course_l0", "course_ofifo", "course_sfu"},
              "Invalid SRAM-free template corelet closure")
        doc = resolve_requirements(ROOT, args.requirements)
        vector_snapshots[str(doc)] = sha(doc)
        ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
        with zipfile.ZipFile(doc) as z:
            xml = ET.fromstring(z.read("word/document.xml"))
        paragraphs = ["".join(t.text or "" for t in p.findall(".//w:t", ns)) for p in xml.findall(".//w:body/w:p", ns)]
        start = next(i for i, p in enumerate(paragraphs) if p.strip().startswith("Part2."))
        end = next(i for i in range(start, len(paragraphs)) if "Measure of success:" in paragraphs[i])
        result["requirements"] = {"path": str(doc), "sha256": sha(doc), "part2_text": paragraphs[start:end+1]}
        result["tool_version"] = run_tool([tools["xvlog"], "--version"], run, "version.log", 30, commands).strip()
        run_tool([tools["xvlog"], "--sv", *core_sources, *benches], run, "compile.log", 120, commands)
        snapshots = [("tb_hw7_sram", "part2_sram_sim"), ("tb_part2_integration", "part2_core_sim"),
                     ("tb_course_numeric", "numeric_sim"), ("tb_course_vgg", "course_vgg_sim")]
        for top, snapshot in snapshots:
            run_tool([tools["xelab"], "work." + top, "-s", snapshot, "--debug", "typical", "--mt", "off"],
                     run, f"elaborate-{top}.log", 180, commands)
        print("PASS full core compilation and four testbench elaborations", flush=True)
        isolated = run / "corelet_only"
        isolated.mkdir()
        run_tool([tools["xvlog"], "--sv", *corelet_sources], isolated, "compile.log", 120, commands)
        run_tool([tools["xelab"], "work.cmd_corelet", "-s", "corelet_only_sim", "--debug", "typical", "--mt", "off"],
                 isolated, "elaborate.log", 180, commands)
        result["tests"]["corelet_without_sram"] = "COMPILE_AND_ELABORATE_PASS"
        # Template-compatible core/corelet: plain Verilog-2001 (no --sv), each top elaborated alone.
        for label, sources, top in (("template_core", template_core_sources, "core"),
                                    ("template_corelet_only", template_corelet_sources, "corelet")):
            folder = run / label
            folder.mkdir()
            run_tool([tools["xvlog"], *sources], folder, "compile.log", 120, commands)
            run_tool([tools["xelab"], "work." + top, "-s", label + "_sim", "--debug", "typical", "--mt", "off"],
                     folder, "elaborate.log", 180, commands)
            result["tests"][label] = "VERILOG2001_COMPILE_AND_ELABORATE_PASS"
        print("PASS template core/corelet Verilog-2001 compile and elaboration", flush=True)
        result["tests"]["sram"] = run_tb(run, tools, commands, "part2_sram_sim", "sram", "PART2_SRAM_PASS")
        result["tests"]["core"] = run_tb(run, tools, commands, "part2_core_sim", "core", "PART2_CORE_PASS")
        print("PASS SRAM boundary/bank checks and public-port core integration", flush=True)
        for label, snapshot, required, forbidden in [
            ("sram", "part2_sram_sim", ["PART2_SRAM_INJECTED_EXPECTED_ERROR", "PART2_SRAM_NARROW_MISMATCH"], "PART2_SRAM_PASS"),
            ("core", "part2_core_sim", ["PART2_CORE_INJECTED_EXPECTED_ERROR", "PART2_CORE_VECTOR_MISMATCH"], "PART2_CORE_PASS"),
        ]:
            probe = label + "-negative"
            record = expected_failure(run, commands,
                lambda: run_tb(run, tools, commands, snapshot, probe, forbidden, injected=True),
                probe + ".console.log", required, forbidden)
            result["negative_checks"].append({"probe": probe, **record})
        result["tests"]["signed_unsigned_numeric"] = simulate_numeric(run, tools, commands, 120)
        print("PASS independent signed/unsigned PE/core/SFU arithmetic regression", flush=True)
        vectors = prepare(args.source_dir, run / "vectors")
        vector_snapshots[vectors["checkpoint"]["path"]] = vectors["checkpoint"]["sha256"]
        for sample in vectors["samples"]:
            vector_snapshots[sample["source_manifest"]] = sample["source_manifest_sha256"]
            for name, expected in sample["native_files_sha256"].items():
                vector_snapshots[str(Path(sample["source_manifest"]).parent / name)] = expected
            for name, item in sample["files"].items():
                vector_snapshots[str(Path(sample["directory"]) / name)] = item["sha256"]
        result["current_model_vectors"] = vectors
        result["tests"]["current_model_full_layers"] = []
        for sample in vectors["samples"]:
            for variant in ("personal_reference", "optimized_candidate"):
                label = f"sample{sample['index']}-{variant}"
                record = simulate_layer(run, tools, commands, Path(sample["directory"]), sample, label, variant=variant)
                result["tests"]["current_model_full_layers"].append(record)
                print(f"PASS current checkpoint sample={sample['index']} mode={variant} raw={record['raw_values']} relu={record['relu_values']}", flush=True)
        sample = vectors["samples"][0]
        probe = "layer-negative-x"
        result["negative_checks"].append({"probe": probe, **expected_failure(run, commands,
            lambda: simulate_layer(run, tools, commands, Path(sample["directory"]), sample, probe, injection="x"),
            probe + ".console.log", ["VGG_UNKNOWN_OUTPUT"], "VGG_TB_PASS")})
        # A deliberately changed expected file must fail; keep originals intact.
        bad = run / "bad_expected"
        shutil.copytree(Path(sample["directory"]), bad)
        lines = (bad / "psum.txt").read_text(encoding="ascii").splitlines()
        lines[0] = f"{int(lines[0], 16) ^ 1:064x}"
        (bad / "psum.txt").write_text("\n".join(lines) + "\n", encoding="ascii")
        probe = "layer-negative-golden"
        result["negative_checks"].append({"probe": probe, **expected_failure(run, commands,
            lambda: simulate_layer(run, tools, commands, bad, sample, probe),
            probe + ".console.log", ["VGG_RELU_MISMATCH"], "VGG_TB_PASS")})
        result["status"] = "PASS"
    except KeyboardInterrupt:
        code = 130
        result.update(status="ABORTED", failure={"type": "KeyboardInterrupt", "message": "Interrupted; owned tool trees closed by process helper"})
        print("ABORTED by keyboard interrupt", flush=True)
    except (VerificationFailure, ValueError, OSError, KeyError, TypeError, StopIteration,
            zipfile.BadZipFile, ET.ParseError) as exc:
        code = exc.exit_code if isinstance(exc, VerificationFailure) else 2
        result.update(status="FAIL", failure={"type": type(exc).__name__, "message": str(exc)})
        print(f"FAIL: {exc}", flush=True)
    finally:
        after = {p.relative_to(ROOT).as_posix(): sha(p) for p in tracked}
        result["source_snapshot_stable"] = before == after
        result["source_sha256_after"] = after
        changed_vectors = [path for path, expected in vector_snapshots.items()
                           if not Path(path).is_file() or sha(path) != expected]
        result["protected_data_file_count"] = len(vector_snapshots)
        result["data_snapshot_stable"] = not changed_vectors if vector_snapshots else None
        if changed_vectors:
            result.update(status="FAIL", failure={"type": "data_changed", "message": str(changed_vectors)})
            code = 3
        if before != after:
            result.update(status="FAIL", failure={"type": "source_changed", "message": "Inputs changed during verification"})
            code = 3
        result["returncode"] = code
        result["finished_utc"] = datetime.now(timezone.utc).isoformat()
        result["warnings"] = []
        for log in [run / "compile.log", *run.glob("elaborate-*.log"), *run.glob("corelet_only/*.log"),
                    *run.glob("template_core/*.log"), *run.glob("template_corelet_only/*.log")]:
            if log.exists():
                result["warnings"].extend({"log": str(log.relative_to(run)), "line": line}
                                          for line in log.read_text(encoding="utf-8", errors="replace").splitlines()
                                          if re.search(r"\bWARNING\b", line))
        write_json(run / "summary.json", result)
        # Keep compact raw reports, stimuli, output values and source snapshots;
        # rebuildable databases/waveforms stay in work, never in selected results.
        report.mkdir(parents=True, exist_ok=False)
        for p in run.rglob("*"):
            if p.is_file() and not any(part in {"xsim.dir", ".Xil"} for part in p.relative_to(run).parts) and p.suffix in {".json", ".log", ".txt", ".csv", ".tcl"}:
                dest = report / p.relative_to(run)
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(p, dest)
        for p in tracked:
            dest = report / "source_snapshot" / p.relative_to(ROOT)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(p, dest)
        write_json(PART / "results/latest.json", {"status": result["status"], "returncode": code,
                   "summary": str((report / "summary.json").relative_to(PART)), "work_directory": str(run)})
    print(f"PART2_{result['status']} exit={code}; summary={report / 'summary.json'}", flush=True)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
