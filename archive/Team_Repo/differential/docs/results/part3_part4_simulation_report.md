# Part 3 and Part 4 Simulation Report

Recorded: 2026-11-01, America/Los_Angeles. Re-run on 2026-11-26 on branch
`part2-differential` with the differential-input RTL extensions: outputs,
hashes, and cycle counts are identical; the step and unit-check counts below
are from that run.

**Result: PASS.** The completed course-template testbench executed all seven
required stages using the selected Part 1 model. All 128 final integer outputs
read back from psum SRAM exactly match the expected `psum.txt`: zero mismatches
and maximum absolute integer error zero. The two files are also byte-identical.

## Model and Test Data

The checkpoint is `artifacts/runs/qat_w4a4/best.pt`, selected at epoch 200 with
92.10% validation accuracy. Its recorded official test accuracy is 91.57%
(9,157/10,000); this simulation did not retrain or remeasure classification.
The [evaluation record](part4/model_evaluation.json) and export refer to the
same checkpoint SHA256:

```text
306e9d952b36503f23810e0760e843706d177d87db22bfab8d66bf78e5834367
```

The model was freshly replayed on CPU using the user's conda environment
`my_torch_env`. The sample is CIFAR-10 validation index 0, label 3. The hardware
target is `features.27`: input `[1,8,4,4]`, weights `[8,8,3,3]`, stride 1,
padding 1, no bias, and no following BatchNorm. Activations are unsigned 4-bit,
weights signed 4-bit, and hardware partial sums signed 32-bit.

The fresh export contains [input.txt](../../artifacts/vectors/part4_trained_validation_0000/input.txt)
(128 integers), [weight.txt](../../artifacts/vectors/part4_trained_validation_0000/weight.txt)
(576 integers), and [psum.txt](../../artifacts/vectors/part4_trained_validation_0000/psum.txt)
(128 post-ReLU integers). The [export manifest](../../artifacts/vectors/part4_trained_validation_0000/manifest.json)
records the shapes, scales, hashes, and CPU float32 recovery error
`2.394651303916362e-7 < 1e-5`. This floating-point recovery check is separate
from the zero-error integer RTL comparison.

## Course Template and Required Stages

[hardware/tb/core_tb.v](../../hardware/tb/core_tb.v) completes the supplied
[course template](../../references/ece284fa25/project/core_tb.v), retaining its
34-bit instruction layout, registered controls, manual clock, 36-position
padded activation tile, weight base address 1024, nine kernel iterations,
binary file names/header handling, and address-file accumulation schedule.
The original reference file is unchanged. Explicit SFU/writeback sidebands,
32-bit psums, readback checks, and final output capture complete the missing
requirements. The old command-based test remains supplemental only.

| Required stage | Executed behavior and evidence |
| --- | --- |
| 1. L1 loading | Testbench writes the 6x6 padded activation tile and each kernel's weights through core SRAM ports. |
| 2. PE kernel loading | SRAM -> L0 -> west input; eight column loads populate the 8x8 PE registers. |
| 3. L0 activation loading | Stream all 36 activation words from SRAM into L0 with read latency respected. |
| 4. PE execution | Execute the padded tile once for each of nine kernel positions and drain the pipeline. |
| 5. OFIFO -> psum SRAM | Store and read back 324 vectors; check all 2,592 signed channel values. |
| 6. SFU accumulation/writeback | Gather nine shifted addresses per output pixel, compare the SFU sum, store it, and compare SRAM readback. |
| 7. ReLU/writeback | Read each completed sum, apply SFU ReLU, write it back, and compare final SRAM contents. |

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
| Complete regression | All 18 generation/compile/simulation steps passed (22 with `--differential`) |
| Real-model stage comparisons | 2,976 lane checks, zero mismatches |
| Raw accumulation | 128/128 integers match, maximum error 0 |
| Final ReLU output | 128/128 integers match, maximum error 0 |
| Actual vs expected final file | Byte-identical; SHA256 `68ba95d8a3d758a7eaed0f85230e0e3728cbeccebe97ae68c94fbfe378165c5d` |
| Template-controller execution | 3,430 cycles, including loading, resets, waits, and readback checks |
| Seven generated course cases | 20,832 lane checks, zero mismatches |
| Supplemental regression | Previous command-interface tests, 8x8/3x5/1x1 array tests (now with signed tokens), and 10,626 FIFO/SFU checks passed |

Evidence: [full results](part3_part4_validation.json),
[trained-case simulation log](part4/simulation.log),
[actual raw output](part4/actual_raw.txt),
[actual final output](part4/actual_psum.txt), and
[conversion/provenance manifest](part4/trained_vector_manifest.json).

## Reproduce

From the repository root, regenerate the actual layer export using the existing
training environment, then run all RTL checks:

```bash
conda run -n my_torch_env python -m software.export.export_layer \
  --checkpoint artifacts/runs/qat_w4a4/best.pt \
  --data-root data --split validation --sample-index 0 \
  --output-dir artifacts/vectors/part4_trained_validation_0000
python3 hardware/tb/run_sim.py --part4 --vcd
gtkwave artifacts/sim/part4/part4_core_tb.vcd
```

The last command is optional waveform inspection. The VS Code task
**Verify Parts 3 and 4** runs the RTL/conversion/checking command against the
existing export. A fresh clone also needs the selected checkpoint and CIFAR-10
data locally; these large files remain outside Git.

This establishes Part 3's staged execution and Part 4's exact output agreement
for the documented real target-layer sample. It does not claim whole-network
hardware execution, exhaustive real-image coverage, or Quartus/FPGA results.
