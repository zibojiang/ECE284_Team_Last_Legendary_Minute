# Part4_FPGA

The FPGA directory was renamed from `Part5_FPGA` to `Part4_FPGA`. Current commands use the new path; references to course Part 5 in archived results retain their original meaning.

## Integrated team flows (2026-12-04)

The personal baseline's streaming-array Quartus package and reports are in [pipelined/](pipelined/README.md). Its AX7020 board RTL, constraints, ROM generator, self-test, build tools and evidence are in [ax7020/](ax7020/README.md). These replace the former Alpha2 and Alpha3 implementation directories.

Actual team board/Quartus sources and evidence are now in [team/](team/README.md). Their computation sources come from [Part2_RTL/designs](../Part2_RTL/designs/), with documented board-only patches applied to generated copies. The original baseline A flow below remains independent. Directory integration does not establish a fresh FPGA implementation or board measurement.

Course requirement: map `corelet.v` (not `core.v`) onto Cyclone IV GX **EP4CGX150DF31I7AD** with
Quartus Prime **19.1**, complete synthesis and place & route, measure the frequency at the slow corner, and
measure the power with a **20% input activity factor**.

Current Part2 RTL module/file names omit the former `course_` prefix (for example,
`course_ws_pe` is now `ws_pe`). The package generator reads the current filelist.
The archived run below retains its original module names and source hashes;
the renamed source has not been rerun through Quartus. The Quartus project name
`course_corelet` is independent of the RTL module names and remains unchanged.

## Result (2026-11-03, ieng6, Quartus Prime 19.1.0 Build 670 Lite)

**This result is for 16-bit psums.** On 2026-12-21 the default `psum_bw` became 32. The generated package now has
837 virtual pins and 323 toggling input bits, against the 453 and 195 described below, and it has not been compiled
yet. Run the flow again before quoting a frequency, power or area for the current source.

Run `run-20261104T041133Z-41eec2` (UTC run ID; local date 2026-11-03), source = Part2_RTL at branch
`part5/ieng6-2026-11-03` (no RTL change). Details: [summary.md](results/run-20261104T041133Z-41eec2/summary.md) ·
[summary.json](results/run-20261104T041133Z-41eec2/summary.json) · [report copies](results/run-20261104T041133Z-41eec2/reports/).

| Item | Value | Source |
| --- | --- | --- |
| Flow | map/fit/asm/sta/pow successful, 0 errors | `course_corelet.flow.rpt` |
| **Fmax, slowest model (Slow 1200mV 100C)** | **98.16 MHz** (restricted 98.16 MHz) | `.sta.rpt` Fmax Summary |
| Fmax, Slow 1200mV -40C | 108.61 MHz | `.sta.rpt` |
| Fast 1200mV -40C | no Fmax panel (Quartus default); setup slack 13.448 ns | `.sta.rpt` |
| Setup / hold worst slack @ 20 ns | 9.813 ns / 0.166 ns (TNS 0) | Multicorner summary |
| Logic elements | 4,743 / 149,760 (3 %) | `.fit.summary` |
| Registers | 2,259 | `.fit.summary` |
| Memory bits / 9-bit multipliers / PLLs | 0 / 0 / 0 | `.fit.summary` |
| Pins | 1 physical (`clk`) + 453 virtual | `.fit.summary` |
| **Total thermal power** | **163.87 mW** | `.pow.rpt` Summary |
| Core dynamic / core static / I/O | 34.96 mW / 118.87 mW / 10.04 mW | `.pow.rpt` Summary |
| Power confidence | Low: user provided insufficient toggle rate data (vectorless) | `.pow.rpt` Summary |

The industrial-grade part has the models **Slow 1200mV 100C**, **Slow 1200mV -40C** and **Fast 1200mV -40C**
(names copied from the report). The slowest is Slow 1200mV 100C.

The official numbers above include the 2 ns external I/O budget on every virtual pin. The worst setup path is
`u_ofifo|read_ptr → pmem_d[118]`, a register driving a corelet output, with −3.482 ns of clock skew from the
clock-tree delay. As supplementary context, a second Timing Analyzer pass on the same post-fit database
([reg2reg_sta.tcl](config/reg2reg_sta.tcl)) cuts all virtual-pin paths. Its register-to-register Fmax is
113.61 MHz (Slow 100C), 130.06 MHz (Slow −40C) and 237.93 MHz (Fast −40C); the worst path is the PE MAC
(`rows[4].cols[4] act_out → rows[4].cols[5] psum_out`). Report the 98.16 MHz value as the Part5 frequency.

## 20% input activity: meaning and how it is applied

- `POWER_TOGGLE_RATE_PERCENTAGE 20` is set on **every corelet input bit except `clk` and `reset`**
  (195 bits: `inst[33:0]`, `inst_relu`, `xmem_q[31:0]`, `pmem_q[127:0]`). 20% means 0.2 transitions per
  `corelet_clk` period, so 10 Mtransitions/s at the 50 MHz SDC clock. It is not a 20% duty cycle.
  Static probability is 0.5. `POWER_DEFAULT_INPUT_IO_TOGGLE_RATE` is also 20%.
