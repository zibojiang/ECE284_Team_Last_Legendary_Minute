# Alpha3 · Part2 core on the ALINX AX7020 board (PL self-test)

The unmodified Part2 `core` (corelet + HW7 SRAM models, filelist
[Part2_RTL/filelists/core.f](../../../Part2_RTL/filelists/core.f)) runs on the
AX7020 (XC7Z020-2CLG400I). A hardware sequencer replays the Part3 template TB
([core_tb.v](../../../Part3_Verification/core_tb.v)) one TB step per clock, and ROMs built
from the Part4 vectors supply the stimulus and golden data. Compare logic counts
the same checks as the TB. LEDs show PASS/FAIL/DONE, and VIO over JTAG reports
the counts. Only PL is used. The board is programmed over JTAG (volatile); flash,
eMMC and SD are never written.

Full report (Chinese, every command and result):
[docs/part6/alpha3/ALPHA3_REPORT.md](ALPHA3_REPORT.md)

## Result: 32-bit psums (current source, measured on the board 2026-12-22)

| Build | Core clock | Setup / hold WNS | Sample 0/1/2, check_intermediate=1 | Sample 0/1/2, check_intermediate=0 |
|---|---|---|---|---|
| base | 50 MHz | 8.849 / 0.049 ns | PASS ×3, 420 checks, 0 mismatches, 9681 cycles | PASS ×3, 64 checks, 0 mismatches, 8385 cycles |
| base | 100 MHz | 1.461 / 0.036 ns | PASS ×3, 420 checks, 0 mismatches, 9681 cycles | PASS ×3, 64 checks, 0 mismatches, 8385 cycles |
| corrupt golden | 50 MHz | 8.849 / 0.049 ns | s0 **FAIL** (5 mismatches), s1/s2 PASS | s0 **FAIL** (4 mismatches), s1/s2 PASS |
| corrupt golden | 100 MHz | not built | not run | not run |

The cycle counts equal Part3 `CORE_TB_CYCLES total` (9681 with `+check_intermediate`,
8385 without). The check counts equal `CORE_TB_PASS checks` (420/64). The corrupt
build flips one bit in `fin` (sample 0, onij 5, used by 4 checks) and one in `kij`
(sample 0, address 100, used by 1 check). The board reports exactly those counts,
and the first failure is at raw index 100 or final index 5.

Post-route resources and power, including the self-test:

| | 50 MHz | 100 MHz |
|---|---|---|
| LUT | 4599 (8.6 %) | 4670 (8.8 %) |
| FF | 4345 (4.1 %) | 4420 (4.2 %) |
| BRAM tiles | 30.5 (26 RAMB36 + 9 RAMB18, 21.8 %) | 26.5 (26 RAMB36 + 1 RAMB18, 18.9 %) |
| DSP | 0 | 0 |
| `u_core` in the hierarchical report | 3146 LUT, 2183 FF, 18 RAMB36 | 3141 LUT, 2183 FF, 18 RAMB36 |
| `report_power`, vectorless estimate | 0.263 W total, 0.153 W dynamic | 0.295 W total, 0.185 W dynamic |

The psum SRAM has 8 banks instead of 4, which adds 8 RAMB36 to the core; the rest of the
BRAM growth is in the self-test ROMs.

Vivado optimised the self-test comparators into the core's hierarchy: the 100 MHz timing
report names their cells `u_core/u_corelet/first_fail…`, and only 36 LUTs remain in the
self-test shell. The `u_core` LUT figures therefore include the comparators, and so do the
2607 LUT of the 16-bit build below. The worst setup path at 100 MHz is one of these
comparisons, from the `kij` check ROM to `first_fail`; it starts and ends in the self-test.

The routed DRC reports no errors and 8 warnings, from the same three rules as the 16-bit
build: REQP-1839 ×6 (the asynchronous-reset/BRAM-enable warning on the `kij` ROM, ×4 at
16 bits), RTSTAT-10 and ZPS7-1. Board power was not measured (TBD).

