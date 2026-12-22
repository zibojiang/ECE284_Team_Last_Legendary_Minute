"""Pipelined-array regression and cycle profiling with Icarus Verilog.

Usage (repository root, Python >= 3.7; on ieng6 use /software/Python/python-3.11.3/bin/python3.11):
    python -B Part3_Verification/pipelined/scripts/run_alpha2.py [--iverilog /usr/bin/iverilog] [--quick]

Every simulation follows the course flow: a fresh sim/ + datafiles/ folder per case, `iverilog -o compiled
-c filelist` (no other flags) and `vvp compiled [+plusargs]` from sim/. Designs:
  baseline : Part2_RTL/filelists/core.f + Part3_Verification/core_tb.v               (frozen course deliverable)
  alpha2   : Alpha2 filelists/core.f   + tb/core_tb_pipelined.v           (streaming array + pipelined TB)
  compat   : Alpha2 filelists/core.f   + Part3_Verification/core_tb.v               (Alpha2 RTL under the unchanged TB)
Profile builds add tb/stage_profiler.v as a second top-level module (read-only hierarchical probes).

Checks: positive cases must print CORE_TB_PASS errors=0; negative data cases, RTL mutations and a schedule
mutation must print CORE_TB_FAIL (or otherwise not PASS); one schedule mutation (S1) is informational and is
expected to PASS (see TB_MUTATIONS). An independent integer golden (written here, not
the template-vector generator) first reproduces psum_kij/psum_acc/psum for every sample and confirms that each corrupted
input really changes the expected outputs. Results: Part3_Verification/pipelined/results/<run-id>/.
"""
import argparse
import datetime as dt
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import uuid

HERE = Path(__file__).resolve().parents[1]          # Part3_Verification/pipelined
ROOT = HERE.parents[1]                              # repository root
VEC = ROOT / "Part3_Verification/vectors/course-template-psum32"
PSUM_BW = 32                                        # psum lane width of the vectors, both TBs and the RTL default
SAMPLES = ["sample-00000", "sample-00001", "sample-00002"]
BASE_F = ROOT / "Part2_RTL/filelists/core.f"
ALPHA_F = ROOT / "Part2_RTL/designs/pipelined/filelists/core.f"
BASE_TB = ROOT / "Part3_Verification/core_tb.v"
ALPHA_TB = HERE / "tb/core_tb_pipelined.v"
PROFILER = HERE / "tb/stage_profiler.v"
DESIGNS = {
    "baseline": (BASE_F, BASE_TB),
    "alpha2": (ALPHA_F, ALPHA_TB),
    "compat": (ALPHA_F, BASE_TB),
}

# ----------------------------------------------------------------------------- golden
def data_lines(path):
    out = []
    for raw in Path(path).read_text().splitlines():
        t = raw.strip()
        if t and not t.startswith("#"):
            out.append(t)
    return out


def s4(v):
    return v - 16 if v & 8 else v


def wrap_psum(v):
    v &= (1 << PSUM_BW) - 1
    return v - (1 << PSUM_BW) if v >> (PSUM_BW - 1) else v


def load_case(dd, naming):
    dd = Path(dd)
    if naming == "v2026":
        act = data_lines(dd / "input.txt")
        wl = data_lines(dd / "weight.txt")
        exp = data_lines(dd / "psum.txt")
    else:
        act = data_lines(dd / "activation_tile0.txt")
        wl = []
        for k in range(9):
            wl += data_lines(dd / f"weight_itile0_otile0_kij{k}.txt")
        exp = data_lines(dd / "out.txt")
    a = [[(int(l, 2) >> (4 * r)) & 15 for r in range(8)] for l in act]
    w = [[[s4((int(wl[k * 8 + c], 2) >> (4 * r)) & 15) for r in range(8)] for c in range(8)] for k in range(9)]
    return a, w, exp


