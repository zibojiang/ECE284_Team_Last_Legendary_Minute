# Part 3: `scalable_core` (multi-core) on the AX7020

Design: Part 1 Step 6 option 6, "scalable design, multi-core for tiled layer
processing". `scalable_core` instantiates `NUM_CORES` unchanged copies of `core`
behind a tagged tile interface (allocate, tagged commands, release, tagged PMEM
responses). Sources, pinned and extracted per run with `git archive` (exact
repository bytes), not merged here:

| Item | Branch @ commit | Author |
|---|---|---|
| `hardware/rtl/scalable_core.v` (+ the unchanged core closure, vector helpers, Part 4 export) | `alpha-scalable-multicore` @ `3df6c1d2d747ccb54ef23be9a58b16e76e7f4ee3` | yiming-lu |
| `hardware/tb/scalable_core_tb.v` (newer, 501 lines), `hardware/tb/scalable_vectors.py`, validation records | `multicore-testbench` @ `0dd7d0ae9afbb2518b2aaa52862e56470b185d67` | wuwlwuwl |

The newer testbench is used because it is the one the design document and the
validation records describe. Its runner was not committed on either branch, so
`scripts/run_sim.py` reproduces it: with `NUM_CORES = 2` it passes all four
cases of the records (`random`, `edge`, `trained_plus_synthetic` with 3 tiles in
two waves; `part4_golden` with the real trained layer split over 2 cores), and the
regenerated expected outputs match the SHA-256 values in the branch's records.

## Method

The testbench applies one operation per clock edge directly to the wrapper
(allocate, reject, release, or one tagged command). That schedule does not depend
on the case data, so [scripts/mc_program.py](scripts/mc_program.py) models the
testbench task by task as a microcode program (one 58-bit word per edge, 7,545
words; the 2-tile case is the first wave). [rtl/mc_selftest.v](rtl/mc_selftest.v)
plays it back one word per clock, takes the data words, accumulation addresses
and expected results from per-case ROMs, and repeats every testbench check at the
same point: before an edge (allocation ready and round-robin core, rejected
allocation / stale command / release, command ready and status valid, release
ready, the allocated / busy / OFIFO masks, and in each of the 36 waits of 15
edges that the arrays are still busy, then drained) and after it (error_mask = 0,
`pmem_rsp_valid` exactly on read edges, the response tag, and the PMEM read data
against the golden words).

## Status: passes on the board with the board fix of `scalable_core.v` (2026-12-01)

The board runs use a board version of `scalable_core.v` (see the next two
sections): the teammate file at `3df6c1d` plus one scripted change that
registers the release-triggered core reset. The teammate branches are unchanged.

| Board run | Build | Core clock | ROMs | Result |
|---|---|---|---|---|
| `evidence/hw50/` | `f50` | 50 MHz | base | 5/5 runs PASS: `random`, `edge`, `trained_plus_synthetic` (3 tiles, 2 waves: 7,544 cycles, 6,984 commands, 1,500 tagged responses, 8,544 checked lanes) and `part4_golden` (real trained layer on 2 cores: 4,939 / 4,656 / 1,000 / 5,696), then `random` again; 0 mismatches, 0 protocol failures |
| `evidence/hw100/` | `f100` | 100 MHz | base | 5/5 runs PASS, same counts as at 50 MHz |
| `evidence/hwc50/` | `fc50` | 50 MHz | corrupt | Case 0 FAILs exactly as predicted (both runs): 1 mismatch, first_fail `8B1E8800` (PMEM read data, golden word 977 = raw tile 0 pixel 5, lane 3), first detected after 4,453 edges; the other three cases PASS |

The counts are those printed by the testbench's own PASS lines, and every board
run reads back the expected BUILD_ID (`C1000032` at 50 MHz).

Builds (Vivado 2018.3, post-route; utilization includes the self-test, ROMs and VIO):

| Build | Setup WNS | Hold WNS | Slice LUTs | Registers | BRAM tiles | DSPs | Vectorless power (total / dynamic) |
|---|---|---|---|---|---|---|---|
| `f50` | 7.261 ns | 0.036 ns | 8,416 (15.8%) | 7,539 (7.1%) | 112.5 (110 RAMB36 + 5 RAMB18, 80.4%) | 0 | 0.357 / 0.241 W |
| `f100` | 0.701 ns | 0.036 ns | 8,420 (15.8%) | 7,539 (7.1%) | 112.5 (80.4%) | 0 | 0.498 / 0.380 W |

At 100 MHz the worst setup path is in the self-test's event logic
(`e_code_reg`), not in `scalable_core`.

The two cores' scratchpads (one 32x2048 XMEM and two 128x2048 PMEM banks each),
the 4,272 x 256 golden ROM and the 8,192 x 58 microcode ROM take most of the
BRAM, so this design with 2 cores is close to the XC7Z020's limit.

