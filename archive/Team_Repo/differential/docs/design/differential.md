# Differential Input Processing for Video Frames

This guide covers Part 2 of the updated course description
([ECE_284_Project_Description_new.md](../../ECE_284_Project_Description_new.md)):
four consecutive 8-bit frames are processed on the Part 1 weight-stationary
core, the first at full precision and the other three as 4-bit differences.
It lives on branch `part2-differential`, cut from `main`. Measured results and
the accuracy analysis are in the
[differential report](../results/differential_report.md).

The Part 1 flow is unchanged on this branch: its testbench, fixtures, cycle
counts, and results are the same as on `main`.

## Computation

The frames `X0..X3` are unsigned 8-bit tensors of shape `[8,16,16]`
([differential_input_batch/](../../differential_input_batch/)). `W` is the
project's trained 8-input/8-output 3x3 layer (`features.27`, stride 1,
padding 1), so every output is a raw convolution sum of shape `[8,16,16]`
without ReLU.

| Quantity | Definition | Passes |
| --- | --- | --- |
| Reference frame | `Y0 = 16*(W x X0_high) + (W x X0_low)`, with `X0_high = X0 >> 4` and `X0_low = X0 & 15` | 2 |
| Delta | `dXi = clamp(Xi - X0, -8, 7)`, signed 4-bit, `i = 1..3` | - |
| Differential frame | `Yi = Y0 + (W x dXi)` | 1 each |
| Conventional baseline | `Yi = 16*(W x Xi_high) + (W x Xi_low)` for every frame | 2 each |

A **pass** sends one 4-bit plane through the whole layer. The differential
method needs 5 passes for four frames; the conventional method needs 8.

## Keeping the Weights Loaded

A weight-stationary PE holds the weights of one kernel position at a time, and
a 3x3 layer has nine. To keep `W` in the PEs across all passes, the **kernel
position is the outer loop**:

```text
for each kernel position k (9):
    load W_k into the PEs                      once
    for each pass (5: X0_high, X0_low, dX1, dX2, dX3):
        send the 256 output pixels of that plane through the array
        add the 256 new partial sums to that pass's running sum
shift-and-add:   Y0 = 16*H + L                 -> Y0 bank
reconstruction:  Yi = Y0 + Di                  i = 1..3
```

The weights are loaded nine times in total and never between passes. The
consequence is that no pass is complete until the last kernel position, so
each pass keeps a **running sum in psum SRAM** and the SFU adds every new
partial sum to it. Storing all per-kernel results first, as Part 1 does for a
4x4 map, would need `9 * 5 * 256 = 11,520` psum words instead of 1,280.

## RTL Changes

| Module | Change |
| --- | --- |
| [mac.v](../../hardware/rtl/pe/mac.v) | New `act_signed` input: the activation is zero-extended when 0 (nibbles) and sign-extended when 1 (delta). Weight and product handling are unchanged. |
| [mac_tile.v](../../hardware/rtl/pe/mac_tile.v) | The mode bit `in_signed` travels east with its token, like the data, so signed and unsigned tokens may follow each other without a fence. |
| [mac_array.v](../../hardware/rtl/array/mac_array.v) | New `in_signed` port, skewed per row together with the other token fields. |
| [sfu.v](../../hardware/rtl/sfu/sfu.v) | Each accumulate cycle selects its term: `acc_src` picks psum-SRAM read data or the OFIFO head, and `acc_shift` multiplies the term by 16. |
| [corelet.v](../../hardware/rtl/corelet.v) | New inputs `act_signed`, `sfu_ofifo`, `sfu_shift`. An accumulate cycle that takes the OFIFO head must pop it in the same cycle; otherwise it is refused and flagged. |
| [core.v](../../hardware/rtl/core.v) | A dedicated Y0 psum bank next to the working bank, selected per access by `pmem_bank`. Passes the three new corelet inputs through. |
| [command_corelet.v](../../hardware/rtl/command_corelet.v) | Ties the new array and SFU inputs to zero. Supplemental regression only. |

The two SFU selects cover all three sums the method needs:

