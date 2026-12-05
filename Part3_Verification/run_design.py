#!/usr/bin/env python3
"""Run an integrated RTL design without mixing incompatible module definitions.

Examples (from any working directory):
  python -B Part3_Verification/run_design.py --design team_baseline
  python -B Part3_Verification/run_design.py --design output_stationary --check-only
  python -B Part3_Verification/run_design.py --design differential --prepare-only
  python -B Part3_Verification/run_design.py --design differential -- --differential

Arguments after -- are passed to the selected design's original runner.
The default differential regression checks the core/control logic; full-frame
comparison is explicitly selected with --differential and can take an hour.
"""

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
DESIGNS = ("team_baseline", "output_stationary", "multicore", "differential")


def blob_id(data):
    return hashlib.sha1(b"blob " + str(len(data)).encode("ascii") + b"\0" + data).hexdigest()


def check_design(design):
    """Verify the pinned import, adapted scripts, and each isolated filelist."""
    provenance = json.loads((design / "provenance.json").read_text(encoding="utf-8"))
    adapted = provenance.get("adapted_sha256", {})
    imported = dict(provenance["files"])
    for supplemental in provenance.get("supplemental_sources", {}).values():
        imported.update(supplemental["files"])
    for relative, expected in imported.items():
        path = (design / relative).resolve()
        if not path.is_relative_to(design) or not path.is_file():
            raise ValueError(f"Missing or out-of-tree imported source: {relative}")
        data = path.read_bytes()
        normalized = data.replace(b"\r\n", b"\n")
        if relative in adapted:
            if adapted[relative] not in (hashlib.sha256(data).hexdigest(), hashlib.sha256(normalized).hexdigest()):
                raise ValueError(f"Adapted source differs from provenance: {relative}")
        elif expected not in (blob_id(data), blob_id(normalized)):
            raise ValueError(f"Imported source differs from pinned Git blob: {relative}")
    summaries = {}
    for filelist in sorted((design / "hardware/filelists").glob("*.f")):
        modules, paths = {}, []
        for line in filelist.read_text(encoding="utf-8").splitlines():
            entry = line.split("#", 1)[0].strip()
            if not entry:
                continue
            source = (design / entry).resolve()
            if not source.is_relative_to(design) or not source.is_file():
                raise ValueError(f"{filelist.name}: invalid source {entry}")
            if source in paths:
                raise ValueError(f"{filelist.name}: duplicate source {entry}")
            paths.append(source)
            code = re.sub(r"/\*.*?\*/|//[^\n]*", "", source.read_text(encoding="utf-8"), flags=re.S)
            for module in re.findall(r"\bmodule\s+(\w+)", code):
                if module in modules:
                    raise ValueError(f"{filelist.name}: duplicate module {module}")
                modules[module] = entry
        expected_top = "scalable_core" if filelist.stem == "scalable_core" else filelist.stem
        if expected_top not in modules:
            raise ValueError(f"{filelist.name}: top {expected_top} is not defined")
        summaries[filelist.name] = {"sources": len(paths), "modules": len(modules), "top": expected_top}
    if not summaries:
        raise ValueError("No filelists found")
    return {"design": design.name, "source": provenance["source"], "files_verified": len(imported),
            "filelists": summaries, "passed": True}


