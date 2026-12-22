"""Assemble a submission-style hardware folder and run it from its own sim/ directory.

Layout (last year's TA convention; git-ignored location, default Part3_Verification/work/submission/):
  hardware/verilog/    core_tb.v + every RTL file of Part2_RTL/filelists/core.f (flat copies)
  hardware/datafiles/  one sample under the course Part4 names: input.txt, weight.txt, psum.txt
                       + acc_address.txt (+ psum_kij.txt / psum_acc.txt for +check_intermediate)
  hardware/datafiles_2025_names/  the same sample under the 2025 template names (reference only)
  hardware/sim/filelist  plain relative paths (../verilog/*.v), no absolute paths
core_tb.v accepts exactly one file per role (activation: input.txt | activation.txt | activation_tile0.txt;
weight: weight.txt | weight_itile0_otile0_kij0..8.txt; expected: psum.txt | out.txt) and FAILS loudly if two
names for one role are present, so a grader's file is never silently ignored. Replace files by the same name.

Then, from hardware/sim: XSim compile (Verilog-2001, no --sv) of exactly the filelist entries, elaborate,
run (VCD on, as a grader would), and require CORE_TB_PASS; then corrupt one bit of datafiles/psum.txt and
require CORE_TB_FAIL; then drop in another image as activation.txt/weight.txt/psum.txt (course README names)
and require CORE_TB_PASS; restore. iverilog/vvp are used too when on PATH.
The template header forbids distribution: keep the produced folder and the repository private.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from Part3_Verification.scripts.run_template_tb import classify

FILELIST = ROOT / "Part2_RTL/filelists/core.f"
VECTORS = ROOT / "Part3_Verification/vectors/course-template-psum32"


def tool(bin_dir, name):
    if bin_dir:
        for ext in (".bat", ".exe", ""):
            if (Path(bin_dir) / (name + ext)).exists():
                return str(Path(bin_dir) / (name + ext))
    found = shutil.which(name)
    if not found:
        raise SystemExit(f"SUBMISSION_FAIL tool not found: {name}")
    return found


def run(cmd, cwd, log):
    proc = subprocess.run(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                          errors="replace", timeout=900)
    Path(log).write_text(" ".join(cmd) + "\n" + proc.stdout, encoding="utf-8")
    return proc.returncode, proc.stdout


def verdict(text, native_exit=0):
    return classify(text, native_exit)["status"]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--vivado-bin", default=os.environ.get("VIVADO_BIN"))
    parser.add_argument("--sample", default="sample-00000")
    parser.add_argument("--out-root", type=Path, default=ROOT / "Part3_Verification/work/submission")
    args = parser.parse_args(argv)
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:6]
    hw = args.out_root.resolve() / ("run-" + stamp) / "hardware"
    verilog, data, data25, sim = hw / "verilog", hw / "datafiles", hw / "datafiles_2025_names", hw / "sim"
    for d in (verilog, sim):
        d.mkdir(parents=True)
    rtl = [ROOT / l.strip() for l in FILELIST.read_text(encoding="utf-8").splitlines()
           if l.strip() and not l.strip().startswith("#")]
    names = []
    for src in rtl + [ROOT / "Part3_Verification/core_tb.v"]:
        shutil.copy2(src, verilog / src.name)
        names.append("../verilog/" + src.name)
    (sim / "filelist").write_text("\n".join(names) + "\n", encoding="ascii", newline="\n")
    shutil.copytree(VECTORS / args.sample / "v2026", data)
    shutil.copytree(VECTORS / args.sample / "v2025", data25)
    (hw / "README.txt").write_text(
        "cd sim\n"
        "Icarus:  iverilog -o compiled -c filelist && vvp compiled\n"
        "XSim:    xvlog $(cat filelist) && xelab work.core_tb -s core_tb_sim && xsim core_tb_sim -R\n"
        "PASS line: CORE_TB_PASS ... ; failure: CORE_TB_FAIL errors=N\n"
        "Optional: +check_intermediate (iverilog: vvp compiled +check_intermediate;\n"
        "          xsim: -testplusarg check_intermediate) also checks every raw psum and accumulated value.\n"
        "datafiles/: input.txt weight.txt psum.txt acc_address.txt. Replace files BY THE SAME NAME. Exactly one file\n"
        "per role may exist (activation: input.txt|activation.txt|activation_tile0.txt; weight: weight.txt|\n"
        "weight_itile0_otile0_kij0..8.txt; expected: psum.txt|out.txt), otherwise CORE_TB_FAIL reason=ambiguous_...\n",
        encoding="ascii", newline="\n")
    entries = (sim / "filelist").read_text(encoding="ascii").split()
    assert all(not Path(e).is_absolute() for e in entries)
    results = {}
    xvlog, xelab, xsim = (tool(args.vivado_bin, n) for n in ("xvlog", "xelab", "xsim"))
    rc, out = run([xvlog, *entries], sim, sim / "xvlog.log")
    results["xvlog"] = "PASS" if rc == 0 and "ERROR" not in out else f"FAIL rc={rc}"
    rc, out = run([xelab, "work.core_tb", "-s", "core_tb_sim", "--mt", "off"], sim, sim / "xelab.log")
    results["xelab"] = "PASS" if rc == 0 and "ERROR" not in out else f"FAIL rc={rc}"
    rc, out = run([xsim, "core_tb_sim", "-R"], sim, sim / "xsim_positive.log")
    results["xsim_positive"] = verdict(out, rc)
    results["vcd_written"] = (sim / "core_tb.vcd").exists()
    original = (data / "psum.txt").read_text(encoding="ascii")
    lines = original.splitlines()
    lines[3 + 7] = lines[3 + 7][:-1] + ("1" if lines[3 + 7][-1] == "0" else "0")
    (data / "psum.txt").write_text("\n".join(lines) + "\n", encoding="ascii", newline="\n")
    rc, out = run([xsim, "core_tb_sim", "-R"], sim, sim / "xsim_bad_psum.log")
    results["xsim_bad_psum_must_fail"] = "FAIL_AS_EXPECTED" if classify(out, rc)["expected_failure"] else "UNEXPECTED_RESULT"
    (data / "psum.txt").write_text(original, encoding="ascii", newline="\n")
    # Grader-style drop-in under the course README names (activation.txt replaces our input.txt).
    (data / "input.txt").rename(sim.parent / "input.txt.saved")
    shutil.copy2(VECTORS / "sample-00002" / "v2026" / "input.txt", data / "activation.txt")
    for f in ("weight.txt", "psum.txt"):
        shutil.copy2(VECTORS / "sample-00002" / "v2026" / f, data / f)
    rc, out = run([xsim, "core_tb_sim", "-R"], sim, sim / "xsim_dropin_readme_names.log")
    results["xsim_dropin_readme_names_sample2"] = verdict(out, rc)
    (data / "activation.txt").unlink()
    (sim.parent / "input.txt.saved").rename(data / "input.txt")
    for f in ("weight.txt", "psum.txt"):
        shutil.copy2(VECTORS / args.sample / "v2026" / f, data / f)
    iverilog, vvp = shutil.which("iverilog"), shutil.which("vvp")
    if iverilog and vvp:
        # exactly the course/grader flow (no flags), see docs/verify/2026-11-03/VERIFY_REPORT.md
        rc, out = run([iverilog, "-o", "compiled", "-c", "filelist"], sim, sim / "iverilog.log")
        results["iverilog"] = "PASS" if rc == 0 else f"FAIL rc={rc}"
        rc, out = run([vvp, "compiled"], sim, sim / "vvp_positive.log")
        results["vvp_positive"] = verdict(out, rc)
    else:
        results["iverilog"] = "NOT_INSTALLED (not run)"
    ok = (results["xvlog"] == "PASS" and results["xelab"] == "PASS" and results["xsim_positive"] == "PASS"
          and results["xsim_bad_psum_must_fail"] == "FAIL_AS_EXPECTED"
          and results["xsim_dropin_readme_names_sample2"] == "PASS"
          and results.get("vvp_positive", "PASS") == "PASS"
          and results["iverilog"] in ("PASS", "NOT_INSTALLED (not run)"))
    packaged = [*verilog.glob("*.v"), sim / "filelist", *data.glob("*.txt")]
    summary = {"status": "PASS" if ok else "FAIL", "checks": results,
               "hardware_directory": str(hw),
               "sha256": {p.relative_to(hw).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                          for p in sorted(packaged)}}
    (hw.parent / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    for k, v in results.items():
        print(f"{k}: {v}")
    print(f"SUBMISSION_{'PASS' if ok else 'FAIL'} folder={hw}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
