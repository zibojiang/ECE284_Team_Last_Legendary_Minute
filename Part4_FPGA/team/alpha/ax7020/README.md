# AX7020 board tests (Parts 1 and 3)

Every design runs on the ALINX AX7020 (XC7Z020-2CLG400I, Vivado 2018.3) the same
way: a hardware sequencer replays that design's own testbench one step per clock,
ROMs supply the stimulus and golden data, compare logic counts the testbench
checks, and the LEDs plus VIO over JTAG report the result. Only the PL is used;
the board is programmed over JTAG (volatile; flash, eMMC and SD are never written).

| Folder | Part | Design | Source (branch @ commit) | Status |
|---|---|---|---|---|
| [baseline/](baseline/) | 1 | Weight-stationary `core` | `main` | **PASS on the board** at 50 and 100 MHz: 7 generated cases plus the real trained VGG16 layer; corrupt-ROM control fails exactly as predicted |
| [output_stationary/](output_stationary/) | 3 | Output-stationary `core` | `output_stationary` @ `246b858` | **PASS on the board** at 50 and 100 MHz, in place and tap-wise, 7 generated cases plus the real trained VGG16 layer; corrupt-ROM control fails exactly as predicted |
| [multicore/](multicore/) | 3 | `scalable_core` with 2 cores | `alpha-scalable-multicore` @ `3df6c1d` (RTL), `multicore-testbench` @ `0dd7d0a` (testbench) | **PASS on the board** at 50 and 100 MHz, all 4 testbench cases including the real trained layer on 2 cores; corrupt-ROM control fails exactly as predicted. Board version of `scalable_core.v` (combinational loop removed by one scripted change) |

The Part 2 differential design (branch `part2-differential`) is not a +alpha
design and is not tested on the board.

## Board facts

- 50 MHz PL clock on U18; KEY1/KEY2 on N15/N16 (active low); LED1-LED4 on
  M14/M15/K16/J16 (lit at logic 0). See
  [baseline/constraints/ax7020.xdc](baseline/constraints/ax7020.xdc).
- On-board Digilent JTAG; Vivado 2018.3 lists target `210512180081` with devices
  `arm_dap_0` and `xc7z020_1` (checked 2026-11-30).
- Vivado 2018.3 needs ASCII paths without spaces, and `dbg_hub` generation fails
  when its temp path exceeds 146 characters, so `run_build.py` refuses work paths
  longer than 112 characters. Keep folder names and build tags short.

## Known blocker: SRAM models

`hardware/rtl/memory/sram_32b_w2048.v` and `sram_128b_w2048.v`, on `main` and on
every teammate branch, set `` `default_nettype none `` but declare ports without
`wire` (for example `input CLK;`). Vivado rejects this in XSim (`xvlog` VRFC
10-1103) and in synthesis (Synth 8-6735, see
[baseline/evidence/b50/](baseline/evidence/b50/)). iverilog 10.1 accepts it.

Resolved for the board flows only, by decision of 2026-11-30: `main` and the
teammate branches stay unchanged, and the board scripts compile copies that add
`wire` to the six port declarations of each file (`common.patch_srams` in
[baseline/scripts/common.py](baseline/scripts/common.py); the behavior does not
change). The teammate SRAM files are identical to `main`'s, so Part 3 reuses the
same patch.

## Plan for Part 3

1. Done: Part 1 passes on the board at 50 and 100 MHz with the ported JTAG/VIO
   scripts (`baseline/scripts/run_hw.py`, `hw_run.tcl`).
2. Done for output_stationary: each teammate design's scripts take that design's
   RTL and testbench from its pinned commit (`git archive` into `work/<tag>/src/`,
   exact repository bytes) and record the commit and file hashes, instead of
   merging the conflicting branches. The design-specific parts are the sequencer,
   the self-test, the ROM layout and the expected counts; the reset synchronizer,
   constraints, SRAM patch and Python helpers come from `baseline/`. The VIO
   keeps the baseline's layout plus a schedule select.
3. Per design, report on the board: PASS/FAIL, checks, cycles, WNS at 50 and
   100 MHz, utilization and the Vivado power estimate, next to the baseline.

| Board design (builds at 50 MHz) | Slice LUTs | Registers | BRAM tiles | Setup WNS at 50 / 100 MHz | Vectorless power at 50 / 100 MHz |
|---|---|---|---|---|---|
| baseline, 1 core, 8 cases (`baseline/evidence/t50`, `t100`) | 4,735 | 4,788 | 47.5 | 8.657 / 1.716 ns | 0.283 / 0.349 W |
| output_stationary, 1 core, 8 cases (`output_stationary/evidence/t50`, `t100`) | 6,043 | 5,677 | 34.5 | 8.629 / 1.670 ns | 0.277 / 0.338 W |
| multicore, 2 cores, 4 cases (`multicore/evidence/f50`, `f100`) | 8,416 | 7,539 | 112.5 | 7.261 / 0.701 ns | 0.357 / 0.498 W |

All include their self-test logic, ROMs and VIO, not only the cores. The
multicore design also holds a 58-bit x 8,192 microcode ROM and a larger golden
ROM, and its second core doubles the scratchpads, so its BRAM use is not a
like-for-like scaling figure.
