# Quartus Implementation Flow: Part 5

Course requirement: map `corelet.v` (not `core.v`) onto Cyclone IV GX
**EP4CGX150DF31I7AD** with Quartus Prime **19.1**, complete synthesis and
place & route, measure the frequency at the slow corner, and measure the power
with a **20% input activity factor**.

> **Branch `output_stationary`:** everything measured below belongs to the
> weight-stationary corelet on `main`. The output-stationary corelet of this
> branch has **not** been compiled in Quartus. The flow needs no script change:
> `prepare_course_quartus --check-only` derives 9 RTL files
> (`mac.v os_mac_tile.v os_mac_array.v fifo_sync.v l0.v ififo.v ofifo.v sfu.v
> corelet.v`), 848 virtual-pin bits, and 327 toggled input bits from this
> branch's `corelet.v`, whose `FIFO_DEPTH` defaults to 16. Port counts, file
> lists, instance paths, and warning counts quoted in the rest of this guide
> are those of `main`.

Status (2026-11-22): **measured**. The flow in [fpga/](../../fpga/) maps this
repository's corelet. Package generation and its 18 unit tests pass. The official run is
`run-20261122T223701Z-ae4aa5` (Quartus Prime 19.1.0 Build 670 Lite, Full
Compilation successful, 0 errors, 45 warnings). Its summary is in
[docs/results/part5/run-20261122T223701Z-ae4aa5/](../results/part5/run-20261122T223701Z-ae4aa5/summary.md).

## Measured Results (`run-20261122T223701Z-ae4aa5`)

Every value below is copied from the run's `.sta.rpt`, `.fit.rpt` and
`.pow.rpt`. Settings: EP4CGX150DF31I7AD, `SEED 1`, 20.000 ns `corelet_clk`,
2 ns max / 0 ns min delays on all virtual-pin I/O, per-bit 20% input toggle.

Official timing (`.sta.rpt`):

| Timing model | Fmax | Restricted Fmax | Setup slack | Hold slack | Min pulse width slack |
| --- | --- | --- | --- | --- | --- |
| **Slow 1200mV 100C** | **67.91 MHz** | **67.91 MHz** | 5.274 ns | 0.280 ns | 9.728 ns |
| Slow 1200mV -40C | 73.86 MHz | 73.86 MHz | 6.460 ns | 0.286 ns | 9.714 ns |
| Fast 1200mV -40C | not reported | not reported | 11.541 ns | 0.103 ns | 9.413 ns |

- **Reported Part 5 frequency: 67.91 MHz**, the Fmax of the slowest timing
  model, Slow 1200mV 100C. Quartus prints no Fmax panel for the fast model.
- The worst setup path of each model ends at the virtual output
  `array_busy`, which ORs the valid flags of all 64 tiles. Slow 1200mV 100C:
  `mac_array:array|mac_tile:g_row[1].g_col[7].u_tile|out_e_valid` →
  `array_busy`, slack 5.274 ns, data delay 9.245 ns, clock skew -3.461 ns.
  Slow 1200mV -40C: `g_row[4].g_col[5].u_tile|out_s_valid` → `array_busy`
  (6.460 ns). Fast 1200mV -40C: `g_row[1].g_col[7].u_tile|out_e_valid` →
  `array_busy` (11.541 ns).
- The worst hold path of each model is
  `ofifo:output_buffer|fifo_sync:g_lane[2].lane_fifo|write_ptr[1]` → the
  address register of that lane's M9K.
- Design-wide TNS is 0, and the report lists no unconstrained ports, paths
  or clocks.
- Supplementary register-to-register Fmax
  ([reg2reg_sta.tcl](../../fpga/quartus/reg2reg_sta.tcl), all virtual-pin
  paths cut): Slow 1200mV 100C 80.33 MHz, Slow 1200mV -40C 90.64 MHz, Fast
  1200mV -40C 164.91 MHz. In all three models the worst setup path is
  `ofifo:output_buffer|fifo_sync:g_lane[7].lane_fifo|count[3]` → the L0
  vector FIFO M9K write-enable register (slack 7.552 ns in Slow 1200mV 100C).
  This figure supplements the official 67.91 MHz and does not replace it.

