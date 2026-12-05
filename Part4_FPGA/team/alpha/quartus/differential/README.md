# Differential-input corelet in Quartus

Source: branch `part2-differential` @ `e426b92339a62ee21fc5d0ba260b87be7fb4e248`
(Chandler Chen). This is course Part 2 (differential input processing for video
frames), a required part rather than a Step 6 +alpha, so report it in its own
section.

## What changes for Quartus

- `corelet` gains inputs `act_signed`, `sfu_ofifo` and `sfu_shift`; each PE has a
  signed/unsigned activation mode, and the SFU adds the nibble shift-and-add and
  the Y0 reconstruction selects.
- The extra Y0 psum bank is in `core.v`, outside `corelet`, so Quartus does not
  see it (as with the other SRAMs).

## Packager dry run (2026-11-30, `prepare_course_quartus --check-only`)

```text
PREPARE_INPUTS_OK top=corelet part=EP4CGX150DF31I7AD rtl=8 virtual=848 toggle20=329 inactive=1
PREPARE_RTL_CLOSURE mac.v mac_tile.v mac_array.v fifo_sync.v l0.v ofifo.v sfu.v corelet.v
```

No script change is needed. The branch's own `docs/design/part5_fpga.md` states
that this corelet has not been compiled in Quartus; it has now been compiled
here (below).

## Status

**Compiled.** Run `run-20261130T091041Z-d0f5ac`, summary in
[run-20261130T091041Z-d0f5ac/summary.md](run-20261130T091041Z-d0f5ac/summary.md).

## Measured results (`run-20261130T091041Z-d0f5ac`)

Every value is copied from the run's reports in
[run-20261130T091041Z-d0f5ac/reports/](run-20261130T091041Z-d0f5ac/reports/).
The package was generated fresh from `e426b92` (manifest `dirty: false`) and
compiled once: Quartus Prime 19.1.0 Build 670 Lite, Full Compilation
successful, 0 errors, compile 2026-11-30T09:10:44Z to 09:13:08Z. Both
`compile.exit.txt` and `reg2reg.exit.txt` are 0; the log holds one Quartus Prime
Shell session and no `Refusing to reuse` or `COURSE_CORELET_ERROR` line.
Settings are the unchanged Part 5 flow: EP4CGX150DF31I7AD, 20.000 ns
`corelet_clk`, 2 ns max / 0 ns min on all virtual-pin I/O, per-bit 20% input
toggle.

Official timing (`.sta.rpt`):

| Timing model | Fmax | Restricted Fmax | Setup slack | Hold slack | Min pulse width slack |
| --- | --- | --- | --- | --- | --- |
| **Slow 1200mV 100C** | **65.88 MHz** | **65.88 MHz** | 4.820 ns | 0.316 ns | 9.727 ns |
| Slow 1200mV -40C | 73.4 MHz | 73.4 MHz | 6.376 ns | 0.322 ns | 9.714 ns |
| Fast 1200mV -40C | not reported | not reported | 10.838 ns | 0.116 ns | 9.412 ns |

- As in the baseline, the worst setup path of every model ends at the virtual
  output `array_busy`. Slow 1200mV 100C:
  `ofifo:output_buffer|fifo_sync:g_lane[4].lane_fifo|count[0]` → `array_busy`,
  slack 4.820 ns, data delay 9.682 ns, clock skew -3.478 ns. Slow 1200mV -40C:
  `g_lane[4].lane_fifo|count[1]` → `array_busy` (6.376 ns). Fast 1200mV -40C:
  input `inst[0]` → `array_busy` (10.838 ns, data delay 5.142 ns).
- No unconstrained clocks, ports or paths.

Register-to-register Fmax ([reg2reg_sta.tcl](run-20261130T091041Z-d0f5ac/reports/reg2reg_sta.tcl),
all virtual-pin paths cut, same post-fit database; supplementary):

| Timing model | Fmax | Worst setup path |
| --- | --- | --- |
| **Slow 1200mV 100C** | **85.14 MHz** | `ofifo:output_buffer|fifo_sync:g_lane[4].lane_fifo|count[0]` → `l0:input_buffer|fifo_sync:vector_fifo` M9K `portb_address_reg0` (slack 8.254 ns) |
| Slow 1200mV -40C | 96.03 MHz | `g_lane[4].lane_fifo|count[1]` → same register (slack 9.587 ns) |
| Fast 1200mV -40C | 180.21 MHz | `g_lane[4].lane_fifo|count[1]` → same register (slack 14.451 ns) |

