# Part 1: the `main` weight-stationary core on the AX7020 board

The unmodified `core` of `main` (corelet + HW7 SRAM models) runs on the AX7020 PL.
[rtl/ax_seq.v](rtl/ax_seq.v) replays [hardware/tb/core_tb.v](../../../hardware/tb/core_tb.v)
one testbench step per clock for each case in `hardware/tb/vectors/cases.txt`.
[rtl/ax_selftest.v](rtl/ax_selftest.v) holds the ROMs, the testbench's registered
`*_q` stage, `core`, and the compare logic. Per case the board must report 2976
checks, 3430 cycles and zero mismatches, the same numbers as `core_tb.v`.

The scripts read `hardware/rtl` and `hardware/tb` from the repository root, so this
folder must stay at `alpha/ax7020/baseline/` inside a checkout of `main` (or a branch of it).

## Files

| Path | Role |
|---|---|
| `rtl/ax_seq.v` | Testbench-step sequencer for all seven stages |
| `rtl/ax_selftest.v` | ROMs, registered stage, `core`, compare and counters |
| `rtl/ax_reset_sync.v` | Asynchronous-assert, synchronous-release reset |
| `fpga/ax_board_top.v` | MMCM (50 or 100 MHz core clock), keys, LEDs, VIO |
| `constraints/ax7020.xdc` | Clock, key and LED pins |
| `sim/tb_ax_selftest.v` | Simulation top for the self-test |
| `sim/ax_tb_trace.v` | Second top that records the `core_tb.v` input trace |
| `scripts/common.py` | Paths, source lists, expected values |
| `scripts/gen_mem.py` | ROM images from the vectors (`base`, or `corrupt` with one flipped bit) |
| `scripts/run_sim.py` | iverilog/XSim self-test and byte-for-byte trace comparison with `core_tb.v` |
| `scripts/run_build.py`, `scripts/build.tcl` | Vivado 2018.3 batch build with VIO |
| `scripts/run_hw.py`, `scripts/hw_run.tcl` | JTAG programming (volatile) and VIO readback of every case |
| `scripts/prep_trained.py` | 8-case vector folder: the 7 generated cases plus the real trained Part 4 case |

## Run (repository root, Windows)

```powershell
python -B alpha/ax7020/baseline/scripts/run_sim.py --tag <tag>                  # iverilog and XSim
python -B alpha/ax7020/baseline/scripts/run_sim.py --sims iverilog --tag <tag>  # iverilog only
python -B alpha/ax7020/baseline/scripts/run_build.py --clk-div 20 --variant base --tag <tag>  # 10 = 100 MHz; --variant corrupt
python -B alpha/ax7020/baseline/scripts/run_hw.py --build-tag <build tag> --tag <tag>        # board connected over JTAG
# add --trained to run_sim.py and run_build.py to put the real trained Part 4 case in slot 7
```

