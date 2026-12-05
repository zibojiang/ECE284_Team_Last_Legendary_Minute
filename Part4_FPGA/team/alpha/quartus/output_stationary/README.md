# Output-stationary corelet in Quartus

Source: branch `output_stationary` @ `246b858d1b335b7dd265fcf6f9a9ce4a49414663`
(Chandler Chen). The branch replaces the weight-stationary datapath of `main` with
an output-stationary one for Part 1 Steps 2-4.

## What changes for Quartus

- New `os_mac_array.v`, `os_mac_tile.v` and `ififo.v`; `corelet.v` and
  `hardware/filelists/corelet.f` are modified in place. `FIFO_DEPTH` defaults to
  16 instead of 64.
- `corelet` gains input `psum_shift` and outputs `ififo_ready`, `ififo_full`.

## Packager dry run (2026-11-30, `prepare_course_quartus --check-only`)

```text
PREPARE_INPUTS_OK top=corelet part=EP4CGX150DF31I7AD rtl=9 virtual=848 toggle20=327 inactive=1
PREPARE_RTL_CLOSURE mac.v os_mac_tile.v os_mac_array.v fifo_sync.v l0.v ififo.v ofifo.v sfu.v corelet.v
```

No script change is needed. The branch's own `docs/design/part5_fpga.md` states
that this corelet has not been compiled in Quartus; it has now been compiled
here (below).

## Status

**Compiled.** Run `run-20261130T090657Z-283cac`, summary in
[run-20261130T090657Z-283cac/summary.md](run-20261130T090657Z-283cac/summary.md).

## Measured results (`run-20261130T090657Z-283cac`)

Every value is copied from the run's reports in
[run-20261130T090657Z-283cac/reports/](run-20261130T090657Z-283cac/reports/).
The package was generated fresh from `246b858` (manifest `dirty: false`) and
compiled once: Quartus Prime 19.1.0 Build 670 Lite, Full Compilation
successful, 0 errors, compile 2026-11-30T09:07:10Z to 09:09:45Z. Both
`compile.exit.txt` and `reg2reg.exit.txt` are 0; the log holds one Quartus Prime
Shell session and no `Refusing to reuse` or `COURSE_CORELET_ERROR` line.
Settings are the unchanged Part 5 flow: EP4CGX150DF31I7AD, 20.000 ns
`corelet_clk`, 2 ns max / 0 ns min on all virtual-pin I/O, per-bit 20% input
toggle.

Official timing (`.sta.rpt`):

| Timing model | Fmax | Restricted Fmax | Setup slack | Hold slack | Min pulse width slack |
| --- | --- | --- | --- | --- | --- |
| **Slow 1200mV 100C** | **69.96 MHz** | **69.96 MHz** | 5.707 ns | 0.281 ns | 9.725 ns |
| Slow 1200mV -40C | 76.79 MHz | 76.79 MHz | 6.978 ns | 0.282 ns | 9.713 ns |
| Fast 1200mV -40C | not reported | not reported | 12.099 ns | 0.092 ns | 9.413 ns |

- In all three models the worst setup path is
  `ofifo:output_buffer|fifo_sync:g_lane[1].lane_fifo|...|ram_block1a4~portb_address_reg0`
  → the virtual output `D_pmem[62]` (Slow 1200mV 100C: slack 5.707 ns, data
  delay 8.442 ns, clock skew -3.831 ns). In the baseline it ends at
  `array_busy`.
- No unconstrained clocks, ports or paths.

Register-to-register Fmax ([reg2reg_sta.tcl](run-20261130T090657Z-283cac/reports/reg2reg_sta.tcl),
all virtual-pin paths cut, same post-fit database; supplementary):

| Timing model | Fmax | Worst setup path |
| --- | --- | --- |
| **Slow 1200mV 100C** | **77.76 MHz** | `l0:input_buffer|fifo_sync:vector_fifo` M9K `portb_address_reg0` → `os_mac_array:array|os_mac_tile:g_row[0].g_col[0].u_tile|out_psum[31]` (slack 7.140 ns) |
| Slow 1200mV -40C | 89.38 MHz | same path (slack 8.812 ns) |
| Fast 1200mV -40C | 173.76 MHz | same path (slack 14.245 ns) |

Power (Power Analyzer, 50 MHz SDC clock, vectorless, 20% input toggle):

