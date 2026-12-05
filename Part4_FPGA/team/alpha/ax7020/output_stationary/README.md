# Part 3: the output-stationary `core` on the AX7020

Design: an output-stationary datapath that replaces the weight-stationary one for
Part 1 Steps 2-4 (related to Step 6 option 5). Source: branch `output_stationary`
@ `246b858d1b335b7dd265fcf6f9a9ce4a49414663` (Chandler Chen). Its Quartus run is
in [../../quartus/output_stationary/](../../quartus/output_stationary/).

The branch is not merged here. Every script extracts the pinned commit with
`git archive` (exact repository bytes, LF) into `work/<tag>/src/` and records
the commit and the SHA-256 of every RTL and testbench file it uses. The branch's
`core.v` runs on the board unchanged, apart from the same SRAM-model patch as the
baseline (explicit `wire` ports; see
[../README.md](../README.md#known-blocker-sram-models)).

## Method

The same as the baseline: [rtl/os_seq.v](rtl/os_seq.v) replays the branch's own
`hardware/tb/core_tb.v` one testbench tick per clock, and
[rtl/os_selftest.v](rtl/os_selftest.v) holds the ROMs, the testbench's registered
`*_q` stage (now including `psum_shift`), the core and the compare logic. Both
schedules of that testbench run on the same bitstream, selected per run through
VIO:

| Schedule | What the testbench does | Checks per case | Cycles per case |
|---|---|---|---|
| in place | The PEs accumulate all nine kernel positions; one unload per pixel tile; ReLU | 256 (32 vectors x 8 lanes) | 1,056 |
| tap-wise | Unload after every kernel position, accumulate in the SFU (all seven course stages), ReLU | 1,536 (192 vectors x 8 lanes) | 2,320 |

Besides the value comparisons, the board repeats the testbench's protocol checks
(OFIFO vector present at every OFIFO read, OFIFO empty after each unload, L0 and
IFIFO ready before each execute, core error, array drain timeout); their count
is reported as `proto`. A run whose schedule differs from the previous one
starts like a new `core_tb.v` invocation (sticky addresses and `D_xmem` return
to their initial values).

ROM slots 0-6 hold the branch's 7 generated cases and slot 7 the real trained
VGG16 `features.27` case (`--trained`), converted to the branch's
output-stationary format by [scripts/prep_trained.py](scripts/prep_trained.py):
all 15 course files must be byte-identical to the branch's official conversion
record (`docs/results/part4/trained_vector_manifest.json`, which verified the
checkpoint and its 91.57% test accuracy).

## Results (2026-12-01)

Simulation `evidence/s8/` (iverilog 10.1 and XSim 2018.3, base and corrupt ROMs,
8 cases): PASS. The branch's `core_tb.v` reports `cases=8 checked_lanes=2048
mismatches=0 cycles=8448` in place and `checked_lanes=12288 ... cycles=18560`
tap-wise, and the board traces equal both `core_tb.v` traces byte for byte.

Board runs (JTAG target `210512180081`, DONE pin 1). Order: automatic in-place
case 0, cases 1-7 in place, cases 0-7 tap-wise, case 0 in place again (17 runs):

| Board run | Build | Core clock | ROMs | Result |
|---|---|---|---|---|
| `evidence/hwt50/` | `t50` | 50 MHz | base | 17/17 runs PASS, including the trained case in both schedules: 256 checks / 1,056 cycles in place, 1,536 / 2,320 tap-wise, 0 mismatches, 0 protocol failures |
| `evidence/hwt100/` | `t100` | 100 MHz | base | 17/17 runs PASS, same counts as at 50 MHz |
| `evidence/hwtc50/` | `tc50` | 50 MHz | corrupt | Case 0 FAILs exactly as predicted: in place 1 mismatch, first_fail `8815823D` (OFIFO -> PMEM, output 5, lane 3); tap-wise 2 mismatches, first_fail `901587BA` (SFU accumulation, output 5, lane 3); every other run PASSes |

Builds (Vivado 2018.3, post-route; utilization includes the self-test and VIO):

| Build | Setup WNS | Hold WNS | Slice LUTs | Registers | BRAM tiles | DSPs | Vectorless power (total / dynamic) |
|---|---|---|---|---|---|---|---|
| `t50` | 8.629 ns | 0.041 ns | 6,043 (11.4%) | 5,677 (5.3%) | 34.5 (33 RAMB36 + 3 RAMB18, 24.6%) | 0 | 0.277 / 0.166 W |
| `t100` | 1.670 ns | 0.047 ns | 6,044 (11.4%) | 5,677 (5.3%) | 34.5 (24.6%) | 0 | 0.338 / 0.227 W |
| `tc50` (corrupt) | 8.629 ns | 0.041 ns | 6,043 | 5,677 | 34.5 | 0 | same as `t50` |

Compared with the baseline board design (`../baseline/`, `t50`: 4,735 LUTs,
4,788 registers, 47.5 BRAM tiles), the OS design uses more logic (output-stationary
PEs and the IFIFO) and fewer BRAM tiles (FIFO depth 16 instead of 64, and a
smaller golden ROM because `kernel_psum.txt` has 144 instead of 324 words).

## Files

| Path | Role |
|---|---|
| `rtl/os_seq.v` | Testbench-step sequencer for both schedules |
| `rtl/os_selftest.v` | ROMs, registered stage, `core`, compare, protocol checks and counters |
| `fpga/os_board_top.v` | MMCM (50 or 100 MHz), keys, LEDs, VIO with schedule select |
| `sim/tb_os_selftest.v`, `sim/os_tb_trace.v` | Self-test simulation and `core_tb.v` trace recorder |
| `scripts/os_common.py` | Pinned commit, source extraction, expected values and checks |
| `scripts/gen_mem.py`, `scripts/prep_trained.py` | ROM images; 8-case vector folder with the trained case |
| `scripts/run_sim.py`, `scripts/run_build.py`, `scripts/build.tcl` | Simulation and Vivado build |
| `scripts/run_hw.py`, `scripts/hw_run.tcl` | JTAG programming and VIO readback |

The board top reuses `../baseline/rtl/ax_reset_sync.v` and
`../baseline/constraints/ax7020.xdc`; generic helpers come from
`../baseline/scripts/common.py`.

## Run (repository root, Windows; `git fetch origin output_stationary` first)

```powershell
python -B alpha/ax7020/output_stationary/scripts/run_sim.py --trained --tag <tag>
python -B alpha/ax7020/output_stationary/scripts/run_build.py --trained --clk-div 20 --variant base --tag <tag>
python -B alpha/ax7020/output_stationary/scripts/run_hw.py --build-tag <build tag> --tag <tag>
```

`--clk-div 10` builds 100 MHz; `--variant corrupt` flips one bit of `out.txt`
word 5 of case 0 (1 predicted mismatch in place, 2 tap-wise).
