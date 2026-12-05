# Multi-core design in Quartus (board version, 1 / 2 / 4 cores)

Design: `scalable_core` (branch `alpha-scalable-multicore` @
`3df6c1d2d747ccb54ef23be9a58b16e76e7f4ee3`, yiming-lu), which instantiates
`NUM_CORES` unchanged `core` copies behind a tagged tile interface. It is
compiled in its **board version**, the same RTL that passes on the AX7020
([../../ax7020/multicore/](../../ax7020/multicore/README.md#the-board-fix)): the
teammate file plus one scripted change that registers the release-triggered
core reset (removes a combinational loop), and the SRAM `wire` patch. The
teammate branch is unchanged; both changes are applied to the extracted files
per run and recorded in each `manifest.json` under `design.rtl_fix`.

## Flow

[scripts/prepare_mc_quartus.py](scripts/prepare_mc_quartus.py) builds the
package with main's Part 5 code, unchanged: `fpga/scripts/prepare_course_quartus.py`
(instantiation closure, ANSI port parsing, `compile.tcl` / SDC validation,
package writer), `fpga/quartus/compile.tcl`, `reg2reg_sta.tcl` and
`fpga/constraints/corelet.sdc`. Same part (EP4CGX150DF31I7AD), Quartus Prime
19.1 Lite, 20 ns budget clock on `clk`, every port bit except `clk` a virtual
pin, every input bit except `reset` at a 20% toggle rate, vectorless power at
50 MHz. The only new input is the top
[rtl/mc_quartus_top.v](rtl/mc_quartus_top.v), a pass-through to `scalable_core`
with constant `NUM_CORES` / `CORE_ID_W`, because main's header parser does not
evaluate `scalable_core`'s `$clog2` parameter default.

The packages were made on Windows and compiled once each on ieng6
(`~/ece284_alpha_quartus/`, 2026-12-01, `run_all.sh` sequentially: compile
`quartus_sh -t compile.tcl`, then `quartus_sta -t reg2reg_sta.tcl`). The
reports were copied back without the Quartus databases and summarized with
main's `fpga/scripts/summarize_quartus.py`, unchanged, into `run-<id>/` here.

**Not comparable one-to-one with the course corelet:** `scalable_core`
contains full `core` copies, so these runs include each core's behavioral
scratchpads (one 32x2048 XMEM and two 128x2048 PMEM banks, mapped to M9K
blocks) and the tile router. Compare the core counts with each other; the
1-core run shows what the scratchpads and the wrapper add to one core.

## Results

All three: Full Compilation successful, 0 errors; `compile.exit.txt` and
`reg2reg.exit.txt` are 0; no combinational-loop warning.

| Metric | 1 core | 2 cores (testbench / board size) | 4 cores |
|---|---|---|---|
| Run | [`run-20261201T110548Z-059455-c1`](run-20261201T110548Z-059455-c1/summary.md) | [`run-20261201T110550Z-12c304-c2`](run-20261201T110550Z-12c304-c2/summary.md) | [`run-20261201T110551Z-48aa63-c4`](run-20261201T110551Z-48aa63-c4/summary.md) |
| Fmax, Slow 1200mV 100C | 62.09 MHz | 58.99 MHz | 55.01 MHz |
| Worst official setup path ends at | `array_busy_mask[0]` | `tile_release_ready` | `tile_release_ready` |
| Register-to-register Fmax, Slow 1200mV 100C | 73.25 MHz | 70.61 MHz | 65.29 MHz |
| Total thermal power | 235.34 mW | 332.95 mW | 544.15 mW |
| Core dynamic / static / I/O | 106.13 / 119.17 / 10.04 mW | 203.19 / 119.72 / 10.04 mW | 413.29 / 120.81 / 10.04 mW |
| Logic elements | 6,845 | 13,862 | 28,348 |
| Dedicated logic registers | 3,417 | 6,821 | 13,610 |
| Memory bits / M9K blocks | 608,256 / 81 | 1,216,512 / 162 | 2,433,024 / 324 |
| Virtual pins | 634 | 638 | 648 |
| Warnings | 28 | 37 | 61 |
| Compile time on ieng6 | 2 min 31 s | 4 min 30 s | 9 min 12 s |

Power confidence is Low for all three (vectorless estimate). The warnings are
the baseline's kinds: Warning 10230 at `mac_tile.v(32)` (8), Warning 276020
inferred RAMs (12 per core), the `clk` pin location / I/O standard (Critical
Warning 169085 and Warnings 15714, 169177), LogicLock licensing (292013), no
board thermal model (215044); the 1-core run also reports
`tile_alloc_core` / `tile_cmd_core` stuck at GND (13024, 13410), which is
expected with a single core.

Observations:

- Logic, registers, memory and dynamic power scale almost linearly with the
  core count (each core adds about 7,000 LEs, 3,400 registers, 81 M9Ks and
  100 mW of dynamic power at 20% activity); static and I/O power stay flat.
- Fmax falls by about 3-4 MHz per doubling. The official worst path moves from
  a core's status output (1 core) to the wrapper's `tile_release_ready`, whose
  owner-table lookup and per-core status mux grow with `NUM_CORES`.
- The 2-core design is the size that runs on the AX7020 board; 4 cores still fit
  the EP4CGX150 (19% LEs, 45% M9Ks).

## Reproduce

```powershell
python -B alpha/quartus/multicore/scripts/prepare_mc_quartus.py --cores 2      # -> work/packages/run-<id>-c2/
```

Copy the package to the Quartus machine, run `quartus_sh -t compile.tcl` once
inside it (then optionally `quartus_sta -t reg2reg_sta.tcl`), copy it back, and
summarize with
`python -B -m fpga.scripts.summarize_quartus <package> --out-root alpha/quartus/multicore`.
