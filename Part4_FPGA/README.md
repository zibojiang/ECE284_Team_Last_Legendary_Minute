# Part4_FPGA

The FPGA directory was renamed from `Part5_FPGA` to `Part4_FPGA`. Current commands use the new path; references to course Part 5 in archived results retain their original meaning.

## What is here

- [pipelined/](pipelined/README.md): Quartus package builder and results of the single-core baseline.
- [ax7020/](ax7020/README.md): Vivado board project with ROMs, self-test and JTAG tools. The single-core baseline has not run on the board yet.
- [dual_dma/](dual_dma/README.md): complete Zynq system with eight cores and two AXI DMAs, runs on the AX7020 at 100 MHz.
- [scripts/](scripts/), [config/](config/), [tests/](tests/): the shared Quartus flow described below.
- [team/](team/README.md): board and Quartus projects of the team designs. Their results, and those of earlier designs, are in [EARLIER_DESIGNS.md](../docs/EARLIER_DESIGNS.md).

The Quartus target is Cyclone IV GX **EP4CGX150DF31I7AD** with Quartus Prime **19.1**. `corelet.v` (without the SRAMs) goes
through synthesis and place and route, the frequency is read at the slow corner, and power is estimated with a
**20% input activity factor**.

## Single-core baseline (2026-12-22, ieng6, Quartus Prime 19.1.0 Build 670 Lite)

Run `run-20261222T205235Z-4b2388`, source = the pipelined core at commit `29c660a` (`psum_bw=32`). Details:
[summary.md](pipelined/results/run-20261222T205235Z-4b2388/summary.md) ·
[summary.json](pipelined/results/run-20261222T205235Z-4b2388/summary.json) · [report copies](pipelined/results/run-20261222T205235Z-4b2388/reports/).

| Item | Value | Source |
| --- | --- | --- |
| Flow | map/fit/asm/sta/pow successful, 0 errors | `course_corelet.flow.rpt` |
| **Fmax, slowest model (Slow 1200mV 100C)** | **92.63 MHz** (restricted 92.63 MHz) | `.sta.rpt` Fmax Summary |
| Fmax, Slow 1200mV -40C | 100.74 MHz | `.sta.rpt` |
| Fast 1200mV -40C | no Fmax panel (Quartus default); setup slack 13.199 ns | `.sta.rpt` |
| Setup / hold worst slack @ 20 ns | 9.204 ns / 0.166 ns (TNS 0) | Multicorner summary |
| Logic elements | 6,928 / 149,760 (5 %) | `.fit.summary` |
| Registers | 4,132 | `.fit.summary` |
| Memory bits / 9-bit multipliers / PLLs | 0 / 0 / 0 | `.fit.summary` |
| Pins | 1 physical (`clk`) + 837 virtual | `.fit.summary` |
| **Total thermal power** | **178.41 mW** | `.pow.rpt` Summary |
| Core dynamic / core static / I/O | 49.41 mW / 118.96 mW / 10.04 mW | `.pow.rpt` Summary |
| Power confidence | Low: user provided insufficient toggle rate data (vectorless) | `.pow.rpt` Summary |

The industrial-grade part has the models **Slow 1200mV 100C**, **Slow 1200mV -40C** and **Fast 1200mV -40C**
(names copied from the report). The slowest is Slow 1200mV 100C.

The official numbers above include the 2 ns external I/O budget on every virtual pin. The worst setup path is
`sfp[128] → pmem_d[128]`, from an SFU register through the output multiplexer to a corelet output, with −3.466 ns of
clock skew from the clock-tree delay. As supplementary context, a second Timing Analyzer pass on the same post-fit
database ([reg2reg_sta.tcl](config/reg2reg_sta.tcl)) cuts all virtual-pin paths. Its register-to-register Fmax is
109.67 MHz (Slow 100C), 123.29 MHz (Slow −40C) and 216.08 MHz (Fast −40C); at Slow 100C the worst path is the PE MAC
(`rows[7].cols[6] act_out → rows[7].cols[7] psum_out`).

## Multicore modules (Vivado 2018.3, xc7z020clg400-2)

Out-of-context place and route with a 10 ns clock. Interface delays are not constrained and no board clock is attached,
so these runs do not give a board frequency.

| Configuration | LUT | FF | BRAM | Setup slack | Hold slack |
| --- | ---: | ---: | ---: | ---: | ---: |
| [4 cores, local accumulation](../Part3_Verification/multicore/results/local-ooc/local/summary.json) | 13,859 | 8,964 | 8 | +0.153 ns | +0.066 ns |
| [4 cores, 64-bit weight writes](../Part3_Verification/multicore/results/packed-ooc/c4/summary.json) | 14,936 | 9,304 | 8 | +0.094 ns | +0.059 ns |
| [8 cores, 64-bit weight writes](../Part3_Verification/multicore/results/packed-ooc/c8-idx/summary.json) | 29,895 | 18,682 | 16 | +0.028 ns | +0.066 ns |
| [8 cores in two clusters, with stream logic](dual_dma/evidence/ooc-v1/summary.json) | 30,709 | 18,222 | 26 | +0.311 ns | +0.064 ns |
| [4 cores for convolution and BERT layers](../Part3_Verification/multicore/results/unified-ooc/README.md) | 13,999 | 10,086 | 8 | +0.596 ns | +0.066 ns |