Resources (Fitter):

| Resource | Used |
| --- | --- |
| Total logic elements | 6,200 / 149,760 (4%) |
| Total combinational functions | 6,044 / 149,760 (4%) |
| Dedicated logic registers | 3,043 / 149,760 (2%) |
| Total memory bits | 18,432 / 6,635,520 (< 1%) |
| M9K blocks | 9 / 720 (1%) |
| Embedded Multiplier 9-bit elements | 0 / 720 (0%) |
| Pins | 1 / 508 (`clk`) |
| Virtual pins | 845 |
| PLLs | 0 / 8 |

- The 9 M9Ks hold the L0 vector FIFO and the 8 OFIFO lanes. Each is a
  64 x 32-bit simple-dual-port RAM (2,048 bits), 18,432 bits in total.
- Synthesis infers the 64 MAC multipliers as `lpm_mult` (5-bit x 4-bit
  signed, `DEDICATED_MULTIPLIER_CIRCUITRY AUTO`). Quartus builds them from
  logic elements, so no embedded multiplier is used.

Power (Power Analyzer):

| Item | Value |
| --- | --- |
| **Total thermal power** | **184.76 mW** |
| Core dynamic thermal | 55.71 mW |
| Core static thermal | 119.01 mW |
| I/O thermal | 10.04 mW |
| Confidence | Low: user provided insufficient toggle rate data |

- Settings: vectorless estimation on, simulation input files off, Default
  Power Input I/O Toggle Rate 20.0%, Default Power Toggle Rate 12.5%, typical
  device power characteristics, 25 °C ambient, auto-computed junction
  temperature 26.0 °C, no board thermal model.
- All core dynamic power is in the `clk` domain at 50.00 MHz, the SDC
  constraint frequency. Power is therefore estimated at 50 MHz, not at the
  67.91 MHz Fmax.
- Input activity matches the assignments. The generated `.qsf` gives all
  326 input bits toggle 20% and static probability 0.5. The 304 bits listed
  in Signal Activities all show source "Node assignment", 10.000
  Mtransitions/s and probability 0.500. The 22 missing bits are exactly
  `inst[17:7]` and `inst[30:20]`, and Warning 215008 names the same 22 bits.
  `reset` shows toggle 0.000 and probability 0.000.
- `clk` is listed as an Input Pin with 100.000 Mtransitions/s (two
  transitions per 20 ns period) and probability 0.500. The `.qsf` has no
  POWER assignment on `clk`, so this activity comes from the SDC clock.
  Quartus shows the source as "Node assignment" because its confidence table
  puts node, entity and clock assignments in one category: 306 signals,
  which are the 304 inputs plus `reset` and `clk`. Vectorless estimation
  sets 11,645 signals (97.4%), which is why confidence is Low.