def golden(a, w):
    raw = [[sum(a[n][r] * w[k][c][r] for r in range(8)) for c in range(8)] for k in range(9) for n in range(36)]
    acc = []
    for oi in range(4):
        for oj in range(4):
            v = [0] * 8
            for ki in range(3):
                for kj in range(3):
                    n = (oi + ki) * 6 + (oj + kj)
                    for c in range(8):
                        v[c] += raw[(ki * 3 + kj) * 36 + n][c]
            acc.append([wrap_psum(x) for x in v])
    relu = [[max(0, x) for x in v] for v in acc]
    return [[wrap_psum(x) for x in v] for v in raw], acc, relu


def vec_to_line(v):
    return "".join(format(x & ((1 << PSUM_BW) - 1), f"0{PSUM_BW}b") for x in reversed(v))


def golden_selfcheck(dd):
    a, w, exp = load_case(dd / "v2026", "v2026")
    raw, acc, relu = golden(a, w)
    ok_raw = [vec_to_line(v) for v in raw] == data_lines(dd / "v2026/psum_kij.txt")
    ok_acc = [vec_to_line(v) for v in acc] == data_lines(dd / "v2026/psum_acc.txt")
    ok_out = [vec_to_line(v) for v in relu] == exp
    a5, w5, exp5 = load_case(dd / "v2025", "v2025")
    ok_2025 = (a5 == a and w5 == w and exp5 == exp)
    return {"raw_324": ok_raw, "acc_16": ok_acc, "relu_16": ok_out, "v2025_same_data": ok_2025}


# ----------------------------------------------------------------------------- simulation
def filelist_paths(flist):
    out = []
    for line in Path(flist).read_text().splitlines():
        line = line.split("#", 1)[0].strip()
        if line:
            p = ROOT / line
            if not p.is_file():
                raise SystemExit(f"missing filelist entry {p}")
            out.append(p)
    return out


def build(out, name, rtl_files, tb, iverilog, profile=False):
    d = out / "build" / name
    (d / "sim").mkdir(parents=True)
    files = list(rtl_files) + [tb] + ([PROFILER] if profile else [])
    (d / "sim/filelist").write_text("\n".join(str(f) for f in files) + "\n")
    r = subprocess.run([iverilog, "-o", "compiled", "-c", "filelist"], cwd=d / "sim",
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True)
    (d / "compile.log").write_text(r.stdout)
    if r.returncode != 0:
        return None, r.stdout
    return d / "sim/compiled", r.stdout


def stage_data(case_dir, sample, naming, mutate=None):
    dd = case_dir / "datafiles"
    shutil.copytree(VEC / sample / naming, dd)
    if mutate:
        mutate(dd)
    return dd


def run_vvp(vvp, compiled, case_dir, plusargs, timeout=300):
    sim = case_dir / "sim"
    sim.mkdir(parents=True, exist_ok=True)
    try:
        r = subprocess.run([vvp, str(compiled)] + plusargs, cwd=sim, stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, universal_newlines=True, timeout=timeout)
        text, rc = r.stdout, r.returncode
    except subprocess.TimeoutExpired as e:
        text, rc = (e.stdout or "") + "\nRUNNER_TIMEOUT\n", -1
    vcd = sim / "core_tb.vcd"
    if vcd.exists():
        vcd.unlink()        # ~3 MB each; not needed (disk quota)
    return text, rc


def parse(text):
    res = {"verdict": "FAIL"}
    m = re.search(r"^CORE_TB_PASS errors=0 checks=(\d+)", text, re.M)
    f = re.search(r"^CORE_TB_FAIL errors=(\d+)(?: checks=(\d+))?(?:.*reason=(\S+))?", text, re.M)
    if m and not f:
        res.update(verdict="PASS", errors=0, checks=int(m.group(1)))
    elif f:
        res.update(errors=int(f.group(1)), checks=int(f.group(2)) if f.group(2) else None, reason=f.group(3))
    else:
        res.update(errors=None, reason="no_marker")
    c = re.search(r"^CORE_TB_CYCLES (.*)$", text, re.M)
    if c:
        res["cycles"] = {k: int(v) for k, v in re.findall(r"(\w+)=(\d+)", c.group(1))}
    for tag in ("PROFILE_S15", "PROFILE_OPS", "PROFILE_MAC"):
        p = re.search(rf"^{tag} (.*)$", text, re.M)
        if p:
            res[tag] = {k: int(v) for k, v in re.findall(r"(\w+)=(-?\d+)", p.group(1))}
    res["mismatch_lines"] = len(re.findall(r"^MISMATCH|Data ERROR", text, re.M))
    res["overflow_lines"] = len(re.findall(r"OFIFO_STREAM_OVERFLOW", text))
    return res


