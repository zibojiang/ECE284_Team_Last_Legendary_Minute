"""Simulate the Alpha3 board self-test (iverilog and/or XSim) before any build.

For each ROM variant (base, corrupt) and simulator: compile core filelist +
Alpha3 RTL + tb_a3_selftest.v, run 7 self-test runs (auto-start + 3 samples x
2 modes), and require: base -> all PASS with core_tb.v's cycles/checks;
corrupt -> sample 0 FAIL with the predicted mismatch count, samples 1/2 PASS.
Exit 0 only if every case meets its expectation.
"""
import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import a3_common as c  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--core-filelist", default=c.DEFAULT_CORE_FILELIST)
    ap.add_argument("--sims", default="iverilog,xsim")
    ap.add_argument("--iverilog-bin", default=r"F:\iverilog\bin")
    ap.add_argument("--vivado-bin", default=r"F:\Vivado\Vivado\2018.3\bin")
    ap.add_argument("--tag", default=None)
    args = ap.parse_args()

    tag = args.tag or time.strftime("sim-%Y%m%dT%H%M%S")
    work = c.WORK / tag
    ev = c.EVIDENCE / tag
    srcs = c.read_filelist(args.core_filelist) + c.A3_RTL + \
        ["Part6_Alpha/Alpha3_AX7020_OnBoard/sim/tb_a3_selftest.v"]
    summary = {"core_filelist": args.core_filelist, "sources": srcs,
               "source_sha256": {s: c.sha256(c.ROOT / s) for s in srcs}, "cases": {}}
    ok = True
    for variant in ("base", "corrupt"):
        mem = work / "mem" / variant
        cmd = [sys.executable, "-I", str(c.A3 / "scripts/gen_mem.py"), "--out", str(mem)]
        if variant == "corrupt":
            cmd.append("--corrupt")
        code, _ = c.run(cmd, ev / f"gen_mem_{variant}.log")
        if code:
            sys.exit(f"gen_mem failed ({variant})")
        hdr = work / f"a3_mem_dir_{variant}.vh"
        hdr.write_text(f'`define A3_MEM_DIR "{c.ascii_path(mem)}/"\n', encoding="ascii")
        files = [str(hdr)] + [str(c.ROOT / s) for s in srcs]
        for sim in args.sims.split(","):
            name = f"{sim}_{variant}"
            d = work / name
            d.mkdir(parents=True, exist_ok=True)
            if sim == "iverilog":
                code, _ = c.run([c.tool(args.iverilog_bin, "iverilog.exe"), "-g2001", "-o", d / "a3.vvp",
                                 "-s", "tb_a3_selftest"] + files, ev / f"{name}_compile.log", cwd=d)
                code = code or c.run([c.tool(args.iverilog_bin, "vvp.exe"), "-n", d / "a3.vvp"],
                                     ev / f"{name}_run.log", cwd=d, timeout=1800)[0]
            else:
                vb = Path(args.vivado_bin)
                code, _ = c.run([c.tool(vb, "xvlog.bat")] + files, ev / f"{name}_xvlog.log", cwd=d)
                code = code or c.run([c.tool(vb, "xelab.bat"), "-debug", "off", "tb_a3_selftest", "-s", "a3_sim"],
                                     ev / f"{name}_xelab.log", cwd=d)[0]
                code = code or c.run([c.tool(vb, "xsim.bat"), "a3_sim", "-R"], ev / f"{name}_run.log",
                                     cwd=d, timeout=1800)[0]
            log = ev / (f"{name}_run.log")
            rows = c.parse_results(log.read_text(encoding="utf-8")) if log.exists() else []
            errors = ["tool exit code %d" % code] if code else []
            if len(rows) != 7:
                errors.append(f"expected 7 A3_SIM_RESULT lines, got {len(rows)}")
            errors += c.check_rows(rows, variant)
            summary["cases"][name] = {"rows": rows, "errors": errors, "pass": not errors}
            print(f"A3_SIM_CASE {name} {'OK' if not errors else 'BAD'} {'; '.join(errors)}")
            ok &= not errors
    summary["all_ok"] = ok
    (ev / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"A3_SIM_{'PASS' if ok else 'FAIL'} evidence={ev}")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
