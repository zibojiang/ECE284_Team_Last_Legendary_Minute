"""Simulate the multicore AX7020 board self-test before any build.

1. Extract scalable_core (alpha-scalable-multicore) and the testbench
   (multicore-testbench) at their pinned commits into work/<tag>/src/, and
   generate the ROM images (gen_mem.py, which also creates the testbench fixtures).
2. Reference traces: compile the branch's hardware/tb/scalable_core_tb.v
   (unchanged) with sim/mc_tb_trace.v as a second top level, with TILES = 3 and
   TILES = 2, and run every case on its fixtures. Each run must print the
   testbench's PASS line with the expected commands, cycles and responses.
3. For each ROM variant (base, corrupt) and simulator (iverilog, XSim): compile
   the RTL + rtl/mc_selftest.v + sim/tb_mc_selftest.v and run the self-test for
   every case (os order of mc_common.run_order). Every result row must match
   mc_common.expected_row, and each case's board trace must equal its
   testbench trace byte for byte.
The board sources use patched SRAM copies (explicit `wire` ports) and the
board fix of scalable_core.v (mc_common.SCALABLE_FIX: the release-triggered
core reset is registered); the reference uses the branch files unchanged. The
branch's testbench is also run on the board RTL and must pass with a trace equal
to its trace on the original RTL. Logs and summary.json go to
evidence/<tag>/; traces, sources and ROM images stay in work/<tag>/.
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mc_common as c  # noqa: E402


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
    args = ap.parse_args()

    work, ev = c.WORK / args.tag, c.EVIDENCE / args.tag
    if work.exists() or ev.exists():
        sys.exit(f"tag {args.tag} already used; pick a new --tag")
    work.mkdir(parents=True)
    ev.mkdir(parents=True)
    src = work / "src"
    source = c.extract_source(src)
    iverilog = c.tool(args.iverilog_bin, "iverilog.exe")
    vvp = c.tool(args.iverilog_bin, "vvp.exe")
    summary = {"tag": args.tag, "cases": [n for n, _ in c.CASES], "source": source,
               "own_sources_sha256": {s: c.sha256(c.ROOT / s) for s in c.AX_RTL + [c.SIM_TB, c.TRACE_TOP]},
               "runs": {}, "reference": {}}
    errors = []

    # ---- ROM images (and the testbench fixtures under mem/<variant>/vectors/) ----
    manifests = {}
    for variant in ("base", "corrupt"):
        mem = work / "mem" / variant
        cmd = [sys.executable, "-B", "-I", c.AX / "scripts/gen_mem.py", "--src", src, "--out", mem]
        if variant == "corrupt":
            cmd.append("--corrupt")
        if c.run(cmd, ev / f"gen_mem_{variant}.log")[0]:
            sys.exit(f"gen_mem failed ({variant})")
        manifests[variant] = json.loads((mem / "mem_manifest.json").read_text(encoding="utf-8"))
        (ev / f"mem_manifest_{variant}.json").write_text(json.dumps(manifests[variant], indent=2) + "\n",
                                                        encoding="utf-8")
    summary["program"] = manifests["base"]["program"]
    summary["corrupt"] = manifests["corrupt"]["corrupt"]

    # ---- reference traces from the branch's scalable_core_tb.v ----
    code, version = c.run([iverilog, "-V"], ev / "iverilog_version.log")
    summary["iverilog_version"] = version.splitlines()[0] if version else None
    ref_srcs = [c.ascii_path(src / s) for s in c.CORE_RTL + [c.TB]] + [c.ascii_path(c.ROOT / c.TRACE_TOP)]
    for tiles in (3, 2):
        code, _ = c.run([iverilog, "-g2005", "-Wall", "-I", "hardware/rtl", "-s", "scalable_core_tb",
                         "-s", "mc_tb_trace", f"-Pscalable_core_tb.TILES={tiles}",
                         "-o", work / f"tb{tiles}.vvp"] + ref_srcs, ev / f"tb{tiles}_compile.log", cwd=src)
        if code:
            errors.append(f"testbench TILES={tiles} compile failed")
    refs = {}
    exp = summary["program"]["expected"]
    for slot, (name, tiles) in enumerate(c.CASES):
        ref = work / f"tb_trace_{slot}.txt"
        vec = work / "mem" / "base" / "vectors" / name
        rc, text = c.run([vvp, "-N", work / f"tb{tiles}.vvp", f"+VECTOR_DIR={c.ascii_path(vec)}",
                          f"+TRACE={c.ascii_path(ref)}"], ev / f"tb_{name}.log", cwd=src, timeout=1800)
        e = exp[str(tiles)]
        want = (f"PASS scalable_core_tb: cores=2 tiles={tiles} waves={2 if tiles == 3 else 1} "
                f"commands={e['commands']} cycles={e['cycles']}")
        lines = len(ref.read_text(encoding="ascii").splitlines()) if ref.exists() else 0
        ok = not rc and want in text and lines == e["cycles"]
        summary["reference"][name] = {"exit": rc, "pass_line_found": want in text, "expected_prefix": want,
                                      "trace_lines": lines, "trace_sha256": c.sha256(ref) if ref.exists() else None}
        print(f"AX_SIM_REFERENCE {name} {'OK' if ok else 'BAD'} lines={lines}")
        if not ok:
            errors.append(f"reference testbench run {name} failed")
        refs[slot] = ref

    # ---- board RTL: patched SRAMs and the loop fix of scalable_core.v ----
    core, summary["rtl_fix"] = c.board_rtl(work / "rtl_fix", src)
    # The branch's testbench, unchanged, must also pass on the board RTL with a
    # trace identical to the one it produces on the original RTL.
    summary["board_rtl_testbench"] = {}
    fix_srcs = [c.ascii_path(p) for p in core] + [c.ascii_path(src / c.TB), c.ascii_path(c.ROOT / c.TRACE_TOP)]
    for tiles in (3, 2):
        code, _ = c.run([iverilog, "-g2005", "-Wall", "-s", "scalable_core_tb", "-s", "mc_tb_trace",
                         f"-Pscalable_core_tb.TILES={tiles}", "-o", work / f"tbfix{tiles}.vvp"] + fix_srcs,
                        ev / f"tbfix{tiles}_compile.log", cwd=src)
        if code:
            errors.append(f"testbench TILES={tiles} compile on the board RTL failed")
    for slot, (name, tiles) in enumerate(c.CASES):
        fix = work / f"tbfix_trace_{slot}.txt"
        vec = work / "mem" / "base" / "vectors" / name
        rc, text = c.run([vvp, "-N", work / f"tbfix{tiles}.vvp", f"+VECTOR_DIR={c.ascii_path(vec)}",
                          f"+TRACE={c.ascii_path(fix)}"], ev / f"tbfix_{name}.log", cwd=src, timeout=1800)
        want = summary["reference"][name]["expected_prefix"]
        diff = first_difference(refs[slot], fix)
        ok = not rc and want in text and diff is None
        summary["board_rtl_testbench"][name] = {"exit": rc, "pass_line_found": want in text,
                                                "trace_equal_to_original_rtl": diff is None}
        print(f"AX_SIM_BOARD_RTL_TB {name} {'OK' if ok else 'BAD'} trace_equal={int(diff is None)}")
        if not ok:
            errors.append(f"testbench on the board RTL failed for {name}: exit {rc}, diff {diff}")

    # ---- board self-test simulations ----
    board = core + [c.ROOT / s for s in c.AX_RTL + [c.SIM_TB]]
    n = len(c.CASES)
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
            prefix = d / "board_trace_"
            plus = [f"NCASES={n}", f"TRACE={c.ascii_path(prefix)}"]
            if sim == "iverilog":
                code, _ = c.run([iverilog, "-g2005", "-Wall", "-o", d / "mc.vvp", "-s", "tb_mc_selftest"] + files,
                                ev / f"{name}_compile.log", cwd=d)
                if not code:
                    code = c.run([vvp, "-n", d / "mc.vvp"] + [f"+{p}" for p in plus],
                                 ev / f"{name}_run.log", cwd=d, timeout=3600)[0]
            elif sim == "xsim":
                vb = Path(args.vivado_bin)
                code, _ = c.run([c.tool(vb, "xvlog.bat")] + files, ev / f"{name}_xvlog.log", cwd=d)
                if not code:
                    code = c.run([c.tool(vb, "xelab.bat"), "-debug", "off", "tb_mc_selftest", "-s", "mc_sim"],
                                 ev / f"{name}_xelab.log", cwd=d)[0]
                if not code:
                    # xsim.bat (cmd.exe) splits "NCASES=4" at the "="; use an option file.
                    opts = d / "xsim_opts.txt"
                    opts.write_text("".join(f"--testplusarg {p}\n" for p in plus), encoding="ascii")
                    code = c.run([c.tool(vb, "xsim.bat"), "mc_sim", "-R", "-f", c.ascii_path(opts)],
                                 ev / f"{name}_run.log", cwd=d, timeout=3600)[0]
            else:
                sys.exit(f"unknown simulator {sim}")
            log = ev / f"{name}_run.log"
            rows = c.parse_results(log.read_text(encoding="utf-8")) if log.exists() else []
            errs = [f"tool exit code {code}"] if code else []
            if len(rows) != len(order):
                errs.append(f"expected {len(order)} AX_SIM_RESULT rows, got {len(rows)}")
            got = [int(r["case"]) for r in rows]
            if got != order[:len(rows)]:
                errs.append(f"run order {got} != {order}")
            errs += c.check_rows(rows, manifests[variant])
            equal = {}
            for slot, (cname, _) in enumerate(c.CASES):
                diff = first_difference(refs[slot], Path(f"{prefix}{slot}.txt"))
                equal[cname] = diff is None
                if diff:
                    errs.append(f"{cname} board trace differs from the testbench trace: {diff}")
            summary["runs"][name] = {"rows": rows, "trace_equal": equal, "errors": errs, "ok": not errs}
            print(f"AX_SIM_CASE {name} {'OK' if not errs else 'BAD'} trace_equal={equal} {'; '.join(errs)[:600]}")
            errors += [f"{name}: {e}" for e in errs]

    summary["errors"] = errors
    summary["ok"] = not errors
    (ev / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(f"AX_SIM_{'PASS' if not errors else 'FAIL'} tag={args.tag} evidence={c.rel(ev)}")
    sys.exit(0 if not errors else 1)


if __name__ == "__main__":
    main()
