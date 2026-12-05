# Part 3 and Part 4 Simulation Report (Output Stationary)

Recorded: 2026-11-26, America/Los_Angeles, branch `output_stationary`.

**Result: PASS.** The course-template testbench drove the output-stationary
core through its stages using the selected Part 1 model, in two schedules. In
both, all 128 final integer outputs read back from psum SRAM exactly match the
expected `psum.txt`: zero mismatches and maximum absolute integer error zero.
The files are also byte-identical. The weight-stationary result on `main` used
the same model, sample, and expected files.

## Model and Test Data

The checkpoint is `artifacts/runs/qat_w4a4/best.pt`, selected at epoch 200 with
92.10% validation accuracy. Its recorded official test accuracy is 91.57%
(9,157/10,000); this simulation did not retrain or remeasure classification.
The [evaluation record](part4/model_evaluation.json) and export refer to the
same checkpoint SHA256:

```text
306e9d952b36503f23810e0760e843706d177d87db22bfab8d66bf78e5834367
```

The sample is CIFAR-10 validation index 0, label 3. The hardware target is
`features.27`: input `[1,8,4,4]`, weights `[8,8,3,3]`, stride 1, padding 1, no
bias, and no following BatchNorm. Activations are unsigned 4-bit, weights
signed 4-bit, and hardware partial sums signed 32-bit.

The existing export contains [input.txt](../../artifacts/vectors/part4_trained_validation_0000/input.txt)
(128 integers), [weight.txt](../../artifacts/vectors/part4_trained_validation_0000/weight.txt)
(576 integers), and [psum.txt](../../artifacts/vectors/part4_trained_validation_0000/psum.txt)
(128 post-ReLU integers). The [export manifest](../../artifacts/vectors/part4_trained_validation_0000/manifest.json)
records the shapes, scales, hashes, and CPU float32 recovery error
`2.394651303916362e-7 < 1e-5`. The export was not regenerated for this run;
the conversion bridge verified its hashes against the checkpoint. The
floating-point recovery check is separate from the zero-error integer RTL
comparison.

## Course Template and Stages

[hardware/tb/core_tb.v](../../hardware/tb/core_tb.v) completes the supplied
[course template](../../references/ece284fa25/project/core_tb.v), retaining its
34-bit instruction layout, registered controls, manual clock, weight base
address 1024, per-kernel loop, binary file names/header handling, and
address-file accumulation schedule. The original reference file is unchanged.
For this dataflow, weights use the template's IFIFO bits `[5:4]`, activation
words are laid out per pixel tile and token, and a `psum_shift` sideband
unloads the array. The design is described in the
[RTL/interface guide](../design/part2_rtl.md).

| Required stage | In-place schedule (default) | Tap-wise schedule (`+TAPWISE`) |
| --- | --- | --- |
| 1. L1 loading | Testbench writes 144 activation words (two pixel tiles) and 72 weight words (nine kernel positions) through core SRAM ports. | Same |
| 2. Kernel loading | SRAM -> IFIFO, eight weight words per kernel position. Weights move through the array; no PE register holds them. | Same |
| 3. L0 activation loading | SRAM -> L0, eight activation words per kernel position, read latency respected. | Same |
| 4. PE execution | Eight tokens per kernel position pop L0 and IFIFO together; the PEs accumulate all 72 tokens of a tile. | Eight tokens, then unload |
| 5. OFIFO -> psum SRAM | Once per tile: eight shifts, store and read back 16 vectors; check 128 signed values against the accumulated result. | Once per tile and kernel position: store and read back 144 vectors; check 1,152 signed values against the kernel partial sums. |
| 6. SFU accumulation/writeback | Not executed: the sum is already complete in the PEs. | Gather nine addresses per output pixel, compare the SFU sum, store it, and compare SRAM readback. |
| 7. ReLU/writeback | Read each completed sum, apply SFU ReLU, write it back, and compare final SRAM contents. | Same |

The conversion bridge verifies the checkpoint/evaluation/export hashes, checks
all eight export-artifact hashes, and independently recomputes integer
convolution using scalar Python before creating course-format files. It also
checks all 1,152 exported kernel partials. The testbench never reads internal
DUT memories hierarchically. Its actual-output text files are created from
public SRAM readback and unpacked into the original NCHW order.

## Measured Results

| Check | Observed result |
| --- | --- |
| Icarus compilation | Verilog-2005, `-Wall`, zero warnings |
| Complete regression | All 26 generation/compile/simulation steps passed |
| Real model, in-place | 256 lane checks, zero mismatches, 1,056 cycles (96 of them readback checks) |
| Real model, tap-wise | 1,536 lane checks, zero mismatches, 2,320 cycles (528 of them readback checks) |
| Raw accumulation, both schedules | 128/128 integers match, maximum error 0 |
| Final ReLU output, both schedules | 128/128 integers match, maximum error 0 |
| Actual vs expected final file | Byte-identical; SHA256 `68ba95d8a3d758a7eaed0f85230e0e3728cbeccebe97ae68c94fbfe378165c5d` |
| Seven generated cases, in-place | 1,792 lane checks, zero mismatches |
| Seven generated cases, tap-wise | 10,752 lane checks, zero mismatches |
| Output-stationary array unit test | 8x8, 3x5, 1x1: 295 tokens and eight unloads each, timing and `busy` checked |
| Control-rule test | 492 checks; 11 malformed cycles refused with nothing consumed |
| Buffers and SFU | 11,668 checks, including IFIFO |
| Supplemental regression | Weight-stationary array tests and the command-interface test still pass |

The final-output SHA256 equals the one recorded for the weight-stationary
core on `main`.

Schedule activity per image, counted by the testbench from the controls that
reach the core:

| Count | In-place | Tap-wise |
| --- | --- | --- |
| Tokens launched | 144 | 144 |
| `psum_shift` cycles | 16 | 144 |
| XMEM words written by the host | 216 | 216 |
| XMEM reads into L0/IFIFO | 288 | 288 |
| Psum SRAM writes | 32 | 176 |
| Cycles excluding readback checks | 960 | 1,792 |

The [RTL/interface guide](../design/part2_rtl.md#comparison-with-the-weight-stationary-core)
compares these with the weight-stationary core.

Evidence: [full results](part3_part4_validation.json),
trained-case logs ([in-place](part4/simulation.log),
[tap-wise](part4/simulation_tap_wise.log)),
actual raw output ([in-place](part4/actual_raw.txt),
[tap-wise](part4/actual_raw_tap_wise.txt)),
actual final output ([in-place](part4/actual_psum.txt),
[tap-wise](part4/actual_psum_tap_wise.txt)), and the
[conversion/provenance manifest](part4/trained_vector_manifest.json).

## Reproduce

From the repository root:

```bash
python3 hardware/tb/run_sim.py --part4 --vcd
gtkwave artifacts/sim/part4/part4_core_tb.vcd
```

The last command is optional waveform inspection of the in-place schedule;
`part4_core_tb_tap_wise.vcd` holds the tap-wise one. The VS Code task
**Verify Parts 3 and 4** runs the same command. To regenerate the layer export
first, use the `software.export.export_layer` command in the
[RTL/interface guide](../design/part2_rtl.md#run-and-inspect). A fresh clone
also needs the selected checkpoint and CIFAR-10 data locally; these large
files remain outside Git.

This establishes Part 3's staged execution and Part 4's exact output agreement
for the documented real target-layer sample on the output-stationary core. It
does not claim whole-network hardware execution, exhaustive real-image
coverage, or Quartus/FPGA results for this corelet.
