# Task 2: Quartus runs of the teammate designs

Each teammate design is compiled with the unchanged Part 5 flow of `main`
(`fpga/`, Quartus Prime 19.1, Cyclone IV GX EP4CGX150DF31I7AD, `corelet` as top,
virtual pins, 20 ns budget clock, 20% input activity) and compared with the
baseline run on `main`. The teammate branches change `hardware/rtl` in
incompatible ways, so each design is compiled from its own branch at a pinned
commit, not merged into this branch. Only the summaries are committed here.

| Folder | Design | Branch @ pinned commit | Author | Packager dry run (2026-11-30) | Quartus run |
|---|---|---|---|---|---|
| [output_stationary/](output_stationary/) | Output-stationary corelet | `output_stationary` @ `246b858` | Chandler Chen | OK: 9 RTL files, 848 virtual-pin bits, 327 toggled inputs | Compiled: [`run-20261130T090657Z-283cac`](output_stationary/run-20261130T090657Z-283cac/summary.md) |
| [differential/](differential/) | Part 2 differential corelet | `part2-differential` @ `e426b92` | Chandler Chen | OK: 8 RTL files, 848 virtual-pin bits, 329 toggled inputs | Compiled: [`run-20261130T091041Z-d0f5ac`](differential/run-20261130T091041Z-d0f5ac/summary.md) |
| [multicore/](multicore/) | `scalable_core` (multi-core), board version | `alpha-scalable-multicore` @ `3df6c1d` + board fix | yiming-lu, wuwlwuwl | Own packager with main's Part 5 code; top `mc_quartus_top` (pass-through) | Compiled for 1, 2 and 4 cores: [README](multicore/README.md) |

## Comparison with the baseline

Baseline: `main`, run `run-20261122T223701Z-ae4aa5`
([summary](../../docs/results/part5/run-20261122T223701Z-ae4aa5/summary.md)).
All three runs use the same unchanged flow and settings (20 ns budget clock,
power at 50 MHz with 20% input toggle, vectorless). Every number is copied
from the runs' reports; the difference to the baseline is in parentheses.

| Metric | Baseline (weight-stationary) | Output-stationary | Differential (Part 2) |
|---|---|---|---|
| Run | `run-20261122T223701Z-ae4aa5` | `run-20261130T090657Z-283cac` | `run-20261130T091041Z-d0f5ac` |
| Fmax, Slow 1200mV 100C | 67.91 MHz | 69.96 MHz (+2.05) | 65.88 MHz (-2.03) |
| Fmax, Slow 1200mV -40C | 73.86 MHz | 76.79 MHz (+2.93) | 73.4 MHz (-0.46) |
| Register-to-register Fmax, Slow 1200mV 100C | 80.33 MHz | 77.76 MHz (-2.57) | 85.14 MHz (+4.81) |
| Worst official setup path ends at | `array_busy` | `D_pmem[62]` | `array_busy` |
| Total thermal power | 184.76 mW | 192.36 mW (+7.60) | 190.80 mW (+6.04) |
| Core dynamic thermal | 55.71 mW | 63.25 mW (+7.54) | 61.70 mW (+5.99) |
| Core static thermal | 119.01 mW | 119.07 mW (+0.06) | 119.06 mW (+0.05) |
| I/O thermal | 10.04 mW | 10.04 mW (0.00) | 10.04 mW (0.00) |
| Logic elements | 6,200 | 7,559 (+1,359) | 6,593 (+393) |
| Dedicated logic registers | 3,043 | 3,690 (+647) | 3,106 (+63) |
| Memory bits | 18,432 | 5,120 (-13,312) | 18,432 (0) |
| M9K blocks | 9 | 10 (+1) | 9 (0) |
| Pins / virtual pins | 1 / 845 | 1 / 848 | 1 / 848 |
| Warnings (map / fit / pow / sta) | 45 (17 / 4 / 24 / 0) | 38 (10 / 4 / 24 / 0) | 45 (17 / 4 / 24 / 0) |
| Cycles for the same layer | 3,430 (`core_tb`, quoted from `main`'s log) | not measured (see [output_stationary/](output_stationary/README.md#cycles-and-latency)) | not measured |
| Latency (cycles / Fmax) | not measured | not measured | not measured |

Notes:

- Output-stationary memory: 10 FIFOs (new IFIFO, L0, 8 OFIFO lanes) of
  16 x 32 bits, since its `FIFO_DEPTH` default is 16 instead of 64.
- The output-stationary branch's own `core_tb` log reports 1,056 cycles for the
  same case, but its testbench checks different intermediate data than
  `main`'s, so the cycle counts are not known to be comparable.
- The differential branch's `differential_tb` logs report 128,880 cycles
  (conventional, 8 passes) and 83,850 cycles (differential, 5 passes) for four
  frames on the same corelet; see [differential/](differential/README.md#cycles-time-and-energy-per-frame).
- The multi-core design is not in the table above: `scalable_core` contains full
  `core` copies with their scratchpads, so its runs include the SRAMs and are
  compared across core counts instead (1 / 2 / 4 cores: 62.09 / 58.99 / 55.01 MHz
  at Slow 1200mV 100C, 235.34 / 332.95 / 544.15 mW, 6,845 / 13,862 / 28,348 LEs,
  81 / 162 / 324 M9Ks); see [multicore/](multicore/README.md).

## Flow on ieng6 (per design)

Use a worktree of the teammate branch at the pinned commit next to a checkout of
`alpha-ax7020-onboard` (here `~/ece284`). Replace `<commit>` and `<folder>` with
the values in the table.

```bash
PY=/software/Python/python-3.11.3/bin/python3.11
QBIN=/software/quartus-lite/quartus/bin
cd ~/ece284 && git fetch origin
git worktree add --detach ../q_<folder> <commit> && cd ../q_<folder>
$PY -B -m unittest -v verification.tests.test_prepare_course_quartus
$PY -B -m fpga.scripts.prepare_course_quartus      # -> artifacts/fpga/run-<id>/
cd artifacts/fpga/run-<id>
date -u +%Y-%m-%dT%H:%M:%SZ > compile.started-utc.txt
nohup $QBIN/quartus_sh -t compile.tcl > compile.log 2>&1; echo $? > compile.exit.txt
date -u +%Y-%m-%dT%H:%M:%SZ > compile.finished-utc.txt
$QBIN/quartus_sta -t reg2reg_sta.tcl > reg2reg.log 2>&1; echo $? > reg2reg.exit.txt
cd - && $PY -B -m fpga.scripts.summarize_quartus artifacts/fpga/run-<id> \
    --out-root ~/ece284/alpha/quartus/<folder>
```

Start each compile exactly once per package (see the Flow caution in
`docs/design/part5_fpga.md`). Commit `alpha/quartus/<folder>/run-<id>/` on
`alpha-ax7020-onboard`; the full Quartus project stays in the teammate worktree's
ignored `artifacts/fpga/`. Remove the worktree afterwards with
`git worktree remove ../q_<folder>`.