Evidence: builds [p32b50](../../../Part4_FPGA/ax7020/evidence/p32b50/summary.json),
[p32b100](../../../Part4_FPGA/ax7020/evidence/p32b100/summary.json) and
[p32c50](../../../Part4_FPGA/ax7020/evidence/p32c50/summary.json) (corrupt); board runs
[p32hw50](../../../Part4_FPGA/ax7020/evidence/p32hw50/summary.json),
[p32hw100](../../../Part4_FPGA/ax7020/evidence/p32hw100/summary.json) and
[p32hwc50](../../../Part4_FPGA/ax7020/evidence/p32hwc50/summary.json) (corrupt); simulation
[p32sim](../../../Part4_FPGA/ax7020/evidence/p32sim/summary.json).

## GUI board check (2026-11-08, 16-bit psums)

After the RTL naming cleanup, the user rebuilt the baseline in Vivado 2018.3
and supplied [two AX7020 VIO screenshots](../../../Part4_FPGA/ax7020/evidence/gui-20261108-base50/summary.md).
At 50 MHz, sample 0 and sample 1 with intermediate checking enabled each show
PASS, 420 checks, 9681 cycles and zero mismatches/watchdog events. These are
user-provided GUI observations, not an automated `run_hw.py` capture; this check does
not cover sample 2, intermediate-off, 100 MHz or the corrupt golden.
The archived implementation reports show WNS/WHS 10.513/0.043 ns and successful
bitstream generation with six ordinary DRC warnings, including the unresolved
asynchronous-reset/BRAM-enable warning. See the linked summary for the original
screenshots, reports, artifact hashes and evidence limits. The historical results
below remain unchanged.

## Earlier result: 16-bit psums (measured on the board, 2026-11-04)

These numbers belong to the source before `psum_bw` changed from 16 to 32 on 2026-12-21.
Check counts, cycles and failure positions are the same as in the 32-bit runs.

| Build | Core clock | Setup / hold WNS | Sample 0/1/2, check_intermediate=1 | Sample 0/1/2, check_intermediate=0 |
|---|---|---|---|---|
| base | 50 MHz | 10.513 / 0.043 ns | PASS ×3, 420 checks, 0 mismatches, 9681 cycles | PASS ×3, 64 checks, 0 mismatches, 8385 cycles |
| base | 100 MHz | 1.468 / 0.036 ns | PASS ×3, 420 checks, 0 mismatches, 9681 cycles | PASS ×3, 64 checks, 0 mismatches, 8385 cycles |
| corrupt golden | 50 MHz | 10.513 / 0.043 ns | s0 **FAIL** (5 mismatches), s1/s2 PASS | s0 **FAIL** (4 mismatches), s1/s2 PASS |
| corrupt golden | 100 MHz | 1.468 / 0.036 ns | s0 **FAIL** (5 mismatches), s1/s2 PASS | s0 **FAIL** (4 mismatches), s1/s2 PASS |

Resources (100 MHz, post-route): 4053 LUT (7.6 %), 4213 FF (4.0 %), 16.5 BRAM
tiles (14 RAMB36 + 5 RAMB18, 11.8 %), 0 DSP. Of these, the core uses 2607 LUT,
2053 FF and 10 RAMB36, and VIO + dbg_hub use about 1080 LUT. The
`report_power` vectorless estimate is 0.278 W total (0.169 W dynamic) at 100 MHz
and 0.247 W at 50 MHz. Board power was not measured (TBD).

## Team designs on the same board (2026-11-30 and 2026-12-01)

The same harness (a sequencer that replays the testbench, ROMs, compare logic and VIO) was
ported to the team repository and run for the team's designs. Their RTL differs from the Part2
core above. Sources, scripts and evidence are in the
[team snapshot](../../../archive/Team_Repo/onboard/alpha/ax7020/README.md).