- The assignments are per bit: Quartus ignores wildcard targets such as `inst[*]` on POWER assignments
  (Critical Warning 136017, seen in the 2026-10 runs).
- `reset` gets toggle 0 / probability 0 (inactive during the workload). `clk` comes from the SDC (100 Mtransitions/s).
- Internal nodes are propagated vectorless (no simulation activity file), so the confidence is "Low".
- Check from the report: 167 of the 195 bits appear in Signal Activities with source "Node assignment" at
  10.000 Mtransitions/s. The other 28 (`inst[3..5]`, `inst[7..16]`, `inst[18..32]`) are SRAM-control and
  unused instruction bits that `core.v` consumes and corelet never reads. Synthesis removes them, and
  Quartus reports Warning 215008 "assignment ignored" for each one.

## Flow

```bash
PY=/software/Python/python-3.11.3/bin/python3.11        # ieng6: /usr/bin/python3 is 3.6, too old
$PY -B -m unittest -v Part4_FPGA.tests.test_prepare_course_quartus
$PY -B -m Part4_FPGA.scripts.prepare_course_quartus     # -> Part4_FPGA/work/run-<utc>-<id>/ (git-ignored)
cd Part4_FPGA/work/run-<id> && nohup /software/quartus-lite/quartus/bin/quartus_sh -t compile.tcl > compile.log 2>&1
/software/quartus-lite/quartus/bin/quartus_sta -t reg2reg_sta.tcl > reg2reg.log 2>&1   # optional, copy from config/
cd - && $PY -B -m Part4_FPGA.scripts.summarize_quartus Part4_FPGA/work/run-<id>          # -> Part4_FPGA/results/run-<id>/
```

| File | Role |
| --- | --- |
| [scripts/prepare_course_quartus.py](scripts/prepare_course_quartus.py) | Parses the `corelet.v` port list, evaluating `[bw*row-1:0]` widths from the parameter defaults, and takes the RTL set from `Part2_RTL/filelists/corelet.f`. Validates the config (exact part, 19.1 gate, ≤4 threads, no wildcard POWER targets, 20 ns clock, min/max I/O delays) and writes the package |
| [config/compile.tcl](config/compile.tcl) | Quartus entry point: version/part/family checks, assignment-name check, virtual pins, per-bit 20% toggle, multicorner STA, `execute_flow -compile`. It contains no port names; they come from the generated `ports.tcl` |
| [config/corelet.sdc](config/corelet.sdc) | `corelet_clk` 20.000 ns on `clk` (team budget, not a course mandate), 2 ns max / 0 ns min input/output delays; port placeholders are filled from the RTL |
| [config/reg2reg_sta.tcl](config/reg2reg_sta.tcl) | Supplementary register-to-register STA on the finished database |
| [scripts/summarize_quartus.py](scripts/summarize_quartus.py) | Copies the values verbatim from the reports into `summary.json`/`summary.md`, and copies the `*.summary` files, flow.rpt, table excerpts and warnings |
| [tests/test_prepare_course_quartus.py](tests/test_prepare_course_quartus.py) | 15 unit tests (port derivation, config checks, package, report parsing) |

## Quartus runs of the team designs (same flow, 2026-11-22 to 2026-12-01)

This flow was ported to the team repository and applied, unchanged, to the team's designs.
Their RTL differs from the corelet above (32-bit psums, FIFOs mapped to M9K blocks), so compare
them with the team baseline, not with the 98.16 MHz result of this page. Summaries and report
copies are in the [team snapshot](../archive/Team_Repo/onboard/alpha/quartus/README.md).

| Design | Fmax, Slow 1200mV 100C | Total thermal power | Logic elements |
| --- | --- | --- | --- |
| Team baseline corelet (weight-stationary) | 67.91 MHz | 184.76 mW | 6,200 |
| [Output-stationary corelet](../docs/part6/alpha4/README.md) | 69.96 MHz | 192.36 mW | 7,559 |
| [Differential corelet, course Part 2](../docs/part8/README.md) | 65.88 MHz | 190.80 mW | 6,593 |
| [Multi-core with SRAMs, 1 / 2 / 4 cores](../docs/part6/alpha5/README.md) | 62.09 / 58.99 / 55.01 MHz | 235.34 / 332.95 / 544.15 mW | 6,845 / 13,862 / 28,348 |

## Warnings in this run (all reviewed)

| Message | Handling |
| --- | --- |
| Critical Warning 169085, Warning 15714/169177: `clk` has no pin location or I/O standard | Kept. This is a corelet-only fit with no board pinout, and the fitter places the single clock pin itself |
| Warning 215007 + 28 × 215008: toggle rate ignored on unused `inst` bits | Expected. The bits are removed by synthesis and carry no logic (see above) |
| Warning 215044: no board thermal model | Kept. Default thermal model, ambient 25 °C, junction temperature auto-computed at 25.9 °C |
| Warning 292013: LogicLock needs a subscription | Lite edition notice; no LogicLock used |

Analysis & Synthesis and the Timing Analyzer report 0 warnings: no inferred latches, and no unconstrained clocks, ports or paths.
The earlier Quartus runs in `~/ece284-corelet-*-2026101*` used an older command-bus corelet, so their numbers do not apply to this design.