def prepare_differential(design, output, environment):
    """Build full fixtures and check the small control TB, without frame replay."""
    output.mkdir(parents=True, exist_ok=True)
    report = {"design": "differential", "scope": "vectors, full-frame TB compilation, and control-unit simulation only",
              "full_frame_simulation": "not_run", "passed": False, "steps": []}
    vectors = output / "vectors"
    common = ["iverilog", "-g2005", "-Wall", "-I", "hardware/rtl", "-f", "hardware/filelists/core.f"]
    commands = [
        ("prepare_vectors", [sys.executable, "-B", "hardware/tb/prepare_differential_vectors.py", "--output-dir", str(vectors)], "PASS: nibble shift-and-add"),
        ("compile_differential", common + ["-s", "differential_tb", "-o", str(output / "differential.vvp"), "hardware/tb/differential_tb.v"], None),
        ("compile_control", common + ["-s", "differential_control_tb", "-o", str(output / "control.vvp"), "hardware/tb/unit/differential_control_tb.v"], None),
        ("simulate_control", ["vvp", "-N", str(output / "control.vvp")], "PASS"),
    ]
    try:
        for name, command, marker in commands:
            done = subprocess.run(command, cwd=design, env=environment, text=True, stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT, timeout=180)
            (output / f"{name}.log").write_text(done.stdout, encoding="utf-8")
            passed = done.returncode == 0 and "FAIL" not in done.stdout and (marker is None or marker in done.stdout)
            report["steps"].append({"name": name, "command": command, "returncode": done.returncode, "passed": passed})
            print(f"{'PASS' if passed else 'FAIL'} {name}", flush=True)
            if not passed:
                raise RuntimeError(f"{name} failed: {done.stdout}")
        report["passed"] = True
    except (OSError, RuntimeError, subprocess.SubprocessError) as error:
        report["error"] = str(error)
        print(str(error), file=sys.stderr)
    finally:
        (output / "results.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return 0 if report["passed"] else 1


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--design", choices=DESIGNS, required=True)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check-only", action="store_true", help="Verify imported sources and isolated filelists; no simulator required.")
    mode.add_argument("--prepare-only", action="store_true", help="Differential only: generate vectors, compile frame TB, simulate control unit.")
    parser.add_argument("--output-dir", type=Path, help="Default: Part2_RTL/work/designs/<design>/<UTC run ID>.")
    parser.add_argument("--tool-dir", type=Path, help="Directory containing iverilog and vvp, prepended to PATH.")
    args, forwarded = parser.parse_known_args(argv)
    if forwarded and forwarded[0] == "--":
        forwarded = forwarded[1:]
    if (args.check_only or args.prepare_only) and forwarded:
        parser.error("Runner arguments cannot be combined with --check-only or --prepare-only")
    if args.prepare_only and args.design != "differential":
        parser.error("--prepare-only is only supported for differential")
    design = ROOT / "Part2_RTL/designs" / args.design
    try:
        validation = check_design(design)
    except (OSError, ValueError) as error:
        print(f"FAIL design preflight: {error}", file=sys.stderr)
        return 1
    print(f"PASS design preflight: {args.design}, {validation['files_verified']} pinned/adapted files", flush=True)
    if args.check_only:
        print(json.dumps(validation, indent=2))
        return 0
    environment = os.environ.copy()
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    if args.tool_dir:
        if not args.tool_dir.is_dir():
            parser.error("--tool-dir is not a directory")
        environment["PATH"] = str(args.tool_dir.resolve()) + os.pathsep + environment.get("PATH", "")
    for tool in ("iverilog", "vvp"):
        if shutil.which(tool, path=environment.get("PATH")) is None:
            parser.error(f"Required executable not found: {tool}; use --tool-dir")
    run_id = datetime.now(timezone.utc).strftime("run-%Y%m%dT%H%M%S.%fZ")
    output = (args.output_dir or ROOT / "Part2_RTL/work/designs" / args.design / run_id).resolve()
    output.mkdir(parents=True, exist_ok=True)
    (output / "preflight.json").write_text(json.dumps(validation, indent=2) + "\n", encoding="utf-8")
    if args.prepare_only:
        result = prepare_differential(design, output, environment)
    else:
        runner = "run_scalable.py" if args.design == "multicore" else "run_sim.py"
        result = subprocess.call([sys.executable, "-B", str(design / "hardware/tb" / runner),
                                  "--output-dir", str(output), *forwarded], cwd=design, env=environment)
    print(f"Results: {output}", flush=True)
    return result


if __name__ == "__main__":
    raise SystemExit(main())