Simulation `evidence/s2/` (iverilog 10.1 and XSim 2018.3, base and corrupt ROMs,
board RTL): PASS. For every case the board self-test's input trace equals the
testbench's trace byte for byte, each run reports the testbench's counts, and
the corrupt ROM (one bit of `raw.hex`, tile 0, pixel 5) fails exactly as
predicted: 1 mismatch, first detected after 4,453 edges. The same run also
executes the branch's testbench, unchanged, on the board RTL: all four cases
pass with traces identical to the original RTL's, so the fix is not observable
at the wrapper's ports in that testbench.

History: `evidence/s1/` is the same simulation on the original RTL (PASS), and
`evidence/b50/` the first build on the original RTL: timing met (setup WNS
3.979 ns) but **no bitstream, DRC LUTLP-1: a combinational loop of 20 LUTs**
(also Synth 8-295 "found timing loop"). With the fix, `f50` reports no loop
and no LUTLP-1.

## The combinational loop in `scalable_core.v` (3df6c1d)

```text
tile_release_ready (line 156) = ... && !array_busy[core] && !ofifo_valid[core] && !l0_ready[core] && ...
release_fire       (line 166) = tile_release_valid && tile_release_ready
core reset         (line 197) : core_reset_bus[core] = 1 when release_fire
corelet.v (main)  lines 72-75 : l0_ready = !reset && ...; ofifo_valid = !reset && ...;
                                 array in_valid uses enabled = !reset && ...
```

The release decision combinationally resets the core whose status it reads,
and that status is gated by the same reset. In simulation the loop settles to
the intended value. In hardware it is bistable when a release must be refused
because the core still holds L0 or OFIFO data (the testbench's `reject_release`
cases): "release fires" resets the core, which clears exactly the signals that
blocked the release, so that state is also self-consistent. The outcome is then
not defined by the RTL, so Vivado's default DRC stops the bitstream.

## The board fix

`mc_common.SCALABLE_FIX` applies three exact text replacements to the extracted
`scalable_core.v` (each original text must occur exactly once, so a changed
source stops the flow) and writes the board version to `work/<tag>/rtl_fix/`;
every summary records the original and patched SHA-256 under `rtl_fix`:

```diff
     reg read_pending_q;
+    reg [NUM_CORES-1:0] release_reset_q;   // with a comment that names the fix
 ...
         if (alloc_fire)
             core_reset_bus[alloc_index] = 1'b1;
-        if (release_fire)
-            core_reset_bus[release_owner_index] = 1'b1;
+        core_reset_bus = core_reset_bus | release_reset_q;
 ...
             read_core_q <= {CORE_ID_W{1'b0}};
+            release_reset_q <= {NUM_CORES{1'b0}};
         end else begin
             read_pending_q <= pmem_read_fire;
+            release_reset_q <= {NUM_CORES{1'b0}};
+            if (release_fire)
+                release_reset_q[release_owner_index] <= 1'b1;
```

The released core is reset one cycle after its release edge instead of during
it. Nothing else changes: a released core accepts no commands, a release
already requires its array, L0 and OFIFO to be empty, and every allocation still
resets its core combinationally in the allocation cycle (that path has no loop,
because `tile_alloc_ready` reads only the owner table). The same change, or
another way to decide the release from status that is not gated by the
release's own reset, should go into the teammate branch; this folder does not
change it.

## Files

| Path | Role |
|---|---|
| `scripts/mc_program.py` | Testbench schedule as microcode; expected counts and compare cycles |
| `scripts/mc_common.py` | Pinned commits, source extraction, expected values and checks |
| `scripts/gen_mem.py` | Fixtures (via the branch's `scalable_vectors.py`), ROM images, corrupt variant |
| `rtl/mc_selftest.v` | Microcode player, ROMs, `scalable_core`, checks and counters |
| `fpga/mc_board_top.v` | MMCM, keys, LEDs, VIO |
| `sim/tb_mc_selftest.v`, `sim/mc_tb_trace.v` | Self-test simulation and testbench trace recorder |
| `scripts/run_sim.py`, `scripts/run_build.py`, `scripts/build.tcl` | Simulation and Vivado build |
| `scripts/run_hw.py`, `scripts/hw_run.tcl` | JTAG programming and VIO readback |
| `scripts/mc_common.py` (`SCALABLE_FIX`, `board_rtl`) | Board RTL: SRAM `wire` patch and the `scalable_core.v` loop fix |

## Run (repository root, Windows; fetch both branches first)

```powershell
python -B alpha/ax7020/multicore/scripts/run_sim.py --tag <tag>
python -B alpha/ax7020/multicore/scripts/run_build.py --clk-div 20 --variant base --tag <tag>
python -B alpha/ax7020/multicore/scripts/run_hw.py --build-tag <build tag> --tag <tag>
```

`--clk-div 10` builds 100 MHz; `--variant corrupt` flips one bit of `raw.hex`
(tile 0, pixel 5, lane 3) of case 0.