| Sum | Terms |
| --- | --- |
| Kernel accumulation | running sum (SRAM) + new partial sum (OFIFO) |
| Nibble shift-and-add | `W x X_high` (SRAM, times 16) + `W x X_low` (SRAM) |
| Reconstruction | `Y0` (SRAM, Y0 bank) + `W x dXi` (SRAM, working bank) |

New controls, all registered by the testbench with the instruction:

| Sideband | Level | Meaning |
| --- | --- | --- |
| `act_signed` | corelet | Activation type of the token executed in this cycle: 0 unsigned, 1 signed |
| `sfu_ofifo` | corelet | This accumulate cycle adds the OFIFO head (and must pop it) instead of SRAM read data |
| `sfu_shift` | corelet | This accumulate cycle adds its term times 16 |
| `pmem_bank` | core | This PMEM access addresses the working bank (0) or the Y0 bank (1) |

All four are zero for a W4A4 layer, which then behaves exactly as before. In
`core.v` they are `tri0` nets, so a Part 1 testbench that does not connect
them still sees zeros; the project's own testbenches connect them explicitly.

The Y0 bank shares address, write data, and write enable with the working
bank; only the chip enable differs. Each bank keeps presenting its own last
read, and `core.v` remembers which bank the latest read addressed, so data
from the Y0 bank can be added while the next read already targets the other.

## Memory

| Scratchpad | Contents | Word address |
| --- | --- | --- |
| XMEM | Plane `s`, padded to 18x18 with a zero halo | `324*s + 18*py + px`, `s = 0..4` |
| XMEM | Weights of kernel `k`, output channel `c` | `1976 + 8*k + c` |
| PMEM working bank | Region `r`, output pixel `p = 16*y + x` | `256*r + p` |
| PMEM Y0 bank | `Y0` | `p` |

Planes: 0 `X0_high`, 1 `X0_low`, 2-4 `dX1..dX3` (the conventional method uses
planes 0 and 1 for the current frame). Regions: 0 `W x X_high`, 1 `W x X_low`,
2-4 `W x dX1..dX3`, 5-7 `Y1..Y3`. Lane `r` of an activation word is input
channel `r`; lane `c` of a psum word is output channel `c`. A delta is stored
as a two's-complement nibble; the mode bit, not the memory, decides how the PE
reads it.

The method uses 1,692 of 2,048 XMEM words, all 2,048 words of the working
bank, and 256 words of the Y0 bank.

**Accumulator width.** With weights in `[-7,7]`, an 8-bit input, and 72 terms
per output, `|Y| <= 72 * 7 * 255 = 128,520`, which needs 18 signed bits. The
32-bit psum lanes and SFU accumulators are sufficient; the course template's
16-bit default would not be. The largest value in the provided frames is
10,826.

## Control Sequence

[differential_tb.v](../../hardware/tb/differential_tb.v) drives `core` with
the course template's conventions (34-bit instruction, registered `*_q`
controls, manual clock).

| Stage | Differential method |
| --- | --- |
| A. L1 loading | Weights of all nine kernel positions and five planes into XMEM |
| B. Passes | For each kernel position: one weight load, then five passes |
| C. Shift-and-add | `Y0 = 16*H + L` in the SFU, stored in the Y0 bank |
| D. Reconstruction | `Yi = Y0 + Di` in the SFU for `i = 1..3` |

One pass of one kernel position handles its 256 output pixels in four bursts
of 64, the FIFO depth:

1. XMEM -> L0: for output pixel `(y,x)` and kernel position `3*ky+kx`, the
   word at padded position `(y+ky, x+kx)`. Only needed positions are read, in
   output order.
2. Execute 64 tokens with `act_signed` set for a delta plane.
3. Wait for the array, then move the 64 partial sums out of OFIFO:
   - first kernel position: store them directly (one cycle each);
   - later kernel positions: read the running sum and clear the accumulator,
     add the read data, add the OFIFO head and pop it, store the result (four
     cycles each on the single-port SRAM).