# ----------------------------------------------------------------------------- corruptions
def flip_bit(path, line_no, bit):
    """Flip bit `bit` (0 = LSB = last character) of the line_no-th data line (1-based)."""
    lines = Path(path).read_text().splitlines(keepends=True)
    k = 0
    for i, raw in enumerate(lines):
        t = raw.strip()
        if t and not t.startswith("#"):
            k += 1
            if k == line_no:
                body = raw.rstrip("\r\n")
                end = raw[len(body):]
                j = len(body) - 1 - bit
                body = body[:j] + ("1" if body[j] == "0" else "0") + body[j + 1:]
                lines[i] = body + end
                Path(path).write_text("".join(lines))
                return
    raise ValueError(f"{path} has fewer than {line_no} data lines")


def drop_last_data_line(path):
    lines = Path(path).read_text().splitlines(keepends=True)
    for i in range(len(lines) - 1, -1, -1):
        t = lines[i].strip()
        if t and not t.startswith("#"):
            del lines[i]
            break
    Path(path).write_text("".join(lines))


def changed_outputs(orig_dd, mut_dd, naming):
    a0, w0, _ = load_case(orig_dd, naming)
    a1, w1, _ = load_case(mut_dd, naming)
    _, _, r0 = golden(a0, w0)
    _, _, r1 = golden(a1, w1)
    return sum(1 for o in range(16) for c in range(8) if r0[o][c] != r1[o][c])


def pick_flip(orig_dd, naming, fname, scratch):
    """First (line, bit) of fname, sign bits first, whose flip changes the golden final output."""
    order = [3 + 4 * r for r in range(7, -1, -1)] + [b for b in range(31, -1, -1) if b % 4 != 3]
    for line in range(1, 9):
        for bit in order:
            if scratch.exists():
                shutil.rmtree(scratch)
            shutil.copytree(orig_dd, scratch)
            flip_bit(scratch / fname, line, bit)
            if changed_outputs(orig_dd, scratch, naming) > 0:
                shutil.rmtree(scratch)
                return line, bit
    raise SystemExit(f"no output-changing bit found in {fname}")


# ----------------------------------------------------------------------------- RTL mutations
MUTATIONS = [
    ("M1_deskew_lane3_short", "ofifo_stream.v",
     [("localparam integer D = 7 - c;", "localparam integer D = (c == 3) ? 3 : 7 - c;")]),
    ("M2_input_skew_short", "ws_array_stream.v",
     [("assign a[r][0]  = sa[4*r-1 -: 4];", "assign a[r][0]  = sa[4*r-5 -: 4];")]),
    ("M3_ofifo_valid_ignores_pending_pop", "corelet.v",
     [("assign ofifo_valid = (fifo_count > {2'b00, ofifo_rd});", "assign ofifo_valid = !fifo_empty;")]),
    ("M4_new_vector_clears_pes", "ws_array_stream.v",
     [(".clear(1'b0)", ".clear(in_valid)")]),
    ("M5_deskew_lane6_wrong_column", "ofifo_stream.v",
     [("else q <= col_data[32*c +: LANE_W];", "else q <= col_data[32*(c+1) +: LANE_W];")]),
    ("M6_ofifo_head_does_not_advance", "ofifo_stream.v",
     [("else st[e*VW +: VW] <= chain[(e+1)*VW +: VW];", "else st[e*VW +: VW] <= st[e*VW +: VW];")]),
    ("M7_two_entry_fifo_no_push_when_full", "ofifo_stream.v",
     [("wire push_ok = push && (!full || pop_ok);", "wire push_ok = push && !full;")],
     ("corelet.v", [(".DEPTH_LOG2(2)", ".DEPTH_LOG2(1)")])),
]
TB_MUTATIONS = [
    # (name, edits, expected verdict, note)
    ("S1_no_drain_gate_before_load", [("        if (pk >= ks) begin\n", "        if (1) begin\n")], "PASS",
     "informational: the 16-cycle kernel xmem write + L0 load before the loads already exceeds the 15-cycle "
     "array drain, so the gate (wait for the last pop of kij-1) is redundant in this schedule; it costs 8 cycles"),
    ("S2_load_while_vectors_in_flight", [("        execute = 1; l0_rd = 1; progress = 1;\n",
                                          "        execute = 1; l0_rd = 1; progress = 1;\n"
                                          "        if (st >= ncount[ks] - 7) load = 1;  // MUTATION\n")], "FAIL",
     "8 extra loads during the last 8 vectors of each kij; L0 still holds the same kernel, so after 8 shifts the "
     "weights are unchanged and only the in-flight hazard can corrupt results"),
]


