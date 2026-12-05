# RTL Architecture and Course-Template Verification: Parts 2-4 (Output Stationary)

This branch (`output_stationary`) implements Steps 2-4 with an
**output-stationary** systolic array. The directory layout, module hierarchy,
course-template interface, fixtures, and runner mirror `main`, whose core is
weight stationary. Step 1 (training and export) is reused unchanged. Step 5
(Quartus) has not been run for this corelet.

The completed [core_tb.v](../../hardware/tb/core_tb.v) verifies generated
tensors and a real Part 1 target-layer export. See the
[simulation report](../results/part3_part4_simulation_report.md) and
[measured results](../results/part3_part4_validation.json). The earlier
[Part 2 result](../results/part2_validation.json) records the original
command-driven weight-stationary implementation and remains historical evidence.

## Dataflow

In a weight-stationary array the weights rest in the PEs, activations move
east, and partial sums move south. Here the **partial sums rest in the PEs**
and both operands move:

- Array row `r` is one output pixel; array column `c` is one output channel.
  PE `(r,c)` owns the complete partial sum of that pixel and channel.
- One **token** is one term of the convolution sum, i.e. one
  (kernel position, input channel) pair. Its activation vector enters from the
  west through L0 and carries, for each of the eight output pixels, the padded
  input value that pixel needs for the term. Its weight vector enters from the
  north through IFIFO and carries the weight of the term for each of the eight
  output channels.
- PE `(r,c)` adds `activation[r] * weight[c]` to its own accumulator and
  forwards the activation east and the weight south.
- The 3x3, 8-input-channel layer needs `9 * 8 = 72` tokens per group of eight
  output pixels. The 4x4 output has 16 pixels, so there are two **pixel
  tiles** and 144 tokens in total.
- After the tokens, `psum_shift` moves the accumulators south, one row per
  cycle, into OFIFO. Eight shifts unload one tile and leave the array cleared.

## Hierarchy and Template Provenance

- [core.v](../../hardware/rtl/core.v) wraps the corelet, 32-bit XMEM,
  and two 128-bit PMEM banks for the default 32-bit psum configuration.
- [corelet.v](../../hardware/rtl/corelet.v) contains L0, IFIFO, the
  output-stationary array, OFIFO, SFU, control decoding, and PMEM write
  selection. It is the intended FPGA top and excludes the scratchpad SRAM models.
- [os_mac_array.v](../../hardware/rtl/array/os_mac_array.v) and
  [os_mac_tile.v](../../hardware/rtl/pe/os_mac_tile.v) are the new array and
  PE. They reuse the unchanged [mac.v](../../hardware/rtl/pe/mac.v).
- [ififo.v](../../hardware/rtl/buffers/ififo.v) is the weight buffer. L0,
  OFIFO, the FIFO primitive, the SFU, and the SRAM models are unchanged.
- The completed primary testbench is based on
  [references/ece284fa25/project/core_tb.v](../../references/ece284fa25/project/core_tb.v).
  It retains the original bit assignments, signal names, external `*_q`
  register stage, manual clock, per-kernel loop, binary file conventions, and
  accumulation-address input.
- The weight-stationary [mac_array.v](../../hardware/rtl/array/mac_array.v)
  and [mac_tile.v](../../hardware/rtl/pe/mac_tile.v) are kept unchanged. Only
  the supplemental [command_core.v](../../hardware/rtl/command_core.v),
  [command_corelet.v](../../hardware/rtl/command_corelet.v), and
  [command_core_tb.v](../../hardware/tb/command_core_tb.v) regression still
  uses them. They are not in the primary path or in the Quartus file closure.

The original course template is unchanged. Its SHA256 is
`7bcfcba27477c9af0951851f964bc7d7cc68d40d8b440ce418601cb567229bf0`.

## Primary Data and Control Interfaces

The normal core is 8x8 W4A4. Activations are unsigned `[0,15]`; weights are
signed two's-complement `[-7,7]`, with MAC handling also correct for `-8`.
Psums are signed 32-bit.

