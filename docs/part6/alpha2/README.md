# Part6 · Alpha2 · Pipelined (streaming) systolic array

Current implementation: [RTL and filelists](../../../Part2_RTL/designs/pipelined/README.md), [regression and profiling](../../../Part3_Verification/pipelined/README.md), [Quartus flow](../../../Part4_FPGA/pipelined/README.md). This directory contains the design explanation and reports; commands below use the relocated implementation.

Since 2026-12-22 this design is the project's single-core baseline. The tables below compare it with design A
(`Part2_RTL/rtl`), the first version without pipelining, to show what pipelining changed.

One activation vector enters the 8×8 weight-stationary array **every cycle** (row-skewed input, per-column
deskew in the OFIFO), and the OFIFO is drained into the psum SRAM **while execution continues**. Core ports
and the `inst[33:0]` encoding are unchanged (no extra control bit). The testbench is still the controller;
only its kij-loop schedule changes. Design: [DESIGN.md](DESIGN.md) · Chinese report with every command:
[ALPHA2_REPORT.md](ALPHA2_REPORT.md).

## Result (measured 2026-12-21 and 2026-12-22)

| | Design A | Alpha2 | Alpha2 + skip=2 |
| --- | ---: | ---: | ---: |
| Cycles, stages 1–5 | 7951 | **616** | 392 |
| Cycles per layer (stages 1–7) | 8256 | **921** (8.96× fewer) | 653 (12.64× fewer) |
| Fmax, Slow 1200mV 100C (official, with 2 ns I/O budget) | **96.79 MHz** | 92.63 MHz | same RTL as Alpha2 |
| Fmax register-to-register, Slow 1200mV 100C | 102.13 MHz | 109.67 MHz | same |
| Latency per layer at Fmax (derived) | 85.30 µs | **9.94 µs** (8.58×) | 7.05 µs (12.10×) |
| Total power, 20% input toggle, 50 MHz, vectorless | 170.89 mW | 178.41 mW (+4.4 %) | same |
| Energy per layer at 50 MHz (derived = power × cycles × 20 ns) | 28.22 µJ | **3.29 µJ** (8.59× less) | 2.33 µJ |
| Logic elements / registers / memory bits | 5,749 / 2,917 / 0 | 6,928 / 4,132 / 0 (+21 % / +42 %) | same |
| MAC utilization, stages 1–5 | 4.1 % | 52.6 % | 25.5 % (of fewer, useful MACs) |
| Functional result | zero mismatches | zero mismatches, bit-identical psums | zero mismatches |

Alpha2 clocks slightly lower than design A, so its latency gain comes entirely from the cycle
count. Its worst path runs from the SFU register `sfp[128]` to the output `pmem_d[128]` and includes the 2 ns I/O
budget. Accuracy is unchanged (Part1 W4A4 test accuracy 91.79 %): every raw, accumulated and ReLU value is
bit-identical to the golden that design A matches.

Regression: [verify-20261222T060604Z-993fa9](../../../Part3_Verification/pipelined/results/verify-20261222T060604Z-993fa9/summary.md)
(70 cases, all expected, Icarus Verilog 10.1). Quartus:
[design A run-20261222T205234Z-4ab797](../../../Part4_FPGA/results/run-20261222T205234Z-4ab797/summary.md) and
[Alpha2 run-20261222T205235Z-4b2388](../../../Part4_FPGA/pipelined/results/run-20261222T205235Z-4b2388/summary.md).

Cycles per stage:

![Cycles per stage](../../../Part3_Verification/pipelined/results/verify-20261222T060604Z-993fa9/cycles_per_stage.svg)

All values above use 32-bit psums. Results of the retired 16-bit version are in the [archive](../../PSUM16_ARCHIVE.md).

## Files