def apply_edits(text, edits, what):
    for old, new in edits:
        if text.count(old) != 1:
            raise SystemExit(f"mutation pattern not unique in {what}: {old!r}")
        text = text.replace(old, new)
    return text


def mutated_rtl(out, name, mut):
    d = out / "mut" / name
    d.mkdir(parents=True)
    files = []
    groups = {mut[1]: mut[2]}
    if len(mut) > 3:
        groups[mut[3][0]] = mut[3][1]
    for f in filelist_paths(ALPHA_F):
        if f.name in groups:
            t = apply_edits(f.read_text(), groups[f.name], f.name)
            g = d / f.name
            g.write_text(t)
            files.append(g)
        else:
            files.append(f)
    return files


# ----------------------------------------------------------------------------- main
def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--iverilog", default="/usr/bin/iverilog")
    ap.add_argument("--vvp", default=None, help="default: vvp next to --iverilog")
    ap.add_argument("--work-root", type=Path, default=HERE / "work")
    ap.add_argument("--results-root", type=Path, default=HERE / "results")
    ap.add_argument("--quick", action="store_true", help="sample 0 only, no mutations")
    a = ap.parse_args(argv)
    vvp = a.vvp or str(Path(a.iverilog).with_name("vvp"))
    run_id = dt.datetime.now(dt.timezone.utc).strftime("verify-%Y%m%dT%H%M%SZ-") + uuid.uuid4().hex[:6]
    out = a.work_root.resolve() / run_id
    res_dir = a.results_root.resolve() / run_id
    (res_dir / "logs").mkdir(parents=True)
    out.mkdir(parents=True)
    ver = subprocess.run([a.iverilog, "-V"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         universal_newlines=True).stdout.splitlines()[0]
    samples = SAMPLES[:1] if a.quick else SAMPLES
    summary = {"run_id": run_id, "iverilog": ver, "iverilog_path": a.iverilog, "vvp_path": vvp,
               "flow": "iverilog -o compiled -c filelist ; vvp compiled [+plusargs] (from sim/, default flags)",
               "created_utc": dt.datetime.now(dt.timezone.utc).isoformat(), "cases": [], "builds": {},
               "golden_selfcheck": {}, "sources": {}}
    try:
        head = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"], stdout=subprocess.PIPE,
                              universal_newlines=True).stdout.strip()
        dirty = subprocess.run(["git", "-C", str(ROOT), "status", "--porcelain"], stdout=subprocess.PIPE,
                               universal_newlines=True).stdout.strip()
        summary["git"] = {"head": head, "dirty": bool(dirty)}
    except OSError:
        pass
    for f in sorted(set(filelist_paths(BASE_F) + filelist_paths(ALPHA_F) + [BASE_TB, ALPHA_TB, PROFILER])):
        summary["sources"][str(f.relative_to(ROOT))] = sha(f)

    for s in SAMPLES:
        summary["golden_selfcheck"][s] = golden_selfcheck(VEC / s)

    compiled = {}
    for name, (fl, tb) in DESIGNS.items():
        for prof in (False, True):
            key = name + ("_prof" if prof else "")
            c, log = build(out, key, filelist_paths(fl), tb, a.iverilog, profile=prof)
            summary["builds"][key] = {"ok": c is not None, "compile_output_lines": len(log.splitlines())}
            if c is None:
                print(f"BUILD_FAIL {key}\n{log}")
                return 2
            compiled[key] = c

    def case(name, build_key, sample, naming, plus, expect, mutate=None, note="", compiled_path=None):
        cd = out / "cases" / name
        cd.mkdir(parents=True)
        stage_data(cd, sample, naming, mutate)
        text, rc = run_vvp(vvp, compiled_path or compiled[build_key], cd, plus)
        (res_dir / "logs" / f"{name}.log").write_text(text)
        r = parse(text)
        r.update(name=name, build=build_key, sample=sample, naming=naming, plusargs=plus, expect=expect,
                 ok=(r["verdict"] == expect), note=note, vvp_rc=rc)
        summary["cases"].append(r)
        cyc = r.get("cycles", {})
        print(f"{'OK ' if r['ok'] else 'BAD'} {name:58s} expect={expect} got={r['verdict']} "
              f"errors={r.get('errors')} checks={r.get('checks')} total={cyc.get('total')} s1to5={cyc.get('stages1to5')}",
              flush=True)
        return r

    # ---- positive: baseline (frozen) / alpha2 / compat ----
    for s in samples:
        for naming in ("v2026", "v2025"):
            for plus in ([], ["+check_intermediate"]):
                tag = f"{s[-1]}_{naming}_{'inter' if plus else 'ta'}"
                case(f"pos_baseline_{tag}", "baseline", s, naming, plus, "PASS")
                case(f"pos_alpha2_{tag}", "alpha2", s, naming, plus, "PASS")
        for sk in (1, 2):
            case(f"pos_alpha2_skip{sk}_{s[-1]}_v2026_inter", "alpha2", s, "v2026", ["+check_intermediate", f"+skip={sk}"], "PASS")
            case(f"pos_alpha2_skip{sk}_{s[-1]}_v2025_ta", "alpha2", s, "v2025", [f"+skip={sk}"], "PASS")
        case(f"pos_compat_{s[-1]}_v2026_inter", "compat", s, "v2026", ["+check_intermediate"], "PASS")

    # ---- negative data cases (alpha2, TA default mode unless noted) ----
    s0 = SAMPLES[0]
    k8 = pick_flip(VEC / s0 / "v2025", "v2025", "weight_itile0_otile0_kij8.txt", out / "golden" / "pick")
    negs = [
        ("neg_bad_psum_line8_lsb", "v2026", [], lambda d: flip_bit(d / "psum.txt", 8, 0), None),
        ("neg_bad_weight_line41_bit31", "v2026", [], lambda d: flip_bit(d / "weight.txt", 41, 31), "v2026"),
        (f"neg_bad_weight_kij8_line{k8[0]}_bit{k8[1]}_v2025", "v2025", [],
         lambda d: flip_bit(d / "weight_itile0_otile0_kij8.txt", k8[0], k8[1]), "v2025"),
        ("neg_bad_activation_line15_bit31", "v2026", [], lambda d: flip_bit(d / "input.txt", 15, 31), "v2026"),
        ("neg_truncated_psum", "v2026", [], lambda d: drop_last_data_line(d / "psum.txt"), None),
        ("neg_bad_psum_kij_line100_inter", "v2026", ["+check_intermediate"], lambda d: flip_bit(d / "psum_kij.txt", 100, 0), None),
        ("neg_skip2_bad_activation_line15_bit31", "v2026", ["+skip=2"], lambda d: flip_bit(d / "input.txt", 15, 31), "v2026"),
    ]
    for name, naming, plus, mut, gold in negs:
        note = ""
        if gold:
            tmp = out / "golden" / name
            shutil.copytree(VEC / s0 / naming, tmp)
            mut(tmp)
            n = changed_outputs(VEC / s0 / naming, tmp, naming)
            note = f"independent golden: corruption changes {n} of 128 final output values"
            if n == 0:
                note += " (NOT a valid negative case)"
        case(name, "alpha2", s0, naming, plus, "FAIL", mutate=mut, note=note)

    # ---- RTL mutations and TB schedule mutation (must FAIL) ----
    if not a.quick:
        for mut in MUTATIONS:
            files = mutated_rtl(out, mut[0], mut)
            c, log = build(out, "mut_" + mut[0], files, ALPHA_TB, a.iverilog)
            if c is None:
                summary["cases"].append({"name": mut[0], "verdict": "COMPILE_FAIL", "expect": "FAIL", "ok": True})
                print(f"OK  {mut[0]} (compile fail)")
                continue
            case("mut_" + mut[0], None, s0, "v2026", ["+check_intermediate"], "FAIL", compiled_path=c,
                 note="RTL mutation in a scratch copy")
        for name, edits, expect, note in TB_MUTATIONS:
            d = out / "mut" / name
            d.mkdir(parents=True)
            tbm = d / "core_tb_pipelined.v"
            tbm.write_text(apply_edits(ALPHA_TB.read_text(), edits, "core_tb_pipelined.v"))
            c, log = build(out, "mut_" + name, filelist_paths(ALPHA_F), tbm, a.iverilog)
            case("mut_" + name, None, s0, "v2026", ["+check_intermediate"], expect, compiled_path=c,
                 note="schedule mutation of the pipelined TB (scratch copy): " + note)

    # ---- performance profile (TA mode, profiler build) ----
    perf = {}
    for s in samples:
        for key, plus in (("baseline", []), ("alpha2", []), ("alpha2", ["+skip=1"]), ("alpha2", ["+skip=2"]),
                          ("compat", [])):
            tag = key + ("_" + plus[0][1:].replace("=", "") if plus else "")
            r = case(f"perf_{tag}_{s[-1]}", key + "_prof", s, "v2026", plus, "PASS")
            perf.setdefault(tag, []).append({k: r.get(k) for k in ("sample", "cycles", "PROFILE_S15", "PROFILE_OPS", "PROFILE_MAC")})
    summary["perf"] = perf

    bad = [c for c in summary["cases"] if not c.get("ok")]
    summary["result"] = "ALL_EXPECTED" if not bad else f"{len(bad)}_UNEXPECTED"
    (res_dir / "summary.json").write_text(json.dumps(summary, indent=1) + "\n")
    write_md(summary, res_dir / "summary.md")
    print(f"RESULT {summary['result']} cases={len(summary['cases'])} results={res_dir}")
    return 0 if not bad else 1


