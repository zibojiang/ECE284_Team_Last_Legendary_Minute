"""Verify-session regression (2026-11-03): course flow under Icarus and XSim, negatives, mutations.

  python -B docs/verify/2026-11-03/scripts/regress.py --hw <submission>/hardware --tag before [--xsim-bin DIR] [--mutations]

For every case the datafiles/ folder of a COPY of <hw> is rebuilt from the course-template vectors, then
from sim/:  Icarus: `iverilog -o compiled -c filelist` (once, no flags) and `vvp compiled [+check_intermediate]`;
            XSim:   `xvlog <filelist entries>`, `xelab work.core_tb -s core_tb_sim`, `xsim core_tb_sim -R`.
The verdict is PASS only with CORE_TB_PASS and no CORE_TB_FAIL/MISMATCH/FILE_ERROR/WATCHDOG/Data ERROR line;
a run over the time limit is HANG. Icarus and XSim transcripts (TB lines only) must be identical.
--mutations: one RTL mutation at a time in a scratch copy (never the real RTL), Icarus only, must FAIL.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
VEC = ROOT / "Part4_Verification/vectors/course-template-best"
sys.path.insert(0, str(HERE))
import golden_tieback as gt  # noqa: E402  (my own golden, decodes the text files)

S = ["sample-00000", "sample-00001", "sample-00002"]
BAD = ("CORE_TB_FAIL", "MISMATCH", "FILE_ERROR", "WATCHDOG", "Data ERROR")
TB_LINE = re.compile(r"^(CORE_TB_|MISMATCH|FILE_ERROR|WATCHDOG|sfpout|answer|\s*\d+-th output|#{6,}|PARAMETER_ERROR)")


# ---------------------------------------------------------------- datafile builders
def put(data, sample, ver, rename=None):
    for f in (VEC / sample / ver).iterdir():
        shutil.copy2(f, data / ((rename or {}).get(f.name, f.name)))


def data_idx(text):
    lines = text.split("\n")
    return lines, [i for i, l in enumerate(lines) if l.strip() and not l.strip().startswith("#")]


def flip(path, nth, bit_from_right):
    lines, idx = data_idx(path.read_text(encoding="ascii"))
    i = idx[nth]
    s = list(lines[i].rstrip("\r"))
    p = len(s) - 1 - bit_from_right
    s[p] = "1" if s[p] == "0" else "0"
    lines[i] = "".join(s)
    path.write_text("\n".join(lines), encoding="ascii", newline="")


def relu_out(act_lines, wgt_lines):
    a = [gt.lanes(l, 4, 8, False) for l in act_lines]
    w = [[gt.lanes(wgt_lines[k * 8 + oc], 4, 8, True) for oc in range(8)] for k in range(9)]
    out = []
    for oi in range(4):
        for oj in range(4):
            out.append([max(0, sum(a[(oi + ki) * 6 + oj + kj][ic] * w[ki * 3 + kj][oc][ic]
                                   for ki in range(3) for kj in range(3) for ic in range(8))) for oc in range(8)])
    return out


def visible_flip(kind, sample="sample-00000", start=0):
    """First (line, bit) flip of input/weight that my golden says changes psum.txt."""
    d = VEC / sample / "v2026"
    act, wgt = gt.data_lines(d / "input.txt"), gt.data_lines(d / "weight.txt")
    ref = relu_out(act, wgt)
    tgt = act if kind == "act" else wgt
    for n in list(range(start, len(tgt))) + list(range(start)):
        for b in range(31, -1, -1):
            t = list(tgt)
            s = list(t[n]); p = 31 - b; s[p] = "1" if s[p] == "0" else "0"; t[n] = "".join(s)
            new = relu_out(t, wgt) if kind == "act" else relu_out(act, t)
            if new != ref:
                return n, b, sum(x != y for r1, r2 in zip(ref, new) for x, y in zip(r1, r2))
    raise RuntimeError("no visible flip")


def crlf(data):
    for f in data.iterdir():
        f.write_bytes(f.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))


def strip_headers(data):
    for f in data.iterdir():
        _, idx = data_idx(f.read_text(encoding="ascii"))
        lines = f.read_text(encoding="ascii").split("\n")
        f.write_text("\n".join(lines[i] for i in idx) + "\n", encoding="ascii", newline="")


def cases():
    c = []
    for s in S:
        c.append((f"pos_{s[-1]}_v2026", "PASS", lambda d, s=s: put(d, s, "v2026"), False))
        c.append((f"pos_{s[-1]}_v2026_inter", "PASS", lambda d, s=s: put(d, s, "v2026"), True))
        c.append((f"pos_{s[-1]}_v2025", "PASS", lambda d, s=s: put(d, s, "v2025"), False))
    c.append(("pos_0_v2025_inter", "PASS", lambda d: put(d, S[0], "v2025"), True))
    c.append(("pos_1_readme_names", "PASS", lambda d: put(d, S[1], "v2026", {"input.txt": "activation.txt"}), False))
    c.append(("pos_0_crlf_all_files", "PASS", lambda d: (put(d, S[0], "v2026"), crlf(d)), True))
    c.append(("pos_0_v2025_crlf", "PASS", lambda d: (put(d, S[0], "v2025"), crlf(d)), False))
    c.append(("pos_0_no_headers", "PASS", lambda d: (put(d, S[0], "v2026"), strip_headers(d)), True))

    def pre_relu(d):
        put(d, S[0], "v2026"); shutil.copy2(d / "psum_acc.txt", d / "psum.txt")
    c.append(("pos_0_pre_relu_expected", "PASS", pre_relu, False))
    # ---------------- negatives
    c.append(("neg_bad_psum_bit", "FAIL", lambda d: (put(d, S[0], "v2026"), flip(d / "psum.txt", 7, 0)), False))
    c.append(("neg_bad_psum_v2025", "FAIL", lambda d: (put(d, S[0], "v2025"), flip(d / "out.txt", 12, 40)), False))
    wn, wb, wc = visible_flip("wgt", start=40)
    c.append((f"neg_bad_weight_l{wn}_b{wb}", "FAIL", lambda d: (put(d, S[0], "v2026"), flip(d / "weight.txt", wn, wb)), False))
    an, ab, ac = visible_flip("act", start=14)
    c.append((f"neg_bad_act_l{an}_b{ab}", "FAIL", lambda d: (put(d, S[0], "v2026"), flip(d / "input.txt", an, ab)), False))

    def trunc(d):
        put(d, S[0], "v2026"); f = d / "psum.txt"; lines, idx = data_idx(f.read_text())
        f.write_text("\n".join(lines[:idx[-1]]) + "\n", newline="")
    c.append(("neg_truncated_psum", "FAIL", trunc, False))

    def extra(d):
        put(d, S[0], "v2026"); f = d / "psum.txt"; lines, idx = data_idx(f.read_text())
        f.write_text(f.read_text() + lines[idx[-1]] + "\n", newline="")
    c.append(("neg_extra_psum_line", "FAIL", extra, False))
    c.append(("neg_other_image_psum_s1", "FAIL",
              lambda d: (put(d, S[0], "v2026"), shutil.copy2(VEC / S[1] / "v2026/psum.txt", d / "psum.txt")), False))
    c.append(("neg_other_image_psum_s2_v2025", "FAIL",
              lambda d: (put(d, S[0], "v2025"), shutil.copy2(VEC / S[2] / "v2025/out.txt", d / "out.txt")), False))

    def garbage(d):
        put(d, S[0], "v2026"); f = d / "psum.txt"; lines, idx = data_idx(f.read_text())
        lines[idx[3]] = "0102" + lines[idx[3]][4:]; f.write_text("\n".join(lines), newline="")
    c.append(("neg_non_binary_psum_line", "FAIL", garbage, False))
    for miss in ("psum.txt", "input.txt", "weight.txt", "acc_address.txt"):
        c.append((f"neg_missing_{miss.split('.')[0]}", "FAIL",
                  lambda d, m=miss: (put(d, S[0], "v2026"), (d / m).unlink()), False))
    c.append(("neg_missing_kij5_v2025", "FAIL",
              lambda d: (put(d, S[0], "v2025"), (d / "weight_itile0_otile0_kij5.txt").unlink()), False))
    c.append(("neg_missing_all_datafiles", "FAIL", lambda d: None, False))
    c.append(("neg_ambiguous_activation", "FAIL",
              lambda d: (put(d, S[0], "v2026"), shutil.copy2(d / "input.txt", d / "activation.txt")), False))
    c.append(("neg_ambiguous_expected", "FAIL",
              lambda d: (put(d, S[0], "v2026"), shutil.copy2(VEC / S[0] / "v2025/out.txt", d / "out.txt")), False))
    c.append(("neg_missing_psum_kij_inter", "FAIL",
              lambda d: (put(d, S[0], "v2026"), (d / "psum_kij.txt").unlink()), True))
    info = {"bad_weight_flip": {"line": wn, "bit": wb, "changed_outputs": wc},
            "bad_act_flip": {"line": an, "bit": ab, "changed_outputs": ac}}
    return c, info


# ---------------------------------------------------------------- tool runs
def run(cmd, cwd, limit=300):
    t0 = time.time()
    try:
        p = subprocess.run(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                           errors="replace", timeout=limit)
        return p.returncode, p.stdout, round(time.time() - t0, 1)
    except subprocess.TimeoutExpired as e:
        return "TIMEOUT", (e.stdout or "") if isinstance(e.stdout, str) else "", round(time.time() - t0, 1)


def parse(rc, out):
    if rc == "TIMEOUT":
        v = "HANG"
    else:
        v = "PASS" if ("CORE_TB_PASS" in out and not any(b in out for b in BAD)) else "FAIL"
    m = re.search(r"CORE_TB_(?:PASS|FAIL) errors=(\d+)", out)
    k = re.search(r"checks=(\d+)", out)
    cyc = re.search(r"CORE_TB_CYCLES (.*)", out)
    reason = re.search(r"CORE_TB_FAIL .*?reason=(\S+)", out)
    tb = [l.rstrip() for l in out.splitlines() if TB_LINE.match(l)]
    return {"verdict": v, "errors": int(m.group(1)) if m else None, "checks": int(k.group(1)) if k else None,
            "cycles": cyc.group(1).strip() if cyc else None, "reason": reason.group(1) if reason else None,
            "mismatch_lines": sum(l.startswith("MISMATCH") or "Data ERROR" in l for l in tb), "_tb": tb}


def save(logdir, name, cmd, out):
    lines = out.splitlines()
    if len(lines) > 120:
        lines = lines[:70] + [f"... [{len(lines) - 110} lines trimmed by regress.py] ..."] + lines[-40:]
    (logdir / name).write_text("$ " + " ".join(map(str, cmd)) + "\n" + "\n".join(lines) + "\n", encoding="utf-8")


def tool(bin_dir, name):
    if bin_dir:
        for ext in (".bat", ".exe", ""):
            if (Path(bin_dir) / (name + ext)).exists():
                return str(Path(bin_dir) / (name + ext))
    return shutil.which(name)


# ---------------------------------------------------------------- mutations (scratch copy only)
MUTATIONS = [
    ("M1_pe_r2c7_weight_bit0_flip", "course_ws_array.v",
     ".weight_in(w[r][c]), .weight_out(w[r][c+1]),",
     ".weight_in((r==2 && c==7) ? (w[r][c] ^ 4'sd1) : w[r][c]), .weight_out(w[r][c+1]),"),
    ("M2_swap_output_columns_0_1", "corelet.v",
     "ofifo_rd ? fifo_front[32*lane +: psum_bw] : sfp_lane;",
     "ofifo_rd ? fifo_front[32*(lane==0 ? 1 : (lane==1 ? 0 : lane)) +: psum_bw] : sfp_lane;"),
    ("M3_sfu_drops_kij4", "corelet.v", None, None),  # multi-edit, see apply_mutation
    ("M4_relu_disabled", "corelet.v",
     "inst_relu ? relu_result[32*lane +: psum_bw] : sum_lane;", "sum_lane;"),
    ("M5_storeback_data_zero", "corelet.v",
     "ofifo_rd ? fifo_front[32*lane +: psum_bw] : sfp_lane;",
     "ofifo_rd ? fifo_front[32*lane +: psum_bw] : {psum_bw{1'b0}};"),
    ("M6_activation_signed", "core.v",
     "parameter integer ACT_UNSIGNED = 1", "parameter integer ACT_UNSIGNED = 0"),
    ("M7_ofifo_pop_stuck", "course_ofifo.v",
     "if (pop && !empty) read_ptr <= ~read_ptr;", "// mutated: read_ptr never advances"),
]
M3_EDITS = [
    ("reg [psum_bw*col-1:0] sfp;", "reg [psum_bw*col-1:0] sfp;\n    reg [3:0] acc_cnt;"),
    ("sfp <= {psum_bw*col{1'b0}};", "sfp <= {psum_bw*col{1'b0}};\n            acc_cnt <= 4'd0;"),
    ("if (acc) sfp <= sfp_next;", "if (acc && acc_cnt != 4'd4) sfp <= sfp_next;\n            if (acc) acc_cnt <= acc_cnt + 4'd1;"),
]


def apply_mutation(verilog, name, fname, old, new):
    f = verilog / fname
    text = f.read_text(encoding="utf-8")
    edits = M3_EDITS if name.startswith("M3") else [(old, new)]
    for o, n in edits:
        if text.count(o) != 1:
            raise SystemExit(f"mutation {name}: pattern found {text.count(o)} times in {fname}: {o}")
        text = text.replace(o, n)
    f.write_text(text, encoding="utf-8", newline="\n")


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--hw", type=Path, required=True, help="submission-style hardware/ folder (verilog/, sim/filelist)")
    ap.add_argument("--work", type=Path, default=ROOT / "Part4_Verification/work/verify34")
    ap.add_argument("--tag", required=True)
    ap.add_argument("--xsim-bin", default=None)
    ap.add_argument("--no-xsim", action="store_true")
    ap.add_argument("--mutations", action="store_true")
    a = ap.parse_args()
    logdir = HERE.parent / "logs" / f"regress_{a.tag}"
    shutil.rmtree(logdir, ignore_errors=True); logdir.mkdir(parents=True)
    work = a.work / a.tag
    shutil.rmtree(work, ignore_errors=True)
    hw = work / "hardware"
    shutil.copytree(a.hw / "verilog", hw / "verilog")
    (hw / "sim").mkdir(parents=True)
    shutil.copy2(a.hw / "sim/filelist", hw / "sim/filelist")
    sim, data = hw / "sim", hw / "datafiles"
    entries = (sim / "filelist").read_text(encoding="ascii").split()
    summary = {"tag": a.tag, "hw_source": str(a.hw), "cases": {}, "compile": {}}
    iv, vvp = tool(None, "iverilog"), tool(None, "vvp")
    rc, out, t = run([iv, "-o", "compiled", "-c", "filelist"], sim)
    save(logdir, "compile.iverilog.log", ["iverilog", "-o", "compiled", "-c", "filelist"], out)
    summary["compile"]["iverilog"] = {"rc": rc, "output_lines": len(out.splitlines()), "s": t}
    use_x = not a.no_xsim
    if use_x:
        xv, xe, xs = (tool(a.xsim_bin, n) for n in ("xvlog", "xelab", "xsim"))
        rc1, o1, _ = run([xv, *entries], sim); save(logdir, "compile.xvlog.log", ["xvlog", *entries], o1)
        rc2, o2, _ = run([xe, "work.core_tb", "-s", "core_tb_sim", "--mt", "off"], sim)
        save(logdir, "compile.xelab.log", ["xelab", "work.core_tb", "-s", "core_tb_sim", "--mt", "off"], o2)
        summary["compile"]["xsim"] = {"xvlog_rc": rc1, "xelab_rc": rc2,
                                      "warnings": [l for l in (o1 + o2).splitlines() if l.startswith(("WARNING", "ERROR"))]}
    cl, info = cases()
    summary["flip_info"] = info
    all_ok = True
    for name, expect, setup, inter in cl:
        shutil.rmtree(data, ignore_errors=True); data.mkdir()
        setup(data)
        row = {"expect": expect, "plusarg": "+check_intermediate" if inter else ""}
        cmd = [vvp, "compiled"] + (["+check_intermediate"] if inter else [])
        rc, out, t = run(cmd, sim)
        save(logdir, f"{name}.vvp.log", ["vvp", "compiled"] + cmd[2:], out)
        row["iverilog"] = parse(rc, out); row["iverilog"]["s"] = t
        if use_x:
            cmd = [xs, "core_tb_sim", "-R"] + (["-testplusarg", "check_intermediate"] if inter else [])
            rc, out, t = run(cmd, sim)
            save(logdir, f"{name}.xsim.log", ["xsim"] + cmd[1:], out)
            row["xsim"] = parse(rc, out); row["xsim"]["s"] = t
            row["same_tb_transcript"] = row["iverilog"]["_tb"] == row["xsim"]["_tb"]
        ok = row["iverilog"]["verdict"] == expect and (not use_x or (row["xsim"]["verdict"] == expect and row["same_tb_transcript"]))
        row["ok"] = ok; all_ok &= ok
        for k in ("iverilog", "xsim"):
            if k in row:
                row[k].pop("_tb")
        summary["cases"][name] = row
        x = row.get("xsim", {})
        print(f"{name:34s} expect={expect} iverilog={row['iverilog']['verdict']}(err={row['iverilog']['errors']},"
              f"chk={row['iverilog']['checks']}) xsim={x.get('verdict')}(err={x.get('errors')},chk={x.get('checks')}) "
              f"same={row.get('same_tb_transcript')} {'OK' if ok else '<<< UNEXPECTED'}", flush=True)
    if a.mutations:
        summary["mutations"] = {}
        for name, fname, old, new in MUTATIONS:
            mhw = work / "mut" / name
            shutil.copytree(a.hw / "verilog", mhw / "verilog")
            (mhw / "sim").mkdir(parents=True)
            shutil.copy2(a.hw / "sim/filelist", mhw / "sim/filelist")
            (mhw / "datafiles").mkdir(); put(mhw / "datafiles", S[0], "v2026")
            apply_mutation(mhw / "verilog", name, fname, old, new)
            rc, out, _ = run([iv, "-o", "compiled", "-c", "filelist"], mhw / "sim")
            res = {"compile_rc": rc}
            for mode, extra in (("default", []), ("inter", ["+check_intermediate"])):
                rc, out, t = run([vvp, "compiled", *extra], mhw / "sim")
                save(logdir, f"{name}.{mode}.vvp.log", ["vvp", "compiled", *extra], out)
                p = parse(rc, out); p.pop("_tb"); res[mode] = p
            res["ok"] = res["default"]["verdict"] == "FAIL" and res["inter"]["verdict"] == "FAIL"
            all_ok &= res["ok"]
            summary["mutations"][name] = res
            print(f"{name:34s} default={res['default']['verdict']}(err={res['default']['errors']}) "
                  f"inter={res['inter']['verdict']}(err={res['inter']['errors']}) {'OK' if res['ok'] else '<<< NOT DETECTED'}",
                  flush=True)
    summary["all_ok"] = all_ok
    (logdir / "summary.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
    print(f"REGRESS_{'PASS' if all_ok else 'FAIL'} tag={a.tag} logs={logdir.relative_to(ROOT)}")
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