| Item | Value |
| --- | --- |
| **Total thermal power** | **192.36 mW** |
| Core dynamic thermal | 63.25 mW |
| Core static thermal | 119.07 mW |
| I/O thermal | 10.04 mW |
| Confidence | Low: user provided insufficient toggle rate data |

327 input bits carry the 20% / 0.5 assignment; 305 appear in Signal
Activities. The 22 absent bits are the same unread SRAM addresses as in the
baseline, `inst[17:7]` and `inst[30:20]`.

Resources (Fitter):

| Resource | Used |
| --- | --- |
| Total logic elements | 7,559 / 149,760 (5%) |
| Total combinational functions | 6,557 / 149,760 (4%) |
| Dedicated logic registers | 3,690 / 149,760 (2%) |
| Total memory bits | 5,120 / 6,635,520 (< 1%) |
| M9K blocks | 10 / 720 (1%) |
| Embedded Multiplier 9-bit elements | 0 / 720 (0%) |
| Pins / virtual pins | 1 (`clk`) / 848 |
| PLLs | 0 / 8 |

Memory row: synthesis infers 10 RAMs (Warning 276020 names each one): the new
IFIFO (`ififo:weight_buffer`), the L0 vector FIFO and the 8 OFIFO lanes. With
`FIFO_DEPTH` = 16 (manifest) each is 16 x 32 bits = 512 bits, so 10 x 512 =
5,120 bits in 10 M9Ks. The baseline has 9 FIFOs of 64 x 32 bits (18,432 bits
in 9 M9Ks).

Warnings: 38 (Analysis & Synthesis 10, Fitter 4 with one critical, Power
Analyzer 24, Timing Analyzer 0), listed in
[warnings.txt](run-20261130T090657Z-283cac/reports/warnings.txt):

| Message | Count | Stage |
| --- | --- | --- |
| Warning 276020: inferred RAM, pass-through logic added | 10 | map |
| Warning 292013: LogicLock needs a subscription | 1 | fit |
| Warning 15714, Critical Warning 169085, Warning 169177: `clk` has no pin location or I/O standard | 1 / 1 / 1 | fit |
| Warning 215007 + 215008 per unused `inst` bit | 1 + 22 | pow |
| Warning 215044: no board thermal model | 1 | pow |

The baseline's 8 Warning 10230 messages (`mac_tile.v(32)`) do not appear,
because `mac_tile.v` is not in this corelet's closure. Every other kind matches
the baseline.

## Comparison with the baseline

Baseline: `main`, run `run-20261122T223701Z-ae4aa5`. Difference = this design
minus the baseline.

| Metric | Baseline (WS) | Output-stationary | Difference |
| --- | --- | --- | --- |
| Fmax, Slow 1200mV 100C | 67.91 MHz | 69.96 MHz | +2.05 MHz (+3.0%) |
| Register-to-register Fmax, Slow 1200mV 100C | 80.33 MHz | 77.76 MHz | -2.57 MHz (-3.2%) |
| Total thermal power | 184.76 mW | 192.36 mW | +7.60 mW (+4.1%) |
| Core dynamic / static / I/O | 55.71 / 119.01 / 10.04 mW | 63.25 / 119.07 / 10.04 mW | +7.54 / +0.06 / 0.00 mW |
| Logic elements | 6,200 | 7,559 | +1,359 (+21.9%) |
| Dedicated logic registers | 3,043 | 3,690 | +647 (+21.3%) |
| Memory bits | 18,432 | 5,120 | -13,312 (-72.2%) |
| M9K blocks | 9 | 10 | +1 |
| Virtual pins | 845 | 848 | +3 |
| Warnings | 45 | 38 | -7 |

## Cycles and latency

Not measured in this work; no simulation was rerun. For reference, the
committed logs for the same case (`trained_validation_0000`, 128 final outputs)
report:

- `main`: `docs/results/part4/simulation.log`, `cycles=3430`, `checked_lanes=2976`.
- `output_stationary` @ `246b858`: `docs/results/part4/simulation.log`,
  `cycles=1056`, `check_cycles=96`, `checked_lanes=256`.

The two `core_tb.v` versions check different amounts of intermediate data, so
these cycle counts are not known to be comparable. Latency comparison
(cycles / Fmax): not measured.