def write_md(s, path):
    L = [f"# Alpha2 regression `{s['run_id']}`", "",
         f"- Simulator: `{s['iverilog']}` (`{s['iverilog_path']}`), flow: `{s['flow']}`",
         f"- git: `{s.get('git')}`", f"- Result: **{s['result']}** ({len(s['cases'])} cases)", "",
         "Independent golden self-check (raw 324 / acc 16 / relu 16 / v2025 = v2026 data):", ""]
    for k, v in s["golden_selfcheck"].items():
        L.append(f"- {k}: {v}")
    L += ["", "| case | expect | got | errors | checks | total | stages1to5 | stage6 | stage7 | note |",
          "| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |"]
    for c in s["cases"]:
        cy = c.get("cycles", {})
        L.append(f"| {c['name']} | {c['expect']} | {c['verdict']}{'' if c.get('ok') else ' **UNEXPECTED**'} | "
                 f"{c.get('errors')} | {c.get('checks')} | {cy.get('total', '')} | {cy.get('stages1to5', '')} | "
                 f"{cy.get('stage6', '')} | {cy.get('stage7', '')} | {c.get('note', '')} |")
    L += ["", "Source SHA256:", ""] + [f"- `{k}` {v}" for k, v in s["sources"].items()]
    Path(path).write_text("\n".join(L) + "\n")


if __name__ == "__main__":
    sys.exit(main())
