"""Simulate the output-stationary AX7020 board self-test before any build.

1. Extract the pinned commit of branch output_stationary to work/<tag>/src/.
2. Reference traces: compile the branch's hardware/tb/core_tb.v (unchanged)
   with sim/os_tb_trace.v as a second top level and run every case in place
   and tap-wise (+TAPWISE). Each run must print the branch's regression line,
   e.g. "PASS: course core_tb schedule=in_place cases=N checked_lanes=N*256
   mismatches=0 cycles=N*1056 check_cycles=N*96".
3. For each ROM variant (base, corrupt) and simulator (iverilog, XSim): compile
   the core closure + rtl/os_seq.v + rtl/os_selftest.v + sim/tb_os_selftest.v
   and run the 2N+1 self-test runs of os_common.run_order. Every result row
   must match os_common.expected_row, and the board traces of the in-place and
   tap-wise runs must equal the core_tb.v traces byte for byte.
The board sources use patched SRAM copies (explicit `wire` ports, see
../../baseline/scripts/common.py); the core_tb.v reference uses the branch's
files unchanged. Exit 0 only if everything matches. Logs and summary.json go
to evidence/<tag>/, traces, sources and ROM images stay in work/<tag>/.
"""
import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import os_common as c  # noqa: E402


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
    ap.add_argument("--tag", required=True)
    ap.add_argument("--trained", action="store_true", help="add the real trained Part 4 case as slot 7")
    args = ap.parse_args()

    tag = args.tag
    work, ev = c.WORK / tag, c.EVIDENCE / tag
    if work.exists() or ev.exists():
        sys.exit(f"tag {tag} already used; pick a new --tag")
    work.mkdir(parents=True)
    ev.mkdir(parents=True)
    src = work / "src"
    source = c.extract_source(src)
    vectors, trained = src / c.VECTOR_DIR, None
    if args.trained:
        import prep_trained  # noqa: E402
        vectors, trained = prep_trained.build_vector_dir(work / "vectors", src)
    cases = c.read_cases(vectors / "cases.txt")
    n = len(cases)
    iverilog = c.tool(args.iverilog_bin, "iverilog.exe")
    vvp = c.tool(args.iverilog_bin, "vvp.exe")
    summary = {"tag": tag, "cases": cases, "source": source, "trained": trained,
               "own_sources_sha256": {s: c.sha256(c.ROOT / s) for s in c.AX_RTL + [c.SIM_TB, c.TRACE_TOP]},
               "expect": {c.SCHEDULES[k]: {"checks": v[0], "cycles": v[1]} for k, v in c.EXPECT.items()},
               "runs": {}}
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

    # ---- reference traces from the branch's core_tb.v ----
    code, version = c.run([iverilog, "-V"], ev / "iverilog_version.log")
    summary["iverilog_version"] = version.splitlines()[0] if version else None
    ref_srcs = [c.ascii_path(src / s) for s in c.CORE_RTL + [c.CORE_TB]] + [c.ascii_path(c.ROOT / c.TRACE_TOP)]
    code, _ = c.run([iverilog, "-g2005", "-Wall", "-I", "hardware/rtl", "-s", "core_tb", "-s", "os_tb_trace",
                     "-o", work / "core_tb_trace.vvp"] + ref_srcs, ev / "core_tb_trace_compile.log", cwd=src)
    refs, summary["reference"] = {}, {}
    for tw, sched in c.SCHEDULES.items():
        ref = work / f"core_tb_trace_{sched}.txt"
        out = work / f"core_tb_out_{sched}"
        out.mkdir()
        text = ""
        if not code:
            cmd = [vvp, "-N", work / "core_tb_trace.vvp", f"+VECTOR_DIR={c.ascii_path(vectors)}",
                   f"+OUTPUT_DIR={c.ascii_path(out)}", f"+TRACE={c.ascii_path(ref)}"] + (["+TAPWISE"] if tw else [])
            rc, text = c.run(cmd, ev / f"core_tb_trace_{sched}.log", cwd=src, timeout=1800)
        else:
            rc = code
        checks, cycles, rb = c.EXPECT[tw]
        want = (f"PASS: course core_tb schedule={sched} cases={n} checked_lanes={n * checks} mismatches=0 "
                f"cycles={n * cycles} check_cycles={n * rb}")
        lines = len(ref.read_text(encoding="ascii").splitlines()) if ref.exists() else 0
        ok = not rc and want in text and lines == n * cycles
        summary["reference"][sched] = {"exit": rc, "regression_line_found": want in text, "expected_line": want,
                                       "trace_lines": lines, "trace_sha256": c.sha256(ref) if ref.exists() else None}
        print(f"AX_SIM_REFERENCE {sched} {'OK' if ok else 'BAD'} lines={lines}")
        if not ok:
            errors.append(f"reference core_tb.v {sched} run failed")
        refs[tw] = ref

    # ---- board self-test simulations ----
    patched, summary["sram_fix"] = c.patch_srams(work / "rtl_fix", src)
    core = [patched.get(s, src / s) for s in c.CORE_RTL]
    board = core + [c.ROOT / s for s in c.AX_RTL + [c.SIM_TB]]
    order = c.run_order(n)
    for variant in ("base", "corrupt"):
        mem = work / "mem" / variant
        hdr = work / f"ax_mem_dir_{variant}.vh"
        hdr.write_text(f'`define AX_MEM_DIR "{c.ascii_path(mem)}/"\n', encoding="ascii")
        files = [c.ascii_path(hdr)] + [c.ascii_path(p) for p in board]
        for sim in args.sims.split(","):
            name = f"{sim}_{variant}"
            d = work / name
            d.mkdir()
            traces = {0: d / "board_trace_in_place.txt", 1: d / "board_trace_tap_wise.txt"}
            plus = [f"NCASES={n}", f"TRACE_IP={c.ascii_path(traces[0])}", f"TRACE_TW={c.ascii_path(traces[1])}"]
            if sim == "iverilog":
                code, _ = c.run([iverilog, "-g2005", "-Wall", "-o", d / "os.vvp", "-s", "tb_os_selftest"] + files,
                                ev / f"{name}_compile.log", cwd=d)
                if not code:
                    code = c.run([vvp, "-n", d / "os.vvp"] + [f"+{p}" for p in plus],
                                 ev / f"{name}_run.log", cwd=d, timeout=1800)[0]
            elif sim == "xsim":
                vb = Path(args.vivado_bin)
                code, _ = c.run([c.tool(vb, "xvlog.bat")] + files, ev / f"{name}_xvlog.log", cwd=d)
                if not code:
                    code = c.run([c.tool(vb, "xelab.bat"), "-debug", "off", "tb_os_selftest", "-s", "os_sim"],
                                 ev / f"{name}_xelab.log", cwd=d)[0]
                if not code:
                    # xsim.bat (cmd.exe) splits "NCASES=7" at the "="; use an option file.
                    opts = d / "xsim_opts.txt"
                    opts.write_text("".join(f"--testplusarg {p}\n" for p in plus), encoding="ascii")
                    code = c.run([c.tool(vb, "xsim.bat"), "os_sim", "-R", "-f", c.ascii_path(opts)],
                                 ev / f"{name}_run.log", cwd=d, timeout=3600)[0]
            else:
                sys.exit(f"unknown simulator {sim}")
            log = ev / f"{name}_run.log"
            rows = c.parse_results(log.read_text(encoding="utf-8")) if log.exists() else []
            errs = [f"tool exit code {code}"] if code else []
            if len(rows) != len(order):
                errs.append(f"expected {len(order)} AX_SIM_RESULT rows, got {len(rows)}")
            got_order = [(int(r["tw"]), int(r["case"])) for r in rows]
            if got_order != order[:len(rows)]:
                errs.append(f"run order {got_order} != {order}")
            errs += c.check_rows(rows, manifests[variant])
            equal = {}
            for tw, sched in c.SCHEDULES.items():
                diff = first_difference(refs[tw], traces[tw])
                equal[sched] = diff is None
                if diff:
                    errs.append(f"{sched} board trace differs from core_tb.v trace: {diff}")
            summary["runs"][name] = {"rows": rows, "trace_equal": equal,
                                     "trace_sha256": {c.SCHEDULES[k]: c.sha256(p) if p.exists() else None
                                                      for k, p in traces.items()},
                                     "errors": errs, "ok": not errs}
            print(f"AX_SIM_CASE {name} {'OK' if not errs else 'BAD'} trace_equal={equal} {'; '.join(errs)[:400]}")
            errors += [f"{name}: {e}" for e in errs]

    summary["errors"] = errors
    summary["ok"] = not errors
    (ev / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(f"AX_SIM_{'PASS' if not errors else 'FAIL'} tag={tag} evidence={c.rel(ev)}")
    sys.exit(0 if not errors else 1)


if __name__ == "__main__":
    main()
