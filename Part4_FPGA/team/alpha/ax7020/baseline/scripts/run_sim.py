"""Simulate the AX7020 board self-test before any build.

1. Reference trace: compile hardware/tb/core_tb.v (unchanged) together with
   sim/ax_tb_trace.v as a second top level (iverilog -s core_tb -s ax_tb_trace),
   run the case list and record reset, inst_q, D_xmem_q, acc_clear_q,
   sfu_relu_q and pmem_write_sel_q for every tick. The run must also print the
   regression line "PASS: course core_tb cases=N checked_lanes=N*2976
   mismatches=0 cycles=N*3430".
2. For each ROM variant (base, corrupt) and simulator (iverilog, XSim):
   compile the core closure + rtl/ax_seq.v + rtl/ax_selftest.v +
   sim/tb_ax_selftest.v and run N+1 self-test runs (automatic case 0, cases
   1..N-1, then case 0 again). Require every result row to match
   common.expected_row (base: every case PASS with 2976 checks and 3430
   cycles; corrupt: the corrupted slot FAILs with the predicted mismatch count
   and first_fail, every other slot PASSes) and the board trace of runs 1..N to
   equal the core_tb.v trace byte for byte.
Exit 0 only if everything matches. Logs and summary.json go to evidence/<tag>/,
traces and ROM images stay in work/<tag>/.
"""
import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as c  # noqa: E402


