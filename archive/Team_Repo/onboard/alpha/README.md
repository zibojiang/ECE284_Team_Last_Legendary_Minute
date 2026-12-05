# +alpha: board tests and Quartus runs of the team designs

This folder lives only on branch `alpha-ax7020-onboard`, never on `main`. Keep the
branch current with `git merge origin/main` (no rebase or force push). The
baseline Part 5 Quartus flow and its results stay on `main` in `fpga/` and
`docs/results/part5/`.

The +alpha work has four parts:

| Part | What | Tool and target | Folder |
|---|---|---|---|
| 1 | The `main` weight-stationary `core` on a real board | Vivado 2018.3, ALINX AX7020 (XC7Z020-2CLG400I), JTAG + VIO | [ax7020/baseline/](ax7020/baseline/) |
| 2 | Each teammate design's `corelet` through the course Part 5 flow, compared with the baseline | Quartus Prime 19.1, Cyclone IV GX EP4CGX150DF31I7AD, on the ieng6 Linux servers | [quartus/](quartus/) |
| 3 | Each teammate +alpha design on the same real board, with the Part 1 harness as template | Vivado 2018.3, ALINX AX7020 | [ax7020/output_stationary/](ax7020/output_stationary/), [ax7020/multicore/](ax7020/multicore/) |
| 4 | Another network on the unmodified `main` core: a W4A4 BERT-tiny text classifier whose matrix products all run on the 8x8 array (course option "mapping other networks: NLP") | PyTorch, Icarus Verilog; no RTL change, so no new FPGA run | [nlp/](nlp/) (branch `alpha-nlp`) |

The differential design (branch `part2-differential`) is course Part 2, not a
Step 6 +alpha, so it is not run on the board; its Quartus run is part of Part 2
here ([quartus/differential/](quartus/differential/)).

Parts 1 and 3 share [ax7020/](ax7020/), so the board files (constraints, board
top, build and JTAG scripts) can be shared once Part 1 runs on the board.

## Status

| Item | Status |
|---|---|
| Part 1: simulation | iverilog and XSim self-test pass with 8 cases (`ax7020/baseline/evidence/sim7`) |
| Part 1: board run | **PASS on the AX7020** at 50 and 100 MHz for the 7 generated cases **and the real trained VGG16 `features.27` case** (all 128 raw and 128 ReLU outputs equal `psum_raw.txt` / `psum.txt`): 2976 checks and 3430 cycles each, 0 mismatches; the corrupt-ROM control fails exactly as predicted (`ax7020/baseline/evidence/hw*`) |
| Part 2: output_stationary | Compiled (`run-20261130T090657Z-283cac`): 69.96 MHz at Slow 1200mV 100C, 192.36 mW, 7,559 LEs |
| Part 2: differential | Compiled (`run-20261130T091041Z-d0f5ac`): 65.88 MHz at Slow 1200mV 100C, 190.80 mW, 6,593 LEs |
| Part 2: multicore | Compiled in its board version (loop fix) for 1, 2 and 4 cores, SRAMs included: 62.09 / 58.99 / 55.01 MHz at Slow 1200mV 100C, 235.34 / 332.95 / 544.15 mW, 6,845 / 13,862 / 28,348 LEs (`quartus/multicore/`) |
| Part 3: output_stationary | **PASS on the AX7020** at 50 and 100 MHz in both of the branch's schedules (in place: 256 checks, 1,056 cycles; tap-wise: 1,536 checks, 2,320 cycles), for the 7 generated cases and the real trained VGG16 case; the corrupt-ROM control fails exactly as predicted (`ax7020/output_stationary/evidence/hw*`) |
| Part 3: multicore | **PASS on the AX7020** at 50 and 100 MHz with 2 cores, all 4 testbench cases (3 tiles in 2 waves: 7,544 cycles, 1,500 tagged responses, 8,544 checked lanes; the real trained layer split over 2 cores), corrupt-ROM control fails exactly as predicted. Uses a board version of `scalable_core.v` that removes a combinational loop (Vivado DRC LUTLP-1) of the teammate RTL; the teammate branch is unchanged, see [ax7020/multicore/](ax7020/multicore/README.md#the-board-fix) |
| Part 4: accuracy | W4A4 BERT-tiny (attention included): SST-2 dev 82.45% against 83.03% in FP32, AG News test 93.03% against 92.87% (`nlp/results/accuracy_tables.md`) |
| Part 4: RTL simulation | **Bit-exact on the unmodified `core`**: 10 real sentences, 220 matrix products, 921,280 results, 0 mismatches in 6,223,135 clocks; logits recomputed from the RTL outputs identical; `hardware/rtl` identical to `origin/main` (`nlp/results/rtl_real.json`). Simulation only, no board run |

## Known blocker for Vivado

See [ax7020/README.md](ax7020/README.md#known-blocker-sram-models): resolved in the
board scripts by patched copies, with `main` unchanged. Quartus is not affected,
because the Part 5 flow compiles the SRAM-free `corelet`.

Generated files of every folder stay in an ignored `work/`.