| Path | Role |
| --- | --- |
| [rtl/corelet.v](../../../Part2_RTL/designs/pipelined/rtl/corelet.v) | Copy of `Part2_RTL/rtl/corelet.v`, same ports; streaming array + stream OFIFO; `ofifo_valid = count > inst[6]` |
| [rtl/ws_array_stream.v](../../../Part2_RTL/designs/pipelined/rtl/ws_array_stream.v) | Input skew + the unchanged `ws_pe` ×64 (step=1) |
| [rtl/ofifo_stream.v](../../../Part2_RTL/designs/pipelined/rtl/ofifo_stream.v) | Per-column deskew + 4-entry shift FIFO (registered head) |
| [tb/core_tb_pipelined.v](../../../Part3_Verification/pipelined/tb/core_tb_pipelined.v) | `Part3_Verification/core_tb.v` with only the kij loop replaced by the pipelined schedule; optional `+skip=1/2`. Derived from the course template: same distribution limit as `Part3_Verification/core_tb.v` (private repository / private submission only) |
| [tb/stage_profiler.v](../../../Part3_Verification/pipelined/tb/stage_profiler.v) | Read-only cycle profiler compiled as a second top (works with both TBs) |
| [filelists/core.f](../../../Part2_RTL/designs/pipelined/filelists/core.f), [filelists/corelet.f](../../../Part2_RTL/designs/pipelined/filelists/corelet.f) | Simulation / Quartus source lists; unchanged modules come from `Part2_RTL/rtl` by relative path |
| [scripts/run_alpha2.py](../../../Part3_Verification/pipelined/scripts/run_alpha2.py) | Full regression + profiling (course flow, default iverilog flags) |
| [scripts/prepare_quartus_alpha2.py](../../../Part4_FPGA/pipelined/scripts/prepare_quartus_alpha2.py) | Part5 package builder with the Alpha2 source list |
| [scripts/plot_cycles.py](../../../Part3_Verification/pipelined/scripts/plot_cycles.py) | Per-stage cycle chart (SVG; matplotlib is not installed on ieng6) |

Reused unchanged (relative paths): `core.v`, `ws_pe.v`, `l0.v`, `sfu.v`, `sram.v`,
`sram_32b_w2048.v`, and the Part5 `compile.tcl` / `corelet.sdc` / `reg2reg_sta.tcl` / `summarize_quartus.py`.

## How to run (repository root, ieng6)

```bash
PY=/software/Python/python-3.11.3/bin/python3.11
$PY -B Part3_Verification/pipelined/scripts/run_alpha2.py          # ~6 min, 70 simulations
$PY -B Part3_Verification/pipelined/scripts/plot_cycles.py         # chart next to the newest summary
```

Expected end of the regression output: `RESULT ALL_EXPECTED cases=70 results=.../results/verify-<id>`. Each case
uses the course flow in a fresh `sim/` + `datafiles/` folder: `/usr/bin/iverilog -o compiled -c filelist`, then
`vvp compiled [+check_intermediate] [+skip=N]`. A single manual Alpha2 run:

```bash
mkdir -p /tmp/a2/sim /tmp/a2/datafiles && cp Part3_Verification/vectors/course-template-psum32/sample-00000/v2026/* /tmp/a2/datafiles/
(grep -v '^#' Part2_RTL/designs/pipelined/filelists/core.f | sed "s#^#$PWD/#"; echo $PWD/Part3_Verification/pipelined/tb/core_tb_pipelined.v) > /tmp/a2/sim/filelist
cd /tmp/a2/sim && /usr/bin/iverilog -o compiled -c filelist && vvp compiled +check_intermediate
```

Expected lines:

```text
CORE_TB_CYCLES total=2346 stages1to5=616 raw_check=1297 stage6=224 stage7=80 readback=129
CORE_TB_PASS errors=0 checks=420 activation=input.txt weight=weight.txt expected=psum.txt expected_final=relu check_intermediate=1 schedule=pipelined skip=0
```

(Without `+check_intermediate`: `total=1050 stages1to5=616 ... stage6=225`, `checks=64`.) Quartus, one compile at a time:

```bash
$PY -B Part4_FPGA/pipelined/scripts/prepare_quartus_alpha2.py      # -> work/quartus/run-<id>/
cd Part4_FPGA/pipelined/work/quartus/run-<id>
nohup /software/quartus-lite/quartus/bin/quartus_sh -t compile.tcl > compile.log 2>&1
cp ../../../../../Part4_FPGA/config/reg2reg_sta.tcl . && /software/quartus-lite/quartus/bin/quartus_sta -t reg2reg_sta.tcl > reg2reg.log 2>&1
cd - && $PY -B -m Part4_FPGA.scripts.summarize_quartus Part4_FPGA/pipelined/work/quartus/run-<id> --out-root Part4_FPGA/pipelined/results
```

## Limits

- Power is Quartus vectorless at 20 % input toggle (confidence Low), like Part5; it cannot see that Alpha2 keeps
  the PEs busy ~13× more often, so Alpha2's real dynamic power would be higher than reported. Static power
  (about 119 mW) dominates both designs, so energy per layer still scales mainly with the
  cycle count.
- The TB must not issue `load` while vectors are in flight (weights shift through the PEs); the schedule waits
  for the last pop of the previous kij. Stage 6/7 (305 cycles) are unchanged and now dominate.
- `+skip=2` relies on za = zw = 0 and no bias (padding contributes exactly 0), like Alpha1.
- Double-buffered weights (stretch goal) are analysed in DESIGN.md §8, not implemented.
