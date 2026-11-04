"""Stage evidence + per-stage cycle baseline (verify session 2026-11-03). Scratch copy only.

Copies <hw> to Part4_Verification/work/verify34/probe, inserts into the COPY of core_tb.v:
  * `$display("STAMP <boundary> kij=<k> cycles=<n>")` at every stage boundary of the template flow,
  * an always @(posedge clk) event counter that samples the core ports (inst_q, relu_q, ofifo_valid) and
    a few corelet/core internal nets (l0 write enables, kernel shift, exec start, array push, pmem_d),
then runs the course Icarus flow (`iverilog -o compiled -c filelist`, `vvp compiled`) for samples 0..2.
The real core_tb.v is never modified. Usage (repo root):
  python -B docs/verify/2026-11-03/scripts/stage_probe.py --hw Part4_Verification/work/v34_after/hardware
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
VEC = ROOT / "Part4_Verification/vectors/course-template-best"


def stamp(name, kij="kij"):
    return f'$display("STAMP {name} kij=%0d cycles=%0d", {kij}, cycles);'


INSERTS = [  # (anchor, before?, text)
    ("integer error;\n", False, "integer wsum, wmin, wmax, wn, pl;\n"
     "integer p_xw_act, p_xw_wgt, p_xa_min, p_xa_max, p_xwg_min, p_xwg_max, p_l0w, p_shift, p_l0a, p_exec, p_push,\n"
     "        p_pop, p_pw_raw, p_pr_min, p_pr_max, p_pw_acc, p_pw_relu, p_neg_acc, p_neg_relu, p_acc0, p_acc1, p_ififo, p_l0rd;\n"),
    ("  /////// Activation data writing to memory ///////", True,
     "  wsum=0; wmin=100000; wmax=0; wn=0;\n  " + stamp("reset_done", "-1") + "\n"),
    ("  $fclose(x_file);\n", False, "  " + stamp("act_l1_done", "-1") + "\n"),
    ("    /////// Kernel data writing to memory ///////", True, "    " + stamp("kij_reset_done") + "\n"),
    ("    /////// Kernel data writing to L0 ///////", True, "    " + stamp("kernel_l1_done") + "\n"),
    ("    /////// Kernel loading to PEs ///////", True, "    " + stamp("kernel_l0_done") + "\n"),
    ("    ////// provide some intermission to clear up the kernel loading ///", True, "    " + stamp("kernel_pe_done") + "\n"),
    ("    /////// Activation data writing to L0 ///////", True, "    " + stamp("intermission_done") + "\n"),
    ("      if (ofifo_valid !== 1'b1) begin", True,
     "      wsum=wsum+wait_cycles; wn=wn+1; if (wait_cycles<wmin) wmin=wait_cycles; if (wait_cycles>wmax) wmax=wait_cycles;\n"),
    ("    //////// OFIFO READ ////////", True, "    " + stamp("nij_loop_done") + "\n"),
    ("  c_kij_done = cycles;\n", False, "  " + stamp("stages1to5_done", "-1") + "\n"),
    ("  c_acc_done = cycles;\n", False, "  " + stamp("stage6_done", "-1") + "\n"),
    ("  c_relu_done = cycles;\n", False, "  " + stamp("stage7_done", "-1") + "\n"),
    ("  if (error == 0) begin\n  \t$display(\"############ No error detected", True,
     '  $display("PROBE wait_ofifo_valid_cycles n=%0d sum=%0d min=%0d max=%0d", wn, wsum, wmin, wmax);\n'
     '  $display("PROBE xmem_write_act n=%0d addr=%0d..%0d", p_xw_act, p_xa_min, p_xa_max);\n'
     '  $display("PROBE xmem_write_wgt n=%0d addr=%0d..%0d", p_xw_wgt, p_xwg_min, p_xwg_max);\n'
     '  $display("PROBE l0_weight_write n=%0d", p_l0w);\n'
     '  $display("PROBE kernel_shift_to_pe n=%0d", p_shift);\n'
     '  $display("PROBE l0_act_write n=%0d", p_l0a);\n'
     '  $display("PROBE exec_start n=%0d", p_exec);\n'
     '  $display("PROBE array_push_ofifo n=%0d", p_push);\n'
     '  $display("PROBE ofifo_pop n=%0d pmem_write_raw n=%0d addr=%0d..%0d", p_pop, p_pw_raw, p_pr_min, p_pr_max);\n'
     '  $display("PROBE sfu_acc_identity n=%0d sfu_acc_relu n=%0d", p_acc0, p_acc1);\n'
     '  $display("PROBE pmem_write_acc512 n=%0d negative_lanes=%0d", p_pw_acc, p_neg_acc);\n'
     '  $display("PROBE pmem_write_relu768 n=%0d negative_lanes=%0d", p_pw_relu, p_neg_relu);\n'
     '  $display("PROBE ififo_bits_active_cycles n=%0d l0_rd_cycles n=%0d", p_ififo, p_l0rd);\n'),
]

PROBE_BLOCK = r"""
// ---- verify-session probe (scratch copy only; samples core ports + a few internal nets) ----
initial begin
  p_xw_act=0; p_xw_wgt=0; p_xa_min=4096; p_xa_max=0; p_xwg_min=4096; p_xwg_max=0; p_l0w=0; p_shift=0; p_l0a=0;
  p_exec=0; p_push=0; p_pop=0; p_pw_raw=0; p_pr_min=4096; p_pr_max=0; p_pw_acc=0; p_pw_relu=0; p_neg_acc=0;
  p_neg_relu=0; p_acc0=0; p_acc1=0; p_ififo=0; p_l0rd=0;
