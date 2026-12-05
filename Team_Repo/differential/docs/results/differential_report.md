# Differential Video-Frame Processing: Results and Analysis

Recorded: 2026-11-26, America/Los_Angeles, branch `part2-differential`.

**Result: PASS.**

- The hardware `Y0` matches the expected `Y0` exactly: 2,048 of 2,048
  integers, byte-identical files.
- The hardware `Y1..Y3` match their expected reconstructed files exactly. For
  the course frames they also equal the full 8-bit reference `W x Xi` with
  zero error, because no delta saturates.
- The pass reduction is demonstrated in simulation: 8 passes become 5, and
  118,896 schedule cycles become 75,402 (36.6% fewer).

The design is described in the [differential guide](../design/differential.md).

## Inputs

| Input | Source |
| --- | --- |
| Frames `X0..X3` | [differential_input_batch/](../../differential_input_batch/): four files of 2,048 unsigned 8-bit integers, shape `[8,16,16]`, channel-first |
| Weights `W` | [weight.txt](../../artifacts/vectors/part4_trained_validation_0000/weight.txt) of the Part 1 export: `features.27`, `[8,8,3,3]`, signed 4-bit in `[-7,7]`; its hash is checked against the export manifest |
| Deltas | `clamp(Xi - X0, -8, 7)`, generated on the host by [prepare_differential_vectors.py](../../hardware/tb/prepare_differential_vectors.py) |

A second, synthetic case (`saturating`) uses seeded random frames and weights
whose deltas reach and exceed the 4-bit range.

## What the Hardware Was Checked Against

Every comparison uses values read back from psum SRAM through the public port.

| Stored result | Expected file | Provided case |
| --- | --- | --- |
| `W x X0_high`, `W x X0_low` | `h0.txt`, `l0.txt` | 4,096 values match |
| `W x dX1..dX3` | `d1.txt..d3.txt` | 6,144 values match |
| `Y0` (Y0 bank) | `y0.txt` | 2,048 values match |
| `Y1..Y3` | `y1_reconstructed.txt..y3_reconstructed.txt` | 6,144 values match |
| Conventional `Y0..Y3` | `y0_reference.txt..y3_reference.txt` | 8,192 values match |

The testbench also re-reads `W x X0_high` after `Y0` is stored at the same
addresses of the other bank, and re-reads `Y0` after the three
reconstructions, to show the two banks do not disturb each other. In total it
checks 22,528 lanes per case for the differential method and 26,624 for the
conventional one, with zero mismatches in both cases.

## Passes and Cycles

Measured per batch of four frames by the testbench's own counters; identical
for both cases. Schedule cycles exclude the testbench's readback checks.

| Count | Conventional | Differential | Change |
| --- | --- | --- | --- |
| Passes | 8 | 5 | -37.5% |
| Tokens executed | 18,432 | 11,520 | -37.5% |
| Weight loads | 36 | 9 | -75% |
| **Schedule cycles** | **118,896** | **75,402** | **-36.6%** |
| - L1 loading | 2,698 | 1,720 | |
| - Weight loads, L0 loading, execution | 43,920 | 26,964 | |
| - Kernel accumulation in the SFU | 68,160 | 42,600 | |
| - Shift-and-add / reconstruction | 4,104 | 4,104 | |
| - Reset and idle | 14 | 14 | |
| XMEM words written by the host | 2,664 | 1,692 | -36.5% |
| XMEM reads into L0 | 18,720 | 11,592 | |
| Psum SRAM writes | 19,456 | 12,544 | |
| Psum SRAM reads | 18,432 | 12,288 | |

One pass of one kernel position costs 592 cycles in the array and one pass
costs 8,520 cycles of kernel accumulation over its nine kernel positions; a
weight load costs 36 cycles.

## Accuracy

Error of the hardware `Yi` against the reference `W x Xi` computed with the
full 8-bit `Xi`, 2,048 values per frame.

**Course frames (`provided`)**

| Frame | Delta range | Saturated deltas | Max error | MSE | SQNR |
| --- | --- | --- | --- | --- | --- |
| `Y0` | - | - | 0 | 0 | infinite |
| `Y1` | -7 .. 7 | 0 / 2,048 (0.00%) | 0 | 0 | infinite |
| `Y2` | -7 .. 7 | 0 / 2,048 (0.00%) | 0 | 0 | infinite |
| `Y3` | -7 .. 7 | 0 / 2,048 (0.00%) | 0 | 0 | infinite |

