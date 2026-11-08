# Alpha3 GUI board evidence · 2026-11-08

The user built the current baseline design in Vivado 2018.3 project
`F:/Vivado/284final_project_a3/284final_project_a3.xpr` and supplied two Hardware
Manager VIO screenshots from the AX7020. Both observed cases pass at the build's
50 MHz core clock. These readings were transcribed from the original screenshots;
they were **not collected by `run_hw.py`**.

- [Sample 0, intermediate checks enabled](screenshots/sample0-inter1.png):
  status **21** (`0x15`), runs **1**, checks **420**, cycles **9681**,
  mismatches/watchdog/first_fail **0**.
- [Sample 1, intermediate checks enabled](screenshots/sample1-inter1.png):
  status **53** (`0x35`), runs **2**, checks **420**, cycles **9681**,
  mismatches/watchdog/first_fail **0**.

Status decoding uses `a3_board_top.v`: bits 6:5 select the sample, bit 4 is
intermediate checking, and bits 3:0 are busy/done/fail/pass. Both screenshots
therefore show **busy=0, done=1, fail=0, pass=1**. Original image bytes were copied
without editing; filenames, sizes and SHA256 values are recorded in
[summary.json](summary.json).

Only these two cases are confirmed in this session. Sample 2, all
`check_intermediate=0` cases, 100 MHz operation, corrupt-golden tests and reset
robustness remain unconfirmed here. The 2026-11-04 automated results are a separate
historical evidence set.

The copied [timing report](reports/a3_board_top_timing_summary_routed.rpt) gives
setup WNS **10.513 ns**, hold WHS **0.043 ns**, and zero setup/hold TNS.
The [clock report](reports/a3_board_top_clock_utilization_routed.rpt) records a
20 ns core clock. The [route report](reports/a3_board_top_route_status.rpt) records
7338/7338 routable nets fully routed and zero routing errors. The
[utilization report](reports/a3_board_top_utilization_placed.rpt) is explicitly
**Fully Placed**: 4057 LUTs and 4213 registers. The
[power report](reports/a3_board_top_power_routed.rpt) estimates 0.247 W; this is
not a board power measurement.

[runme.log](reports/runme.log) records successful bitstream generation with
0 errors, 0 critical warnings and **6 ordinary warnings**. The
[routed DRC report](reports/a3_board_top_drc_routed.rpt) preserves all six:

- **REQP-1839 ×4:** asynchronous reset can affect the `kij` ROM BRAM enable
  through inferred gating. Default static timing does not cover that reset
  assertion hazard. Passing these two runs does not resolve the warning or
  establish reset robustness.
- **RTSTAT-10 ×1:** debug-hub nets without routable loads.
- **ZPS7-1 ×1:** PS7 is absent in this PL-only design. No PS, DDR or boot-image
  validation is claimed.

The local implementation artifacts were hashed when this archive was prepared;
the large bitstream, debug probes and checkpoints are not copied into it:

- `a3_board_top.bit`: `c6ec9c1243a64c5b08ffedbaccdedf6f242b28f0e52a4a77e1187c571ded7007`
- `a3_board_top.ltx`: `9dfa19f36183cb6b8d880cdd07d9b48f2b75c0096c49edb573dfdb54e0cb8b78`

The screenshots do not display BUILD_ID or a bitstream digest, so these hashes
identify the local files inspected during archiving; they do not independently
prove which image was loaded on the board. This GUI workflow did not capture a
pre-synthesis RTL hash snapshot, and this archive does not claim one.