Power (Power Analyzer, 50 MHz SDC clock, vectorless, 20% input toggle):

| Item | Value |
| --- | --- |
| **Total thermal power** | **190.80 mW** |
| Core dynamic thermal | 61.70 mW |
| Core static thermal | 119.06 mW |
| I/O thermal | 10.04 mW |
| Confidence | Low: user provided insufficient toggle rate data |

329 input bits carry the 20% / 0.5 assignment; 307 appear in Signal
Activities. The 22 absent bits are the same unread SRAM addresses as in the
baseline, `inst[17:7]` and `inst[30:20]`.

Resources (Fitter):

| Resource | Used |
| --- | --- |
| Total logic elements | 6,593 / 149,760 (4%) |
| Total combinational functions | 6,451 / 149,760 (4%) |
| Dedicated logic registers | 3,106 / 149,760 (2%) |
| Total memory bits | 18,432 / 6,635,520 (< 1%) |
| M9K blocks | 9 / 720 (1%) |
| Embedded Multiplier 9-bit elements | 0 / 720 (0%) |
| Pins / virtual pins | 1 (`clk`) / 848 |
| PLLs | 0 / 8 |

Memory is unchanged from the baseline: `FIFO_DEPTH` = 64 (manifest) and the
same 9 inferred RAMs, the L0 vector FIFO and the 8 OFIFO lanes (Warning 276020).

Warnings: 45 (Analysis & Synthesis 17, Fitter 4 with one critical, Power
Analyzer 24, Timing Analyzer 0), listed in
[warnings.txt](run-20261130T091041Z-d0f5ac/reports/warnings.txt). They are the
same kinds and counts as the baseline:

| Message | Count | Stage |
| --- | --- | --- |
| Warning 10230 at `mac_tile.v(36)`: truncated value with size 32 to match size of target (3) | 8 | map |
| Warning 276020: inferred RAM, pass-through logic added | 9 | map |
| Warning 292013: LogicLock needs a subscription | 1 | fit |
| Warning 15714, Critical Warning 169085, Warning 169177: `clk` has no pin location or I/O standard | 1 / 1 / 1 | fit |
| Warning 215007 + 215008 per unused `inst` bit | 1 + 22 | pow |
| Warning 215044: no board thermal model | 1 | pow |

Warning 10230 now points at line 36 instead of 32 because the branch edits
`mac_tile.v`; the line is still `localparam [COL_W-1:0] THIS_COLUMN = COL_INDEX;`.

## Comparison with the baseline

Baseline: `main`, run `run-20261122T223701Z-ae4aa5`. Difference = this design
minus the baseline.

| Metric | Baseline (WS) | Differential | Difference |
| --- | --- | --- | --- |
| Fmax, Slow 1200mV 100C | 67.91 MHz | 65.88 MHz | -2.03 MHz (-3.0%) |
| Register-to-register Fmax, Slow 1200mV 100C | 80.33 MHz | 85.14 MHz | +4.81 MHz (+6.0%) |
| Total thermal power | 184.76 mW | 190.80 mW | +6.04 mW (+3.3%) |
| Core dynamic / static / I/O | 55.71 / 119.01 / 10.04 mW | 61.70 / 119.06 / 10.04 mW | +5.99 / +0.05 / 0.00 mW |
| Logic elements | 6,200 | 6,593 | +393 (+6.3%) |
| Dedicated logic registers | 3,043 | 3,106 | +63 (+2.1%) |
| Memory bits | 18,432 | 18,432 | 0 |
| M9K blocks | 9 | 9 | 0 |
| Virtual pins | 845 | 848 | +3 |
| Warnings | 45 | 45 | 0 |

## Cycles, time and energy per frame

Not measured in this work; no simulation was rerun. For reference, the
committed `differential_tb` logs of `e426b92` (four frames, case `provided`;
case `saturating` gives the same counts) report, on this same corelet:

| Method | Log | Passes | Cycles | check_cycles |
| --- | --- | --- | --- | --- |
| Conventional | `docs/results/differential/simulation_conventional.log` | 8 | 128,880 | 9,984 |
| Differential | `docs/results/differential/simulation_differential.log` | 5 | 83,850 | 8,448 |

Time and energy per frame: not measured. The power above is a vectorless
estimate at the 50 MHz SDC clock, not a measurement of the frame workload.
Cycles of this corelet for the baseline's `core_tb` layer: not measured.