**Synthetic frames (`saturating`)**

| Frame | Delta range | Saturated deltas | Max error | MSE | SQNR |
| --- | --- | --- | --- | --- | --- |
| `Y0` | - | - | 0 | 0 | infinite |
| `Y1` | -8 .. 7 | 0 / 2,048 (0.00%) | 0 | 0 | infinite |
| `Y2` | -20 .. 20 | 1,223 / 2,048 (59.72%) | 772 | 42,478.27 | 27.18 dB |
| `Y3` | -255 .. 255 | 1,925 / 2,048 (93.99%) | 12,290 | 11,618,055.96 | 2.59 dB |

SQNR is `10*log10(sum(ref^2) / sum(err^2))`. In every row the hardware equals
the Python reconstruction exactly; the error in the last two rows is the
error of the method, caused by clamping, not of the hardware.

## Cost Accounting

| Item | Cost |
| --- | --- |
| Delta generation | On the host: 6,144 subtract-and-clamp operations per batch. No hardware cycles; the L1 loading of the three delta planes is included above. |
| Activation storage | Five 324-word planes plus 72 weight words: 1,692 of 2,048 XMEM words. |
| Psum storage | Working bank fully used (eight 256-word regions) plus a dedicated Y0 bank of the same shape, of which 256 words are used. |
| Accumulator width | Worst case `72 * 7 * 255 = 128,520` needs 18 signed bits; 32 are available. Largest value observed: 10,826. |
| Reconstruction | Three SFU additions of 256 vectors each, 3,078 cycles. The conventional method spends the same on three more shift-and-adds. |
| RTL | Three new corelet inputs, one mode bit per PE, and two 256-bit selects in the SFU. An open-source generic synthesis (Yosys, not Quartus) reports 63 more flip-flops and about 9% more generic gates than the corelet on `main`. |

## Inference

- The saving follows the pass count almost exactly (36.6% of cycles for 37.5%
  of passes), because array work and kernel accumulation both scale with the
  number of planes. What remains fixed is the combine step: a differential
  frame trades a shift-and-add for an addition of the same cost.
- For this batch the differential result is not an approximation: all deltas
  lie in `[-7, 7]`, so `Yi` is bit-exact. Accuracy depends only on how much of
  the frame-to-frame change fits in 4 bits. The synthetic case shows the
  failure mode: once most deltas clamp, the error grows quickly, and a frame
  unrelated to `X0` is unusable.
- Keeping the weights loaded makes the kernel position the outer loop, which
  moves kernel accumulation into a read-add-write on the psum SRAM. That
  accumulation is the largest share of the cycles (57%) in both methods; it is
  the first place to optimize, for example with a second SRAM port.
- Frames must be available together, since every kernel position visits all
  five planes. A streaming system would process frame by frame and reload
  weights instead.

## Evidence and Reproduction

Evidence: [full results](part3_part4_validation.json) (section
`differential`), simulation logs
([differential](differential/simulation_differential.log),
[conventional](differential/simulation_conventional.log)), hardware outputs
for the course frames
([Y0](differential/provided_y0_actual.txt),
[Y1](differential/provided_y1_actual.txt),
[Y2](differential/provided_y2_actual.txt),
[Y3](differential/provided_y3_actual.txt)), and the
[vector manifest](differential/vector_manifest.json) with file hashes and
golden statistics. SHA256 of the hardware `Y0`, equal to the expected file:

```text
99c1b9bc0076e3b46a6b297e54aa58b432c585c33598d5f7c95ce7748af11101
```

From the repository root:

```bash
python3 hardware/tb/run_sim.py --part4 --differential
```

The complete regression passes 22 steps with zero compiler warnings (23 with
`--vcd`). The Part 1 results on this branch equal those on `main`: 3,430
cycles and 2,976 lane checks on the trained case, and all 128 raw and 128
final integers match.

This establishes the behaviour for the documented frames, weights, and
synthetic case in RTL simulation. It does not include a Quartus run of the
extended corelet, and the course's error tolerance for `Yi` was not yet
announced.