The [complete system](dual_dma/evidence/system-v1/summary.json) with the two clusters, two AXI DMAs and the PS7 takes 34,907 LUT (65.6%), 24,173 FF and 32 BRAM. It is constrained with the real 100 MHz clock, has +0.488 ns setup and +0.022 ns hold slack, and has run on the board. See the [report](../Part3_Verification/multicore/DUAL_DMA_REPORT.md) (Chinese).

## 20% input activity: meaning and how it is applied

- `POWER_TOGGLE_RATE_PERCENTAGE 20` is set on **every corelet input bit except `clk` and `reset`**
  (323 bits: `inst[33:0]`, `inst_relu`, `xmem_q[31:0]`, `pmem_q[255:0]`). 20% means 0.2 transitions per
  `corelet_clk` period, so 10 Mtransitions/s at the 50 MHz SDC clock. It is not a 20% duty cycle.
  Static probability is 0.5. `POWER_DEFAULT_INPUT_IO_TOGGLE_RATE` is also 20%.
- The assignments are per bit: Quartus ignores wildcard targets such as `inst[*]` on POWER assignments
  (Critical Warning 136017, seen in the 2026-10 runs).
- `reset` gets toggle 0 / probability 0 (inactive during the workload). `clk` comes from the SDC (100 Mtransitions/s).
- Internal nodes are propagated vectorless (no simulation activity file), so the confidence is "Low".
- Check from the report: 295 of the 323 bits appear in Signal Activities with source "Node assignment" at
  10.000 Mtransitions/s. The other 28 (`inst[3..5]`, `inst[7..16]`, `inst[18..32]`) are SRAM-control and
  unused instruction bits that `core.v` consumes and corelet never reads. Synthesis removes them, and
  Quartus reports Warning 215008 "assignment ignored" for each one.

## Flow

```bash
PY=/software/Python/python-3.11.3/bin/python3.11        # ieng6: /usr/bin/python3 is 3.6, too old
$PY -B -m unittest -v Part4_FPGA.tests.test_prepare_course_quartus
$PY -B Part4_FPGA/pipelined/scripts/prepare_quartus_alpha2.py     # -> Part4_FPGA/pipelined/work/quartus/run-<id>/ (git-ignored)
cd Part4_FPGA/pipelined/work/quartus/run-<id>
nohup /software/quartus-lite/quartus/bin/quartus_sh -t compile.tcl > compile.log 2>&1
cp ../../../../../Part4_FPGA/config/reg2reg_sta.tcl . && /software/quartus-lite/quartus/bin/quartus_sta -t reg2reg_sta.tcl > reg2reg.log 2>&1   # optional
cd - && $PY -B -m Part4_FPGA.scripts.summarize_quartus Part4_FPGA/pipelined/work/quartus/run-<id> --out-root Part4_FPGA/pipelined/results
```

| File | Role |
| --- | --- |
| [pipelined/scripts/prepare_quartus_alpha2.py](pipelined/scripts/prepare_quartus_alpha2.py) | Builds the package of the single-core baseline: the shared flow below with the source list `Part2_RTL/designs/pipelined/filelists/corelet.f` |
| [scripts/prepare_course_quartus.py](scripts/prepare_course_quartus.py) | Parses the `corelet.v` port list, evaluating `[bw*row-1:0]` widths from the parameter defaults, and takes the RTL set from `Part2_RTL/filelists/corelet.f`. Validates the config (exact part, 19.1 gate, ≤4 threads, no wildcard POWER targets, 20 ns clock, min/max I/O delays) and writes the package |
| [config/compile.tcl](config/compile.tcl) | Quartus entry point: version/part/family checks, assignment-name check, virtual pins, per-bit 20% toggle, multicorner STA, `execute_flow -compile`. It contains no port names; they come from the generated `ports.tcl` |
| [config/corelet.sdc](config/corelet.sdc) | `corelet_clk` 20.000 ns on `clk` (team budget, not a course mandate), 2 ns max / 0 ns min input/output delays; port placeholders are filled from the RTL |
| [config/reg2reg_sta.tcl](config/reg2reg_sta.tcl) | Supplementary register-to-register STA on the finished database |
| [scripts/summarize_quartus.py](scripts/summarize_quartus.py) | Copies the values verbatim from the reports into `summary.json`/`summary.md`, and copies the `*.summary` files, flow.rpt, table excerpts and warnings |
| [tests/test_prepare_course_quartus.py](tests/test_prepare_course_quartus.py) | 15 unit tests (port derivation, config checks, package, report parsing) |

## Warnings in this run (all reviewed)

| Message | Handling |
| --- | --- |
| Critical Warning 169085, Warning 15714/169177: `clk` has no pin location or I/O standard | Kept. This is a corelet-only fit with no board pinout, and the fitter places the single clock pin itself |
| Warning 215007 + 28 × 215008: toggle rate ignored on unused `inst` bits | Expected. The bits are removed by synthesis and carry no logic (see above) |
| Warning 215044: no board thermal model | Kept. Default thermal model, ambient 25 °C, junction temperature auto-computed at 25.9 °C |
| Warning 292013: LogicLock needs a subscription | Lite edition notice; no LogicLock used |

Analysis & Synthesis and the Timing Analyzer report 0 warnings: no inferred latches, and no unconstrained clocks, ports or paths.
The earlier Quartus runs in `~/ece284-corelet-*-2026101*` used an older command-bus corelet, so their numbers do not apply to this design.