Shift-and-add and reconstruction also take four cycles per output pixel: two
reads, with the accumulator trailing by one cycle, and one write.

The conventional baseline (`+CONVENTIONAL`) processes the frames one after the
other on the same hardware: load two nibble planes, run two passes per kernel
position, shift-and-add. It reloads the weights for every frame (36 loads).

## Delta Generation

`dXi` is computed by the **host**:
[prepare_differential_vectors.py](../../hardware/tb/prepare_differential_vectors.py)
subtracts and clamps, and the testbench loads the result into XMEM as it
loads any other activation plane. No RTL computes deltas.

Cost on the host: `3 * 2,048 = 6,144` 8-bit subtractions with a clamp. In
exchange it loads 3 planes for frames 1-3 instead of 6 nibble planes. The
cycle counts in the report include the L1 loading of the delta planes but no
time for the subtraction itself.

Moving this into RTL was not done. As an estimate only: it would need an
8-lane saturating subtractor in the loading path, 8-bit frame data from the
host (64 bits per word instead of 32), and `X0` read back from its two nibble
planes, about `3 * 324 * 2 = 1,944` extra XMEM reads.

## Verification

| Item | What it checks |
| --- | --- |
| [prepare_differential_vectors.py](../../hardware/tb/prepare_differential_vectors.py) | Builds stimulus and expected files with scalar Python. Requires `16*H + L` to equal a separately computed 8-bit convolution for every frame. |
| [differential_tb.v](../../hardware/tb/differential_tb.v) | Reads back every stored result through the public port and compares it: `W x X_high`, `W x X_low`, the three `W x dXi`, `Y0`, and `Y1..Y3`. Checks that a store to one bank does not reach the other. Counts passes, weight loads, tokens, SRAM accesses, and cycles per stage. |
| [differential_control_tb.v](../../hardware/tb/unit/differential_control_tb.v) | Per-token activation type at core level; an accumulate from OFIFO without its pop, or from an empty OFIFO, is refused and changes nothing; times-16 on an OFIFO term. |
| [mac_array_tb.v](../../hardware/tb/unit/mac_array_tb.v) | Signed and unsigned tokens back to back, including the pattern `1000` (8 or -8) against weights -8 and 7. |
| [buffers_sfu_tb.v](../../hardware/tb/unit/buffers_sfu_tb.v) | Both term sources, the shift, lane-local wrap, and 200 random cycles over all selects. |
| [run_sim.py](../../hardware/tb/run_sim.py) `--differential` | Runs both methods, then compares the hardware's output files byte for byte with the expected files and computes the error against the 8-bit reference. |

Two cases run. `provided` uses the course frames and the trained weights.
`saturating` is synthetic: frame 1 reaches deltas of exactly -8 and 7, frames
2 and 3 go beyond the 4-bit range, so the clamp and a non-zero reconstruction
error are exercised too.

Run from the repository root:

```bash
python3 hardware/tb/run_sim.py --part4 --differential
python3 hardware/tb/run_sim.py --part4 --differential --vcd   # also writes a waveform
gtkwave artifacts/sim/part4/differential/differential_tb.vcd
```

Outputs land in `artifacts/sim/part4/differential/`: generated vectors under
`vectors/`, and `<case>_<method>_y<i>_actual.txt` with the hardware results as
2,048 decimal integers in channel-first order. The waveform covers the
provided case of the differential method down to the corelet's own signals
(about 84 MB); `+VCD_DEPTH=0` on a manual `vvp` run dumps everything.

## Limitations

- The conventional baseline is frame by frame and reloads weights per frame;
  a batch-oriented conventional schedule could also keep them loaded. Its 27
  extra weight loads cost 972 cycles, 0.8% of its total, so this does not
  change the comparison.
- Both methods use the template-style controller with conservative waits and
  a four-cycle read-add-add-write accumulation. The cycle counts compare the
  two methods on equal terms; they are not optimized schedules.
- Quartus has not been run for this corelet. The Part 5 figures in the README
  belong to the corelet on `main`, before these changes.
- The error tolerance for `Yi` had not been announced when this was written.