SRAM models: the board flows compile copies of `hardware/rtl/memory/sram_*.v`
written to `work/<tag>/rtl_fix/` that only add `wire` to the six port
declarations of each file (`common.patch_srams`), because Vivado rejects main's
files (see [../README.md](../README.md#known-blocker-sram-models)). main's files
are not changed. Every sim and build summary records the original and patched
SHA-256 under `sram_fix`. The `core_tb.v` reference trace still uses main's files.

Tool paths default to `F:\iverilog\bin` and `F:\Vivado\Vivado\2018.3\bin`; pass
`--iverilog-bin` / `--vivado-bin` elsewhere. Logs and `summary.json` go to
`evidence/<tag>/`; ROM images, traces and bitstreams stay in the ignored `work/<tag>/`.

## Status: passes on the board, including the trained VGG16 layer (2026-11-30)

Measured on the AX7020 over JTAG (target `210512180081`, device `xc7z020_1`,
DONE pin 1). Each run is the automatic case-0 run after configuration, then the
other cases and case 0 again, started through VIO.

### With the trained Part 4 case (`--trained`, 8 cases)

Slot 7 holds `trained_validation_0000`: the real trained VGG16 `features.27`
layer (8x8 channels, 4x4 map, 3x3 kernel) on CIFAR-10 validation image 0, the
same case `main` verifies in simulation for Part 4. Its 2976 checks include all
128 raw outputs and all 128 ReLU outputs, which are `psum_raw.txt` and
`psum.txt` of the export, plus all 324 kernel partial-sum vectors.

| Board run | Build | Core clock | ROMs | Result |
|---|---|---|---|---|
| `evidence/hwt50/` | `t50` | 50 MHz | base | 9/9 runs PASS, including the trained case: 2976 checks, 3430 cycles, 0 mismatches each |
| `evidence/hwt100/` | `t100` | 100 MHz | base | 9/9 runs PASS, same counts |
| `evidence/hwtc50/` | `tc50` | 50 MHz | corrupt | Case 0 FAIL with the predicted 2 mismatches and first_fail `90158BA2` (both runs); cases 1-7, including the trained case, PASS |

The trained course files are rebuilt by `scripts/prep_trained.py` from the
committed export in `artifacts/vectors/part4_trained_validation_0000/`. The
checkpoint is not in the repository, so instead of re-hashing it the script
requires all 14 course files to be byte-identical to those recorded by the
official conversion in `docs/results/part4/trained_vector_manifest.json`
(which verified the checkpoint and its 91.57% test accuracy), after checking
every export file hash, the recovery gate, an independent integer convolution
and all 1152 kernel partials. Every 8-case summary records this under `trained`.

### Generated cases only (7 cases)

| Board run | Build | Core clock | ROMs | Result |
|---|---|---|---|---|
| `evidence/hw50/` | `h50` | 50 MHz | base | 8/8 runs PASS: 2976 checks, 3430 cycles, 0 mismatches, 0 errors/timeouts each |
| `evidence/hwc50/` | `c50` | 50 MHz | corrupt | Case 0 FAIL with the predicted 2 mismatches and first_fail `90158BA2` (both runs); cases 1-6 PASS |
| `evidence/hw100/` | `h100` | 100 MHz | base | 8/8 runs PASS, same counts as at 50 MHz |
| `evidence/hwc100/` | `c100` | 100 MHz | corrupt | Same as `hwc50` |

Every run reads back the expected BUILD_ID (`A1000032`, `A1C00032`, `A1000064`,
`A1C00064`). The cycle and check counts equal `core_tb.v`'s, so the board
executes the course testbench's schedule cycle for cycle.

Builds (Vivado 2018.3, `xc7z020clg400-2`, post-route; the corrupt builds report
the same timing, utilization and power as the base build of their clock):

| Build | Setup WNS | Hold WNS | Slice LUTs | Registers | BRAM tiles | DSPs | Vectorless power (total / dynamic) |
|---|---|---|---|---|---|---|---|
| `t50` (8 cases) | 8.657 ns | 0.052 ns | 4,735 (8.9%) | 4,788 (4.5%) | 47.5 (46 RAMB36 + 3 RAMB18, 33.9%) | 0 | 0.283 / 0.172 W |
| `t100` (8 cases) | 1.716 ns | 0.042 ns | 4,733 (8.9%) | 4,788 (4.5%) | 47.5 (33.9%) | 0 | 0.349 / 0.237 W |
| `h50`, `c50` | 8.162 ns | 0.055 ns | 4,738 (8.9%) | 4,788 (4.5%) | 47.5 (33.9%) | 0 | 0.283 / 0.172 W |
| `h100`, `c100` | 1.890 ns | 0.036 ns | 4,736 (8.9%) | 4,788 (4.5%) | 47.5 (33.9%) | 0 | 0.350 / 0.238 W |

The utilization includes the self-test (ROMs, sequencer, compare logic) and the
VIO/debug hub, not only `core`. Board power was not measured.

Simulation: `evidence/sim7/` (8 cases with the trained case) and
`evidence/sim6/` (7 cases), each in iverilog 10.1 and XSim 2018.3 with base and
corrupt ROMs, pass with the same counts. All board traces equal the `core_tb.v`
trace byte for byte (27,440 and 24,010 lines), and `core_tb.v` itself reports
`PASS: course core_tb cases=8 checked_lanes=23808 mismatches=0 cycles=27440`.

### Problems found and fixed on the way to the board

- `evidence/b50/` (first Vivado build): **synthesis fails** with 10 errors in
  `hardware/rtl/memory/sram_32b_w2048.v` (Synth 8-6735 "net type must be
  explicitly specified for 'CLK' when default_nettype is none", Synth 8-2442,
  Synth 8-2158). Fixed by the patched SRAM copies described above.
- The slot-valid ROM was declared with one entry and read at a constant address;
  Vivado then ignored its `$readmemb` (Synth 8-2898 "invalid memory name"), which
  would have left `slot_ok` at 0 and no run could PASS. `run_build.py` caught this
  through its ROM-load check. `slots.mem` is now 8 x 1 bits, read with the
  requested case as address.
- `xsim.bat` is a cmd.exe batch file and split the `NCASES=7` plusarg at the `=`;
  `run_sim.py` now passes the plusargs through an option file.

### Earlier simulation records

- `evidence/sim3/` (2026-11-30, iverilog only, recorded as `alpha/ax7020/`): `AX_SIM_PASS`,
  `ok: true`. Base ROMs: 7 cases plus a repeat of case 0, each PASS with 2976
  checks, 3430 cycles and 0 mismatches. Corrupt ROMs: slot 0 fails with the
  predicted 2 mismatches, every other slot passes. Both board traces equal the
  `core_tb.v` trace (24010 lines).
- `evidence/sim2/` (2026-11-29, iverilog only, recorded as `alpha/baseline/`) and
  `evidence/sim1/` (2026-11-25, recorded as `alpha/alpha1_ax7020/`) list the old
  folder paths. Both pass in iverilog with the same numbers and trace. In `sim1`
  XSim fails on both ROM variants because of the SRAM model issue, so that summary
  reports `ok: false`. These three records predate the slot ROM change.
