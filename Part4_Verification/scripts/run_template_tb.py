"""Run the course-template testbench (Part3_TB/core_tb.v) on template-format vectors.

For each sample x naming scheme: copy the data files into <run>/datafiles, run the compiled
XSim snapshot from <run>/sim (the TB reads ../datafiles/ like a submission), and require
CORE_TB_PASS with no MISMATCH/FILE_ERROR/WATCHDOG lines. Positive cases run with
+check_intermediate (raw psum, accumulated and ReLU checks); one TA-style case per scheme runs
without it. Negative cases (TA style, no plusargs) must print CORE_TB_FAIL:
corrupted expected file, corrupted weight file, truncated expected file.
Icarus Verilog is used too when `iverilog`/`vvp` are on PATH (not installed on this host).

Writes work/template/run-*/ (git-ignored) and copies small logs + summary.json into
Part4_Verification/evidence/template-tb-<stamp>/.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import uuid

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_VECTORS = ROOT / "Part4_Verification/vectors/course-template-best"
TB = ROOT / "Part3_TB/core_tb.v"
FILELIST = ROOT / "Part2_RTL/filelists/core.f"
BAD_MARKERS = ("CORE_TB_FAIL", "MISMATCH", "FILE_ERROR", "WATCHDOG", "Data ERROR", "PARAMETER_ERROR")


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def rtl_sources() -> list[Path]:
    lines = [l.strip() for l in FILELIST.read_text(encoding="utf-8").splitlines()]
    return [ROOT / l for l in lines if l and not l.startswith("#")]


def tool(bin_dir: Path | None, name: str) -> str:
    if bin_dir:
        for ext in (".bat", ".exe", ""):
            cand = bin_dir / (name + ext)
            if cand.exists():
                return str(cand)
    found = shutil.which(name)
    if not found:
        raise SystemExit(f"RUNNER_FAIL tool not found: {name}")
    return found


def run(cmd: list[str], cwd: Path, log: Path, timeout: int = 900) -> tuple[int, str]:
    proc = subprocess.run(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          timeout=timeout, text=True, errors="replace")
    log.write_text(" ".join(cmd) + "\n" + proc.stdout, encoding="utf-8")
    return proc.returncode, proc.stdout


def corrupt_line(path: Path, line_index: int, column: int) -> None:
    """Flip one bit character of the given data line (after the 3 header lines)."""
    lines = path.read_text(encoding="ascii").splitlines()
    target = 3 + line_index
    chars = list(lines[target])
    chars[column] = "1" if chars[column] == "0" else "0"
    lines[target] = "".join(chars)
    path.write_text("\n".join(lines) + "\n", encoding="ascii", newline="\n")


def truncate(path: Path, keep_data_lines: int) -> None:
    lines = path.read_text(encoding="ascii").splitlines()
    path.write_text("\n".join(lines[:3 + keep_data_lines]) + "\n", encoding="ascii", newline="\n")


def classify(text: str) -> dict:
    passed = "CORE_TB_PASS" in text and not any(m in text for m in BAD_MARKERS)
    info = {"pass_marker": "CORE_TB_PASS" in text, "fail_marker": "CORE_TB_FAIL" in text,
            "mismatch_lines": text.count("MISMATCH") + text.count("Data ERROR")}
    m = re.search(r"CORE_TB_PASS errors=0 checks=(\d+)", text)
    if m:
        info["checks"] = int(m.group(1))
    m = re.search(r"CORE_TB_FAIL errors=(\d+)", text)
    if m:
        info["errors"] = int(m.group(1))
    m = re.search(r"CORE_TB_CYCLES (.*)", text)
    if m:
        info["cycles"] = dict(kv.split("=") for kv in m.group(1).split())
    m = re.search(r"CORE_TB_INFO scheme=(\d+)", text)
    if m:
        info["scheme_detected"] = m.group(1)
    info["status"] = "PASS" if passed else "FAIL"
    return info


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--vectors", type=Path, default=DEFAULT_VECTORS)
    parser.add_argument("--vivado-bin", type=Path, default=os.environ.get("VIVADO_BIN"))
    parser.add_argument("--samples", nargs="*", help="sample folder names (default: all)")
    parser.add_argument("--no-negative", action="store_true")
    parser.add_argument("--work-root", type=Path, default=ROOT / "Part4_Verification/work/template")
    parser.add_argument("--evidence-root", type=Path, default=ROOT / "Part4_Verification/evidence")
    parser.add_argument("--no-evidence", action="store_true")
    args = parser.parse_args(argv)
    vectors = args.vectors.resolve()
    vec_manifest = json.loads((vectors / "manifest.json").read_text(encoding="utf-8"))
    samples = args.samples or sorted(vec_manifest["samples"])
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:6]
    work = args.work_root.resolve() / ("run-" + stamp)
    sim, data, logs = work / "sim", work / "datafiles", work / "logs"
    for d in (sim, data, logs):
        d.mkdir(parents=True)
    if any(ord(ch) > 127 or ch == " " for ch in str(work)):
        raise SystemExit(f"RUNNER_FAIL work path must be ASCII without spaces: {work}")
    sources = rtl_sources() + [TB]
    summary = {"status": "RUNNING", "created_utc": stamp, "work": str(work),
               "vectors": vectors.relative_to(ROOT).as_posix() if vectors.is_relative_to(ROOT) else str(vectors),
               "vectors_manifest_sha256": sha256(vectors / "manifest.json"),
               "sources_sha256": {s.relative_to(ROOT).as_posix(): sha256(s) for s in sources},
               "runner_sha256": sha256(Path(__file__).resolve()), "simulators": {}, "cases": []}

    # ---- XSim: Verilog-2001 compile (no --sv), elaborate once ----
    vbin = args.vivado_bin
    xvlog, xelab, xsim = (tool(vbin, n) for n in ("xvlog", "xelab", "xsim"))
    rc, out = run([xvlog, "--version"], sim, logs / "xsim_version.log")
    summary["simulators"]["xsim"] = out.strip().splitlines()[-1] if out.strip() else "unknown"
    rc, out = run([xvlog, "-d", "CORE_TB_NO_VCD", *[str(s) for s in sources]], sim, logs / "xvlog.log")
    if rc or "ERROR" in out:
        raise SystemExit(f"RUNNER_FAIL xvlog rc={rc}; see {logs / 'xvlog.log'}")
    rc, out = run([xelab, "work.core_tb", "-s", "core_tb_sim", "--mt", "off", "--debug", "off"], sim, logs / "xelab.log")
    if rc or "ERROR" in out:
        raise SystemExit(f"RUNNER_FAIL xelab rc={rc}; see {logs / 'xelab.log'}")
    summary["compile"] = {"xvlog": "PASS (Verilog-2001, no --sv)", "xelab": "PASS"}
    iverilog, vvp = shutil.which("iverilog"), shutil.which("vvp")
    summary["simulators"]["iverilog"] = "available" if (iverilog and vvp) else "NOT_INSTALLED (not run)"
    if iverilog and vvp:
        rc, out = run([iverilog, "-g2001", "-DCORE_TB_NO_VCD", "-o", "core_tb.vvp", *[str(s) for s in sources]],
                      sim, logs / "iverilog_compile.log")
        summary["compile"]["iverilog"] = "PASS" if rc == 0 else f"FAIL rc={rc}"

    def case(name: str, src: Path, mutate=None, plusargs: tuple[str, ...] = (), expect_pass: bool = True):
        shutil.rmtree(data)
        shutil.copytree(src, data)
        if mutate:
            mutate(data)
        results = {}
        rc, out = run([xsim, "core_tb_sim", "-R", *sum((["-testplusarg", p] for p in plusargs), [])],
                      sim, logs / f"{name}.xsim.log")
        results["xsim"] = {"native_exit": rc, **classify(out)}
        if iverilog and vvp and summary["compile"].get("iverilog") == "PASS":
            rc, out = run([vvp, "core_tb.vvp", *["+" + p for p in plusargs]], sim, logs / f"{name}.vvp.log")
            results["iverilog"] = {"native_exit": rc, **classify(out)}
        ok = all((r["status"] == "PASS") == expect_pass and (expect_pass or r["fail_marker"])
                 for r in results.values())
        record = {"case": name, "expect": "PASS" if expect_pass else "FAIL", "plusargs": list(plusargs),
                  "result": "OK" if ok else "UNEXPECTED", "simulators": results}
        summary["cases"].append(record)
        tag = "OK " if ok else "BAD"
        detail = results["xsim"].get("checks", results["xsim"].get("errors"))
        print(f"{tag} {name}: expect={record['expect']} xsim={results['xsim']['status']} ({detail})", flush=True)
        return ok

    all_ok = True
    for sample in samples:
        for scheme in ("v2026", "v2025"):
            all_ok &= case(f"{sample}-{scheme}-full", vectors / sample / scheme, plusargs=("check_intermediate",))
    first = samples[0]
    for scheme, final, weight in (("v2026", "psum.txt", "weight.txt"),
                                  ("v2025", "out.txt", "weight_itile0_otile0_kij4.txt")):
        src = vectors / first / scheme
        all_ok &= case(f"{first}-{scheme}-ta_default", src)
        if args.no_negative:
            continue
        all_ok &= case(f"{first}-{scheme}-bad_expected", src, expect_pass=False,
                       mutate=lambda d, f=final: corrupt_line(d / f, 5, 120))
        all_ok &= case(f"{first}-{scheme}-bad_weight", src, expect_pass=False,
                       mutate=lambda d, f=weight: corrupt_line(d / f, 3, 2))
        all_ok &= case(f"{first}-{scheme}-truncated_expected", src, expect_pass=False,
                       mutate=lambda d, f=final: truncate(d / f, 10))
    summary["status"] = "PASS" if all_ok else "FAIL"
    (work / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    if not args.no_evidence:
        evidence = args.evidence_root.resolve() / ("template-tb-" + stamp)
        evidence.mkdir(parents=True)
        shutil.copy2(work / "summary.json", evidence / "summary.json")
        shutil.copytree(logs, evidence / "logs")
        print(f"EVIDENCE {evidence}")
    print(f"TEMPLATE_TB_{summary['status']} cases={len(summary['cases'])} work={work}")
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