def first_difference(a, b):
    la = a.read_text(encoding="ascii").splitlines() if a.exists() else []
    lb = b.read_text(encoding="ascii").splitlines() if b.exists() else []
    for i, (x, y) in enumerate(zip(la, lb)):
        if x != y:
            return {"line": i + 1, "reference": x, "board": y, "lines": [len(la), len(lb)]}
    if len(la) != len(lb):
        return {"line": min(len(la), len(lb)) + 1, "reference": None, "board": None, "lines": [len(la), len(lb)]}
    return None


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sims", default="iverilog,xsim")
    ap.add_argument("--iverilog-bin", default=r"F:\iverilog\bin")
    ap.add_argument("--vivado-bin", default=r"F:\Vivado\Vivado\2018.3\bin")
    ap.add_argument("--tag", default=None)
    ap.add_argument("--trained", action="store_true",
                    help="add the real trained Part 4 case as slot 7 (see prep_trained.py)")
    args = ap.parse_args()

    tag = args.tag or time.strftime("sim-%Y%m%dT%H%M%S")
    work = c.WORK / tag
    ev = c.EVIDENCE / tag
    if work.exists() or ev.exists():
        sys.exit(f"tag {tag} already used; pick a new --tag")
    work.mkdir(parents=True)
    vectors, trained = c.DESIGN_ROOT / c.VECTOR_DIR, None
    if args.trained:
        import prep_trained  # noqa: E402
        vectors, trained = prep_trained.build_vector_dir(work / "vectors")
    cases = c.read_cases(vectors / "cases.txt")
    n = len(cases)
    iverilog = c.tool(args.iverilog_bin, "iverilog.exe")
    vvp = c.tool(args.iverilog_bin, "vvp.exe")
    board_srcs = c.CORE_RTL + c.AX_RTL + [c.SIM_TB]
    ref_srcs = c.CORE_RTL + [c.CORE_TB, c.TRACE_TOP]
    all_srcs = sorted(set(board_srcs + ref_srcs))
    summary = {"tag": tag, "cases": cases, "sources": all_srcs,
               "source_sha256": {s: c.sha256(c.resolve_source(s)) for s in all_srcs},
               "expect": {"cycles": c.EXPECT_CYCLES, "checks": c.EXPECT_CHECKS}, "trained": trained, "runs": {}}
    errors = []

    # ---- ROM images ----
    manifests = {}
    for variant in ("base", "corrupt"):
        mem = work / "mem" / variant
        cmd = [sys.executable, "-B", "-I", c.AX / "scripts/gen_mem.py", "--vector-dir", vectors, "--out", mem]
        if variant == "corrupt":
            cmd.append("--corrupt")
        if c.run(cmd, ev / f"gen_mem_{variant}.log")[0]:
            sys.exit(f"gen_mem failed ({variant})")
        manifests[variant] = json.loads((mem / "mem_manifest.json").read_text(encoding="utf-8"))
        (ev / f"mem_manifest_{variant}.json").write_text(json.dumps(manifests[variant], indent=2) + "\n",
                                                        encoding="utf-8")
    summary["corrupt"] = manifests["corrupt"]["corrupt"]

    # ---- reference trace from core_tb.v ----
    ref = work / "core_tb_trace.txt"
    (work / "core_tb_out").mkdir()
    code, version = c.run([iverilog, "-V"], ev / "iverilog_version.log")
    summary["iverilog_version"] = version.splitlines()[0] if version else None
    code, _ = c.run([iverilog, "-g2005", "-Wall", "-I", c.ascii_path(c.DESIGN_ROOT / "hardware/rtl"), "-s", "core_tb", "-s", "ax_tb_trace",
                     "-o", work / "core_tb_trace.vvp"] + [c.ascii_path(p) for p in c.source_paths(ref_srcs, {})], ev / "core_tb_trace_compile.log", cwd=c.ROOT)
    text = ""
    if not code:
        code, text = c.run([vvp, "-N", work / "core_tb_trace.vvp", f"+VECTOR_DIR={c.ascii_path(vectors)}",
                            f"+OUTPUT_DIR={c.ascii_path(work / 'core_tb_out')}", f"+TRACE={c.ascii_path(ref)}"],
                           ev / "core_tb_trace_run.log", cwd=c.ROOT, timeout=1800)
    want_line = (f"PASS: course core_tb cases={n} checked_lanes={n * c.EXPECT_CHECKS} mismatches=0 "
                 f"cycles={n * c.EXPECT_CYCLES}")
    ref_lines = len(ref.read_text(encoding="ascii").splitlines()) if ref.exists() else 0
    ref_ok = not code and want_line in text and ref_lines == n * c.EXPECT_CYCLES
    summary["reference"] = {"command": "iverilog -s core_tb -s ax_tb_trace", "exit": code,
                            "regression_line_found": want_line in text, "expected_line": want_line,
                            "trace_lines": ref_lines, "trace_sha256": c.sha256(ref) if ref.exists() else None}
    print(f"AX_SIM_REFERENCE {'OK' if ref_ok else 'BAD'} lines={ref_lines}")
    if not ref_ok:
        errors.append("reference core_tb.v trace run failed")

    # ---- board self-test simulations ----
    # The board sources use the same patched SRAM copies as the Vivado build;
    # the core_tb.v reference above uses main's files unchanged.
    patched, summary["sram_fix"] = c.patch_srams(work / "rtl_fix")
    for variant in ("base", "corrupt"):
        mem = work / "mem" / variant
        hdr = work / f"ax_mem_dir_{variant}.vh"
        hdr.write_text(f'`define AX_MEM_DIR "{c.ascii_path(mem)}/"\n', encoding="ascii")
        files = [c.ascii_path(hdr)] + [c.ascii_path(p) for p in c.source_paths(board_srcs, patched)]
        for sim in args.sims.split(","):
            name = f"{sim}_{variant}"
            d = work / name
            d.mkdir()
            trace = d / "board_trace.txt"
            if sim == "iverilog":
                code, _ = c.run([iverilog, "-g2005", "-Wall", "-o", d / "ax.vvp", "-s", "tb_ax_selftest"] + files,
                                ev / f"{name}_compile.log", cwd=d)
                if not code:
                    code = c.run([vvp, "-n", d / "ax.vvp", f"+NCASES={n}", f"+TRACE={c.ascii_path(trace)}"],
                                 ev / f"{name}_run.log", cwd=d, timeout=1800)[0]
            elif sim == "xsim":
                vb = Path(args.vivado_bin)
                code, _ = c.run([c.tool(vb, "xvlog.bat")] + files, ev / f"{name}_xvlog.log", cwd=d)
                if not code:
                    code = c.run([c.tool(vb, "xelab.bat"), "-debug", "off", "tb_ax_selftest", "-s", "ax_sim"],
                                 ev / f"{name}_xelab.log", cwd=d)[0]
                if not code:
                    # xsim.bat is a cmd.exe batch file, which splits "NCASES=7" at
                    # the "="; pass the plusargs through an option file instead.
                    opts = d / "xsim_opts.txt"
                    opts.write_text(f"--testplusarg NCASES={n}\n--testplusarg TRACE={c.ascii_path(trace)}\n",
                                    encoding="ascii")
                    code = c.run([c.tool(vb, "xsim.bat"), "ax_sim", "-R", "-f", c.ascii_path(opts)],
                                 ev / f"{name}_run.log", cwd=d, timeout=3600)[0]
            else:
                sys.exit(f"unknown simulator {sim}")
            log = ev / f"{name}_run.log"
            rows = c.parse_results(log.read_text(encoding="utf-8")) if log.exists() else []
            errs = [f"tool exit code {code}"] if code else []
            if len(rows) != n + 1:
                errs.append(f"expected {n + 1} AX_SIM_RESULT rows, got {len(rows)}")
            errs += c.check_rows(rows, manifests[variant])
            diff = first_difference(ref, trace)
            if diff:
                errs.append(f"board trace differs from core_tb.v trace: {diff}")
            summary["runs"][name] = {"rows": rows, "trace_equal": diff is None,
                                     "trace_sha256": c.sha256(trace) if trace.exists() else None,
                                     "errors": errs, "ok": not errs}
            print(f"AX_SIM_CASE {name} {'OK' if not errs else 'BAD'} trace_equal={int(diff is None)} "
                  f"{'; '.join(errs)}")
            errors += [f"{name}: {e}" for e in errs]

    summary["errors"] = errors
    summary["ok"] = not errors
    (ev / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(f"AX_SIM_{'PASS' if not errors else 'FAIL'} tag={tag} evidence={c.rel(ev)}")
    sys.exit(0 if not errors else 1)


if __name__ == "__main__":
    main()