Run history: Two earlier packages each ran the compile command twice. The
second run in each was refused by `compile.tcl` ("Refusing to reuse project
directory") before `project/` was touched. Its `> compile.log` redirection,
however, had already truncated the first run's log.

- `run-20261122T221437Z-52160c` is void. Only the refusal remains in its
  log.
- `run-20261122T222154Z-e577b4` is not used. Its reports come from a single
  run (Analysis & Synthesis started 14:22:54, Timing Analyzer ended
  14:24:58 PST). Its `compile.log`, however, starts with the refusal, and
  210,300 NUL bytes replace the lost Analysis & Synthesis and early Fitter
  messages.

The official package `ae4aa5` was generated fresh and compiled once. Its log
is plain ASCII with a single Quartus Prime Shell session, and both the
compile and reg2reg exit codes are 0. It shares Git HEAD `948c95e` and
byte-identical package inputs (RTL, SDC, `ports.tcl`, Tcl) with `e577b4`.
Every summary value is the same in both runs: Fmax, slacks, paths,
resources, power and warnings. The full reports differ only in elapsed
times and processor-usage percentages. The manifest of `ae4aa5` records
`dirty: true` only because the untracked `e577b4` summary sat under
`docs/results/part5/` when the package was generated.

## What Is Mapped

- Top: [corelet.v](../../hardware/rtl/corelet.v) with its parameter defaults
  `bw=4, psum_bw=32, row=8, col=8, FIFO_DEPTH=64`, the same configuration that
  [core.v](../../hardware/rtl/core.v) and the Part 3/4 testbench use.
- RTL: the instantiation closure of `corelet` within
  [corelet.f](../../hardware/filelists/corelet.f), computed by the package
  generator: `mac.v mac_tile.v mac_array.v fifo_sync.v l0.v ofifo.v sfu.v
  corelet.v`. `command_corelet.v` is listed in `corelet.f` for the supplemental
  Icarus regression, but corelet never instantiates it. It also needs
  `core_commands.vh` through `` `include``, so it stays out of the Quartus
  project and the manifest records the exclusion.
- Pins: only `clk` is a physical pin. Every other port bit (845) is a virtual
  pin, since this is a corelet-only fit with no board pinout.

| Direction | Ports | Bits |
| --- | --- | --- |
| Clock (physical pin) | `clk` | 1 |
| Input, 20% toggle | `inst[33:0]`, `Q_xmem[31:0]`, `Q_pmem[255:0]`, `acc_clear`, `sfu_relu`, `pmem_write_sel[1:0]` | 326 |
| Input, held inactive | `reset` | 1 |
| Output | `D_pmem[255:0]`, `pmem_write_ready`, `ofifo_valid`, `sfp_out[255:0]`, `array_busy`, `l0_ready`, `l0_full`, `error` | 518 |

The port lists are never written by hand. They are parsed from the
`corelet.v` ANSI header, with `[bw*row-1:0]`-style widths evaluated from the
parameter defaults, so an RTL port change flows into the SDC and the
assignments automatically.

## Timing Constraints and Reported Frequency

- [corelet.sdc](../../fpga/constraints/corelet.sdc) defines `corelet_clk`
  as 20.000 ns on `clk`. That is a fixed comparison budget, not a course
  mandate and not the result.
- All virtual-pin inputs and outputs get 2 ns max / 0 ns min delays to model
  the SRAM/testbench registers outside corelet, so input-to-register and
  register-to-output paths are constrained.
- The reported frequency is the Fmax of the **slowest timing model** in the
  official `.sta.rpt`. The industrial-grade part has Slow 1200mV 100C, Slow
  1200mV -40C and Fast 1200mV -40C models. The measured run confirms that
  Slow 1200mV 100C is the slowest (67.91 MHz).
- [reg2reg_sta.tcl](../../fpga/quartus/reg2reg_sta.tcl) is a supplementary
  second Timing Analyzer pass on the same post-fit database that cuts every
  virtual-pin path, giving register-to-register Fmax only. It does not replace
  the official number.

## 20% Input Activity: Meaning and Application

- `POWER_TOGGLE_RATE_PERCENTAGE 20` is set per bit on the 326 input bits in
  the table above. 20% means 0.2 transitions per `corelet_clk` period, which is
  10 Mtransitions/s at the 50 MHz SDC clock. It is not a 20% duty cycle.
  Static probability is 0.5, and `POWER_DEFAULT_INPUT_IO_TOGGLE_RATE` is also
  20%.
- The assignments are per bit because Quartus ignores wildcard targets such as
  `inst[*]` on POWER assignments (Critical Warning 136017). The generator
  rejects any wildcard POWER target.
- `reset` gets toggle 0 / probability 0, since it is inactive during the
  workload. `clk` activity comes from the SDC.
- Internal nodes are propagated vectorless (no simulation activity file), so
  Quartus reports "Low" power-estimation confidence, as observed in the
  measured run.
- Expected pruning: corelet reads only `inst[6:0]`, `inst[19:18]` and
  `inst[33:31]`. The other 22 bits are the XMEM address `inst[17:7]` and the
  PMEM address `inst[30:20]`, which only the SRAMs in `core.v` consume.
  Synthesis should remove them, and Quartus should report Warning 215008
  "assignment ignored" for each. The summarizer lists every assigned bit that is absent from the
  Signal Activities table, so the actual set is recorded per run. In the
  measured run the missing set is exactly these 22 bits.

## Flow

Run the commands from the repository root on a machine with Quartus Prime 19.1
(the paths below are the ieng6 paths). The
scripts need Python 3.7 or newer; on ieng6 `/usr/bin/python3` is 3.6.

```bash
PY=/software/Python/python-3.11.3/bin/python3.11
QBIN=/software/quartus-lite/quartus/bin
$PY -B -m unittest -v verification.tests.test_prepare_course_quartus
$PY -B -m fpga.scripts.prepare_course_quartus       # -> artifacts/fpga/run-<utc>-<id>/ (git-ignored)
cd artifacts/fpga/run-<id>
date -u +%Y-%m-%dT%H:%M:%SZ > compile.started-utc.txt
nohup $QBIN/quartus_sh -t compile.tcl > compile.log 2>&1; echo $? > compile.exit.txt
date -u +%Y-%m-%dT%H:%M:%SZ > compile.finished-utc.txt
$QBIN/quartus_sta -t reg2reg_sta.tcl > reg2reg.log 2>&1; echo $? > reg2reg.exit.txt   # optional
cd - && $PY -B -m fpga.scripts.summarize_quartus artifacts/fpga/run-<id>          # -> docs/results/part5/run-<id>/
```

Start the compile exactly once per package and wait for it to finish.
`compile.tcl` refuses a second invocation before it touches `project/`, but
the second shell's `> compile.log` redirection has already truncated the
first run's log. This voided `run-20261122T221437Z-52160c` and the log of
`run-20261122T222154Z-e577b4`. If it happens, generate a new package and
compile again.

`--check-only` validates the inputs without writing a package. The package is
self-contained (RTL copies, generated SDC and port lists, Tcl scripts, and a
manifest with SHA256 hashes and the Git HEAD), so it can also be copied to
another Quartus machine. Commit only the `docs/results/part5/run-<id>/`
summary; the full Quartus project stays under the ignored `artifacts/fpga/`.

| File | Role |
| --- | --- |
| [fpga/scripts/prepare_course_quartus.py](../../fpga/scripts/prepare_course_quartus.py) | Parses the corelet port list, computes the RTL closure from `corelet.f`, validates the templates (exact part, 19.1 gate, at most 4 threads, no wildcard POWER targets, 20 ns clock, min/max I/O delays), and writes the package |
| [fpga/quartus/compile.tcl](../../fpga/quartus/compile.tcl) | Quartus entry point: version/part/family checks, assignment-name check, virtual pins, per-bit 20% toggle, multicorner STA, `execute_flow -compile`. It names no ports; they come from the generated `ports.tcl` |
| [fpga/constraints/corelet.sdc](../../fpga/constraints/corelet.sdc) | Clock and I/O-delay template; port placeholders are filled from the RTL |
| [fpga/quartus/reg2reg_sta.tcl](../../fpga/quartus/reg2reg_sta.tcl) | Supplementary register-to-register STA on the finished database; copied into each package |
| [fpga/scripts/summarize_quartus.py](../../fpga/scripts/summarize_quartus.py) | Copies values verbatim from the reports into `summary.json`/`summary.md`, plus the `*.summary` files, `flow.rpt`, key table excerpts and all warnings |
| [verification/tests/test_prepare_course_quartus.py](../../verification/tests/test_prepare_course_quartus.py) | 18 standard-library unit tests: port derivation, RTL closure, template checks, package contents, report parsing |

## Warnings: Expected and Observed

Run `run-20261122T223701Z-ae4aa5` reports 45 warnings: 17 from Analysis &
Synthesis, 4 from the Fitter (one critical), 24 from the Power Analyzer and 0
from the Timing Analyzer. The run's
[warnings.txt](../results/part5/run-20261122T223701Z-ae4aa5/reports/warnings.txt)
lists all of them. The first four rows were anticipated in this guide before
the run. The last two were first seen in this run and are traced to the RTL
below. Every row was actually observed in the measured run.

| Message | Observed | Handling |
| --- | --- | --- |
| Critical Warning 169085, Warning 15714/169177: `clk` has no pin location or I/O standard | 1 / 1 / 1 | Keep: corelet-only fit with no board pinout; the fitter places the clock pin |
| Warning 215007 + 215008 per unused `inst` bit | 1 + 22 | Expected: the 22 bits are exactly the unread SRAM addresses `inst[17:7]` and `inst[30:20]` |
| Warning 215044: no board thermal model | 1 | Keep: default thermal model at 25 °C ambient |
| Warning 292013: LogicLock needs a subscription | 1 | Lite edition notice; LogicLock is not used |
| Warning 10230 at `mac_tile.v(32)`: truncated value with size 32 to match size of target (3) | 8 | Harmless, intentional width conversion; see below |
| Warning 276020: inferred RAM node `fifo_sync:...\|storage_rtl_0`, pass-through logic added | 9 | Harmless; FIFO storage mapped to M9K with the RTL behavior preserved; see below |

Warning 10230 has its source at
[mac_tile.v:32](../../hardware/rtl/pe/mac_tile.v),
`localparam [COL_W-1:0] THIS_COLUMN = COL_INDEX;`, which converts the 32-bit
integer parameter `COL_INDEX` to the 3-bit (`COL_W`) column ID. That ID is
compared with the load column. `mac_array.v` sets `COL_INDEX` to the
generate index `c` = 0..7, and the map report shows `COL_W = 3` and
`COL_INDEX` = 0..7 for all 64 tiles. Every value fits in 3 bits, so the
truncation discards only zero bits. Quartus reports the warning once per
distinct `COL_INDEX`, which gives 8 messages, issued while elaborating the
`g_row[0]` tiles.

Warning 276020 has its source in the `storage` array of
[fifo_sync.v](../../hardware/rtl/buffers/fifo_sync.v). The array is declared
at line 40, written synchronously at line 70 and read asynchronously as
`storage[read_ptr]` at line 53. The warnings name the 8 OFIFO lanes
(`ofifo:output_buffer|fifo_sync:g_lane[0..7].lane_fifo`) and the L0 vector
FIFO (`l0:input_buffer|fifo_sync:vector_fifo`). Synthesis maps each one to a
64 x 32-bit simple-dual-port M9K. An M9K reads synchronously, so Quartus
adds bypass logic for a read of the address that is written in the same
cycle, for example a push into an empty FIFO. With the bypass, the RAM
returns what the simulated RTL returns. The bypass adds some logic and
changes no function.

## Package Design and Pre-Quartus Checks

- Package design: the RTL set is the computed corelet closure, not the whole
  filelist; `reg2reg_sta.tcl` is packaged automatically; Git provenance
  queries take no index lock; and the tests expect this corelet's 16 ports,
  845 virtual-pin bits and 326 toggled bits.
- Open-source sanity check, not a Quartus result: Yosys 0.71 read the
  generated 8-file package, passed `hierarchy -check -top corelet`, `proc` and
  `check -assert` with 0 problems and no latches, and reported 846 port bits,
  64 multiply-accumulate cells and 9 inferred memories in generic synthesis.
  This only shows that the closure is complete and elaborates. Device
  resources, Fmax and power come from the Quartus run in
  [Measured Results](#measured-results-run-20261122t223701z-ae4aa5).