| Design | Result on the AX7020 | Setup WNS at 50 / 100 MHz |
|---|---|---|
| Team baseline core (weight-stationary) | PASS at 50 and 100 MHz: 7 generated cases and the real trained VGG16 layer, 2976 checks and 3430 cycles each, 0 mismatches | 8.657 / 1.716 ns |
| [Output-stationary core](../alpha4/README.md) | PASS at 50 and 100 MHz in both schedules: 7 generated cases and the real trained layer | 8.629 / 1.670 ns |
| [2-core scalable design](../alpha5/README.md) | PASS at 50 and 100 MHz: all 4 testbench cases, including the real trained layer split over 2 cores | 7.261 / 0.701 ns |

In every build the corrupt-ROM control fails exactly as predicted. The differential design is
course Part 2 and was not run on the board.

## Board facts used (ALINX user manual V2.2 and tutorial XDCs)

| Item | Value |
|---|---|
| Part | XC7Z020-2CLG400I → Vivado `xc7z020clg400-2` |
| PL clock | 50 MHz oscillator on U18 (PL_GCLK, MRCC), LVCMOS33 |
| PL LEDs | LED1..4 = M14, M15, K16, J16 (BANK35), lit at logic 0, LVCMOS33 |
| PL keys | KEY1..4 = N15, N16, T17, R17, active low, LVCMOS33 |
| UART | CP2102 on PS MIO48/49 (UART1); not used by Alpha3 Step A |
| Boot mode | jumper J13 (left = SD, middle = QSPI, right = JTAG); PL-only JTAG programming works in any mode |
| JTAG | on-board Digilent cable, serial 210512180081 (devices `arm_dap_0`, `xc7z020_1`) |

## Pin and VIO map

| Pin / probe | Function |
|---|---|
| KEY1 (N15) | reset (also held until the MMCM locks) |
| KEY2 (N16) | re-run with the current VIO sample/mode |
| LED1 (M14) | PASS |
| LED2 (M15) | FAIL |
| LED3 (K16) | DONE |
| LED4 (J16) | heartbeat (shows the clock is running) |
| VIO in 0..7 | status {sample, inter, busy, done, fail, pass}, mismatches, checks, cycles, watchdog, runs, first_fail, BUILD_ID |
| VIO out 0..2 | start (rising edge), sample_sel (0..2), check_intermediate (initially 1) |

After configuration, one run starts automatically on sample 0 with
check_intermediate. A good board therefore shows LED1 + LED3 on and LED4 blinking.

## Reproduce (repository root, Windows)

```powershell
$py = 'F:\Anaconda\python.exe'
# 1. simulation first (iverilog + XSim, base and corrupt ROM images, 7 runs each)
& $py -B Part4_FPGA/ax7020/scripts/run_sim.py --tag my-sim
# 2. bitstreams (Vivado 2018.3 batch, ~5 min each); --clk-div 20 = 50 MHz, 10 = 100 MHz
& $py -B Part4_FPGA/ax7020/scripts/run_build.py --clk-div 10 --variant base --tag my-b100
& $py -B Part4_FPGA/ax7020/scripts/run_build.py --clk-div 10 --variant corrupt --tag my-c100
# 3. program over JTAG and read every sample/mode through VIO
& $py -B Part4_FPGA/ax7020/scripts/run_hw.py --build-tag my-b100 --tag my-hw100
& $py -B Part4_FPGA/ax7020/scripts/run_hw.py --build-tag my-c100 --tag my-hwc100
```

Each script ends with `A3_SIM_PASS`, `A3_BUILD_OK` or `A3_HW_OK`, or else lists
its errors, and exits non-zero on any unexpected result. Expected `run_hw.py`
lines for a base build:

```text
run=1 sample=0 inter=1 done=1 busy=0 pass=1 fail=0 mismatches=0 checks=420 cycles=9681 watchdog=0 first_fail=00000000 build_id=A3000064
...
run=7 sample=2 inter=0 done=1 busy=0 pass=1 fail=0 mismatches=0 checks=64 cycles=8385 watchdog=0 first_fail=00000000 build_id=A3000064
A3_HW_OK tag=my-hw100
```