end
always @(posedge clk) begin
  if (!inst_q[19] && !inst_q[18]) begin
    if (inst_q[17:7] < 1024) begin p_xw_act=p_xw_act+1; if (inst_q[17:7]<p_xa_min) p_xa_min=inst_q[17:7]; if (inst_q[17:7]>p_xa_max) p_xa_max=inst_q[17:7]; end
    else begin p_xw_wgt=p_xw_wgt+1; if (inst_q[17:7]<p_xwg_min) p_xwg_min=inst_q[17:7]; if (inst_q[17:7]>p_xwg_max) p_xwg_max=inst_q[17:7]; end
  end
  if (core_instance.u_corelet.l0_weight_we === 1'b1) p_l0w=p_l0w+1;
  if (core_instance.u_corelet.load_d === 1'b1) p_shift=p_shift+1;
  if (core_instance.u_corelet.l0_act_we === 1'b1) p_l0a=p_l0a+1;
  if (core_instance.u_corelet.exec_start === 1'b1) p_exec=p_exec+1;
  if (core_instance.u_corelet.array_out_valid === 1'b1) p_push=p_push+1;
  if (inst_q[6] && ofifo_valid === 1'b1) begin
    p_pop=p_pop+1;
    if (!inst_q[32] && !inst_q[31]) begin p_pw_raw=p_pw_raw+1; if (inst_q[30:20]<p_pr_min) p_pr_min=inst_q[30:20]; if (inst_q[30:20]>p_pr_max) p_pr_max=inst_q[30:20]; end
  end
  if (!inst_q[32] && !inst_q[31] && !inst_q[6]) begin
    if (inst_q[30:20] >= ACC_BASE && inst_q[30:20] < ACC_BASE+len_onij) begin
      p_pw_acc=p_pw_acc+1;
      for (pl=0; pl<col; pl=pl+1) if (core_instance.pmem_d[psum_bw*pl+psum_bw-1] !== 1'b0) p_neg_acc=p_neg_acc+1;
    end
    if (inst_q[30:20] >= RELU_BASE && inst_q[30:20] < RELU_BASE+len_onij) begin
      p_pw_relu=p_pw_relu+1;
      for (pl=0; pl<col; pl=pl+1) if (core_instance.pmem_d[psum_bw*pl+psum_bw-1] !== 1'b0) p_neg_relu=p_neg_relu+1;
    end
  end
  if (inst_q[33] && !relu_q) p_acc0=p_acc0+1;
  if (inst_q[33] && relu_q) p_acc1=p_acc1+1;
  if (inst_q[5] || inst_q[4]) p_ififo=p_ififo+1;
  if (inst_q[3]) p_l0rd=p_l0rd+1;
end
"""


def instrument(src):
    t = src
    for anchor, before, text in INSERTS:
        if t.count(anchor) != 1:
            raise SystemExit(f"anchor count {t.count(anchor)}: {anchor!r}")
        t = t.replace(anchor, text + anchor if before else anchor + text)
    i = t.rfind("endmodule")
    return t[:i] + PROBE_BLOCK + "\n" + t[i:]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--hw", type=Path, required=True)
    ap.add_argument("--work", type=Path, default=ROOT / "Part4_Verification/work/verify34/probe")
    a = ap.parse_args()
    shutil.rmtree(a.work, ignore_errors=True)
    hw = a.work / "hardware"
    shutil.copytree(a.hw / "verilog", hw / "verilog")
    (hw / "sim").mkdir(parents=True)
    shutil.copy2(a.hw / "sim/filelist", hw / "sim/filelist")
    tb = hw / "verilog/core_tb.v"
    tb.write_text(instrument(tb.read_text(encoding="utf-8")), encoding="utf-8", newline="\n")
    sim = hw / "sim"
    p = subprocess.run(["iverilog", "-o", "compiled", "-c", "filelist"], cwd=sim, capture_output=True, text=True)
    assert p.returncode == 0, p.stdout + p.stderr
    out = {}
    logdir = HERE.parent / "logs"
    for k in range(3):
        s = f"sample-0000{k}"
        shutil.rmtree(hw / "datafiles", ignore_errors=True)
        shutil.copytree(VEC / s / "v2026", hw / "datafiles")
        r = subprocess.run(["vvp", "compiled"], cwd=sim, capture_output=True, text=True)
        log = r.stdout + r.stderr
        (logdir / f"P1_stage_probe_sample{k}.log").write_text(
            "\n".join(l for l in log.splitlines() if "Data matched" not in l) + "\n", encoding="utf-8")
        st = [(m.group(1), int(m.group(2)), int(m.group(3)))
              for m in re.finditer(r"STAMP (\S+) kij=(-?\d+) cycles=(\d+)", log)]
        probe = {m.group(1): m.group(2) for m in re.finditer(r"PROBE (\S+) (.*)", log)}
        pos = {}
        for (n, kij, c) in st:
            pos[(n, kij)] = c
        seg = {"reset_initial": pos[("reset_done", -1)],
               "S1a_activation_to_xmem": pos[("act_l1_done", -1)] - pos[("reset_done", -1)]}
        names = ["kij_reset", "S1b_kernel_to_xmem", "S2a_kernel_xmem_to_L0", "S2b_kernel_L0_to_PE", "intermission",
                 "S3_4_5_per_nij_loop"]
        b = ["kij_reset_done", "kernel_l1_done", "kernel_l0_done", "kernel_pe_done", "intermission_done", "nij_loop_done"]
        for n in names:
            seg[n] = 0
        prev_end = pos[("act_l1_done", -1)]
        for kij in range(9):
            marks = [pos[(x, kij)] for x in b]
            seg["kij_reset"] += marks[0] - prev_end
            for i in range(1, 6):
                seg[names[i]] += marks[i] - marks[i - 1]
            prev_end = marks[5]
        seg["tail_after_kij_loop"] = pos[("stages1to5_done", -1)] - prev_end
        seg["S6_accumulate_storeback"] = pos[("stage6_done", -1)] - pos[("stages1to5_done", -1)]
        seg["S7_relu_storeback"] = pos[("stage7_done", -1)] - pos[("stage6_done", -1)]
        m = re.search(r"CORE_TB_CYCLES total=(\d+)", log)
        seg["readback_and_end"] = int(m.group(1)) - pos[("stage7_done", -1)]
        seg["total"] = int(m.group(1))
        out[s] = {"pass": "CORE_TB_PASS" in log and "CORE_TB_FAIL" not in log, "segments": seg, "probe": probe}
        print(s, json.dumps(out[s]))
    (logdir / "P1_stage_probe.json").write_text(json.dumps(out, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