| Data path | Packing |
| --- | --- |
| XMEM -> L0 -> array west | `data[4*r +: 4]`, activation of output pixel (row) `r` |
| XMEM -> IFIFO -> array north | `data[4*c +: 4]`, weight of output channel (column) `c` |
| Array -> OFIFO -> PMEM/SFU | `data[32*c +: 32]`, output channel `c`, one word per output pixel |
| PMEM bank 0 | Logical `[127:0]`, channels 0-3 |
| PMEM bank 1 | Logical `[255:128]`, channels 4-7 |

The core retains `clk`, `reset`, `inst[33:0]`, `D_xmem[31:0]`, `ofifo_valid`,
and `sfp_out[255:0]` from the course interface. It contains no additional
instruction register: the testbench's external register stage is the only one.

| Instruction bits | Meaning in this core |
| --- | --- |
| `[33]` | SFU accumulation enable |
| `[32]`, `[31]`, `[30:20]` | PMEM CEN, WEN, address |
| `[19]`, `[18]`, `[17:7]` | XMEM CEN, WEN, address |
| `[6]` | OFIFO vector read/pop |
| `[5]`, `[4]` | IFIFO write/push, IFIFO read/pop (the template's IFIFO bits) |
| `[3]`, `[2]` | L0 read/pop, L0 write/push |
| `[1]` | Execute: launch one token; requires `[3]` and `[4]` in the same cycle |
| `[0]` | Weight-stationary kernel load; reserved, must be zero |

Sidebands, registered by the testbench with its other controls:

| Sideband | Function |
| --- | --- |
| `psum_shift` | Move every accumulator one row south; the bottom row enters OFIFO (new in this branch) |
| `acc_clear` | Clear the SFU accumulators |
| `sfu_relu` | Capture ReLU of a preceding PMEM read |
| `pmem_write_sel[1:0]` | PMEM write source: `0=OFIFO`, `1=accumulator`, `2=registered ReLU` |

Status outputs are `pmem_out` (public SRAM readback), `array_busy`,
`l0_ready`, `l0_full`, `ififo_ready`, `ififo_full`, and sticky `error`.
`psum_shift`, `ififo_ready`, and `ififo_full` are the only port additions
relative to `main`. `FIFO_DEPTH` defaults to 16 instead of 64, because the
schedule buffers eight vectors at a time (one kernel position in L0/IFIFO, one
tile in OFIFO) where the weight-stationary schedule buffers 36.

```mermaid
flowchart TB
    T["Course core_tb: registered inst, sidebands, and data"]
    subgraph CORE["core"]
        X["XMEM 2048 x 32"]
        subgraph CL["corelet: FPGA top"]
            L["L0: activation vector FIFO"]
            I["IFIFO: weight vector FIFO"]
            A["8x8 output-stationary array<br/>row skew + column skew, 64 accumulators"]
            O["8-lane OFIFO"]
            S["8-lane accumulator and ReLU"]
            M["PMEM write mux"]
            C["Cycle-control decode and validity checks"]
            L -->|"32 bits, west"| A
            I -->|"32 bits, north"| A
            A -->|"256 bits on psum_shift"| O
            O -->|"256 bits"| M
            S -->|"256 bits"| M
            C -.-> L
            C -.-> I
            C -.-> A
            C -.-> O
            C -.-> S
            C -.-> M
        end
        P["PMEM 2048 x 256: 2 width banks"]
        X -->|"32 bits"| L
        X -->|"32 bits"| I
        M -->|"256 bits"| P
        P -->|"256 bits"| S
    end
    T -->|"D_xmem"| X
    T -.->|"CEN/WEN/address from inst"| X
    T -.->|"CEN/WEN/address from inst"| P
    T -.->|"inst enables and sidebands"| C
    P -->|"pmem_out readback"| T
    S -->|"sfp_out"| T
```

## Timing and Numerical Contract

L0 and IFIFO store unskewed vectors. The array delays row `r` of the
activation vector by `r` cycles and column `c` of the weight vector by `c`
cycles, so both operands of a token presented in cycle `t` meet at PE `(r,c)`
in cycle `t+r+c`. The last accumulator is updated 15 edges after the token is
presented in the 8x8 configuration, and `array_busy` stays high until then.
Tokens may follow each other every cycle and may be separated by bubbles.
Operands without a token are ignored.

`psum_shift` writes the bottom row into OFIFO on the same edge that shifts
the array, so all eight OFIFO lanes fill together. Rows leave bottom first:
the first vector of an unload belongs to row 7 and the last to row 0. Zero
enters row 0, so eight shifts clear the array for the next tile.

There is no automatic command sequencer in the corelet. The testbench waits
for `array_busy` to clear before shifting. The corelet refuses, and flags with
the sticky `error`, every cycle that would corrupt state:

- execute without both the L0 and the IFIFO pop, or with either buffer empty;
- execute together with `psum_shift`, or between the shifts of one unload;
- `psum_shift` while a token is in flight or while OFIFO has no free vector;
- pushing one scratchpad word into both buffers, or pushing without a
  scratchpad read in the preceding cycle;
- an OFIFO pop while empty, SFU enables without read data, illegal PMEM
  writes, and a set `inst[0]`.

A refused request consumes nothing: buffers keep their entries and no token
or shift takes effect. Reset clears the accumulators, pipeline registers, FIFO
pointers, and SFU registers while preserving scratchpad contents.

At each SRAM edge, `CEN=0,WEN=0` writes, and `CEN=0,WEN=1` captures a read
address. Q then reflects that address. Thus a consumer acts on the next edge.
The corelet tracks the preceding read to validate buffer pushes and SFU
enables. A writeback follows the SFU computation edge so it stores the new
register value, not the old one.

A full-range W4A4 3x3x8 sum is bounded by 8,640 in magnitude, far inside the
32-bit accumulators. Deliberate overflow wraps rather than saturates.

## Course Schedule and Files

Define `k=3*ky+kx`, output pixel `p=4*y+x`, pixel tile `t=p/8`, and array row
`r=p%8`.

| Memory region | Word address |
| --- | --- |
| XMEM activations, tile `t`, kernel `k`, input channel `i` | `72*t + 8*k + i`, 0-143 |
| XMEM weights, kernel `k`, input channel `i` | `1024 + 8*k + i`, 1024-1095 |
| PMEM kernel results (tap-wise schedule only) | `16*k + p`, 0-143 |
| PMEM accumulated/final output | `512+p`, 512-527 |

All nine kernel positions stay in XMEM, because each pixel tile reads the
weights again. The same hardware runs two schedules:

| Stage | In-place schedule (default) | Tap-wise schedule (`+TAPWISE`) |
| --- | --- | --- |
| 1. L1 loading | 144 activation words and 72 weight words into XMEM | Same |
| 2. Kernel loading | Eight weight words XMEM -> IFIFO per kernel position | Same |
| 3. L0 loading | Eight activation words XMEM -> L0 per kernel position | Same |
| 4. Execution | Eight tokens per kernel position; sums stay in the PEs | Same |
| 5. Psum to L1 | After all nine kernel positions: eight shifts, OFIFO -> PMEM `512+p` | After every kernel position: eight shifts, OFIFO -> PMEM `16*k+p` |
| 6. SFU accumulation | Not needed: the PEs already hold the complete sum | SFU sums the nine addresses `16*k+p`, writes `512+p` |
| 7. ReLU | Read `512+p`, SFU ReLU, write back | Same |

The in-place schedule is the natural use of the array. The tap-wise schedule
exists to exercise all seven course stages, including SFU accumulation, and to
check every kernel-position partial sum. Because OFIFO delivers rows bottom
first, the testbench writes the unloaded vectors to descending addresses.

Course fixture files have three one-token header lines and then fixed-width
binary words, lane zero in the least-significant bits:

| File | Contents |
| --- | --- |
| `activation_tile<t>.txt` | 72 words, token order `8*k+i`; lane `r` is the padded input that output pixel `8*t+r` needs |
| `weight_itile0_otile0_kij<k>.txt` | Eight words, input channel `i`; lane `c` is output channel `c`. This is the transpose of the file of the same name on `main` |
| `kernel_psum.txt` | 144 words in PMEM order `16*k+p`; checked by the tap-wise schedule |
| `acc_addr.txt` | For each pixel, the nine addresses `16*k+p` |
| `out.txt`, `relu.txt` | 16 words each: accumulated result before and after ReLU. Identical to `main` |

[generate_vectors.py](../../hardware/tb/generate_vectors.py) decodes the
packed words again and replays them token by token before writing them; the
replay must equal a direct scalar convolution.

The Part 1 source files remain signed-decimal scalars: NCHW input/output and
OIHW weights. [prepare_trained_vectors.py](../../hardware/tb/prepare_trained_vectors.py)
validates checkpoint/evaluation/export hashes, independently recomputes the
integer convolution and exported kernel partials, then converts to the course
format. Actual SRAM results are unpacked back to NCHW before comparison with
the original decimal `psum.txt`; the expected output is never used to create
the actual-output file.

## Comparison with the Weight-Stationary Core

Both columns for this branch are measured on the trained-model case by the
testbench's own counters. The `main` total of 3,430 cycles is its recorded
result; the split and access counts are derived from the structure of its
testbench (356 three-cycle readback checks; 324 kernel, 16 accumulated, and
16 ReLU PMEM writes).

| Per image, trained case | Weight stationary (`main`) | Output stationary, tap-wise | Output stationary, in-place |
| --- | --- | --- | --- |
| Testbench cycles | 3,430 | 2,320 | 1,056 |
| of which readback checks | 1,068 | 528 | 96 |
| Schedule cycles | 2,362 | 1,792 | 960 |
| Psum SRAM writes | 356 | 176 | 32 |
| XMEM words loaded by the host | 108 | 216 | 216 |
| XMEM reads into the array buffers | 396 | 288 | 288 |

The gain comes from accumulating in the PEs: only finished sums reach the
psum SRAM, and only the 16 real output pixels are computed. The price is on
the input side: the host must lay activations out per token and pixel tile,
which stores each input value up to nine times (144 words instead of 36).
These are template-style controllers with conservative waits, not optimized
schedules, and the hardware cost (64 accumulators, IFIFO) is not yet measured.

## Run and Inspect

Freshly export the actual checkpoint in the existing training environment:

```bash
conda run -n my_torch_env python -m software.export.export_layer \
  --checkpoint artifacts/runs/qat_w4a4/best.pt \
  --data-root data --split validation --sample-index 0 \
  --output-dir artifacts/vectors/part4_trained_validation_0000
```

Run generated tests plus the real case, then optionally inspect a waveform:

```bash
python3 hardware/tb/run_sim.py --part4 --vcd
gtkwave artifacts/sim/part4/part4_core_tb.vcd            # in-place schedule
gtkwave artifacts/sim/part4/part4_core_tb_tap_wise.vcd   # tap-wise schedule
```

The VS Code task **Verify Parts 3 and 4** runs this regression against the
existing export. Omit `--part4` for generated-only regression under
`artifacts/sim/part2`, or omit `--vcd` to avoid waveform output. The runner uses
only Python's standard library, Icarus Verilog, and vvp. PyTorch is needed only
for checkpoint export.

The measured full run passes 26 steps with zero compiler warnings:

- [os_mac_array_tb.v](../../hardware/tb/unit/os_mac_array_tb.v): 8x8, 3x5, and
  1x1 arrays; 295 tokens and eight unloads each; skew timing, bubbles, signed
  extremes, reset, and the exact `busy` lifetime.
- [core_control_tb.v](../../hardware/tb/unit/core_control_tb.v): 492 checks;
  11 malformed cycles are refused without consuming or launching anything.
- [buffers_sfu_tb.v](../../hardware/tb/unit/buffers_sfu_tb.v): 11,668 checks,
  now including IFIFO.
- Course testbench, seven generated cases: 1,792 lanes in place and 10,752
  lanes tap-wise, zero mismatches.
- Course testbench, real trained case: 256 lanes in place and 1,536 lanes
  tap-wise; both schedules match all 128 raw and all 128 final integers.
- The preserved weight-stationary array tests and command-core regression.

Logs, binaries, converted fixtures, and VCDs stay outside Git under
`artifacts/sim`. Recorded evidence and the short report are under
`docs/results`. The Quartus flow in the [Part 5 guide](part5_fpga.md) builds
this corelet without changes to the scripts, but its measured results there
belong to the weight-stationary corelet on `main`.