Logs, reports and `summary.json` (source and bitstream SHA-256) go to
`evidence/<tag>/`. Bitstreams, checkpoints and ROM images stay in the git-ignored
`work/<tag>/`. Use a new tag for every run: the scripts can overwrite the committed
evidence of an existing tag such as `sim-final` or `p32sim`.

Constraints:
- Build tags must stay short. Vivado 2018.3 fails `dbg_hub` generation when
  its temp path exceeds 146 characters, and `run_build.py` refuses work paths
  longer than 112 characters.
- All build paths must be ASCII without spaces (Vivado 2018.3).

## Files

| Path | Role |
|---|---|
| [rtl/a3_seq.v](../../../Part4_FPGA/ax7020/rtl/a3_seq.v) | TB step sequencer; all stages, OFIFO wait with the TB's 200-cycle watchdog, check requests |
| [rtl/a3_selftest.v](../../../Part4_FPGA/ax7020/rtl/a3_selftest.v) | ROMs, TB `*_q` register stage, `core`, compare and counters |
| [rtl/a3_reset_sync.v](../../../Part4_FPGA/ax7020/rtl/a3_reset_sync.v) | asynchronous-assert / synchronous-release reset |
| [fpga/a3_board_top.v](../../../Part4_FPGA/ax7020/fpga/a3_board_top.v) | MMCM, keys, LEDs, VIO |
| [constraints/ax7020_a3.xdc](../../../Part4_FPGA/ax7020/constraints/ax7020_a3.xdc) | pins copied from ALINX `led.xdc` / `key.xdc` |
| [sim/tb_a3_selftest.v](../../../Part4_FPGA/ax7020/sim/tb_a3_selftest.v) | board self-test simulation |
| [scripts/](../../../Part4_FPGA/ax7020/scripts/) | `gen_mem.py`, `run_sim.py`, `run_build.py` + `build.tcl`, `run_hw.py` + `hw_run.tcl`, `a3_common.py` |

## Design notes

- **No FPGA SRAM wrapper.** Vivado infers each unchanged `sram_32b_w2048` as a
  2K×32 dual-port RAMB36 pair. Port A writes (READ_FIRST); port B carries the
  registered read address. Vivado's INFO about read/write address collisions is
  harmless here: every consumer of `Q` (L0 capture, SFU `acc`) uses the read
  issued by the immediately preceding instruction, and the on-board PASS
  confirms this.
- **Equivalence with core_tb.v.** A step's TB-level signals are combinational
  from the sequencer state; in the OFIFO wait step they also depend on
  `ofifo_valid`, like the TB's negedge loop. They are then registered like the
  TB's `*_q` block, and `reset` drives the core directly. The TB's sticky
  don't-care fields are driven 0 instead: `A_pmem` while `CEN_pmem=1`, `A_xmem`
  while neither reading nor `l0_wr`, and `D_xmem` while not writing.
- **Check timing.** Each check compares `sfp_out` in the cycle where the TB
  compares it, against a golden word read one cycle earlier. The board
  implements only the TB's `expected_final=relu` mode; `gen_mem.py` rejects a
  pre-ReLU `psum.txt`.
- **Switching the RTL.** Use `--core-filelist <path.f>` (default
  `Part2_RTL/filelists/core.f`) on `run_sim.py` and `run_build.py` to switch to
  the Alpha2 pipelined array once that branch is merged. The filelist must
  provide a module `core` with the same ports. If the cycle schedule changes,
  update `EXPECT_CYCLES` in `a3_common.py` to the new `CORE_TB_CYCLES` values.

## Not done

Step B (PS7 + AXI-Lite + BRAM access + bare-metal app over UART) was not
started; see "下一步" in the report.
