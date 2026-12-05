# RTL Architecture and Course-Template Verification: Parts 2-4

The primary design now uses the course template's cycle-controlled interface.
The completed [core_tb.v](../../hardware/tb/core_tb.v) executes all seven stages
and verifies both generated tensors and a real Part 1 target-layer export.
See the [simulation report](../results/part3_part4_simulation_report.md) and
[measured results](../results/part3_part4_validation.json). The earlier
[Part 2 result](../results/part2_validation.json) records the original
command-driven implementation and remains historical evidence.

## Hierarchy and Template Provenance

- [core.v](../../hardware/rtl/core.v) wraps the primary corelet, 32-bit XMEM,
  and two 128-bit PMEM banks for the default 32-bit psum configuration.
- [corelet.v](../../hardware/rtl/corelet.v) contains L0, the systolic array,
  OFIFO, SFU, control decoding, and PMEM write selection. It is the intended
  FPGA top and excludes external scratchpad SRAM models.
- The project SRAM models preserve the logic from the course
  [32-bit HW7 model](../../references/ece284fa25/hardware/wk7/hw1/verilog/sram_32b_w2048.v)
  and [128-bit HW7 model](../../references/ece284fa25/hardware/wk7/example/verilog/sram_128b_w2048.v),
  adding only compilation directives and provenance comments.
- The completed primary testbench is based on
  [references/ece284fa25/project/core_tb.v](../../references/ece284fa25/project/core_tb.v).
  It retains the original bit assignments, signal names, external `*_q`
  register stage, manual clock, padded-tile size, kernel loop, per-kernel resets,
  binary file conventions, and accumulation-address input.
- The previous [command_core.v](../../hardware/rtl/command_core.v),
  [command_corelet.v](../../hardware/rtl/command_corelet.v), and
  [command_core_tb.v](../../hardware/tb/command_core_tb.v) are supplemental
  regressions. They are not an adapter in the primary course-template path.
  Their opcode definitions remain in
  [core_commands.vh](../../hardware/rtl/core_commands.vh).

The original course template is unchanged. Its SHA256 is
`7bcfcba27477c9af0951851f964bc7d7cc68d40d8b440ce418601cb567229bf0`.
All exercise placeholders in the project copy are implemented. The missing
accumulation-file open is supplied, the accumulation loop avoids a phantom
17th output, comparisons reject X/Z values, and stages 6/7 include SRAM writeback.

## Primary Data and Control Interfaces

The normal core is 8x8 W4A4. Activations are unsigned `[0,15]`; weights are
signed two's-complement `[-7,7]`, with MAC handling also correct for `-8`.
Psums are signed 32-bit. The core wrapper supports 16-bit psums as well, but
the stored fixtures and primary testbench use 32 bits to match Part 1 export.

| Data path | Packing |
| --- | --- |
| XMEM -> L0 -> array west | `data[4*r +: 4]`, input channel `r` |
| Array -> OFIFO -> PMEM/SFU | `data[32*c +: 32]`, output channel `c` |
| Array result validity | One bit per column; `valid[c]` writes OFIFO lane `c` |
| PMEM bank 0 | Logical `[127:0]`, channels 0-3 |
| PMEM bank 1 | Logical `[255:128]`, channels 4-7 |

The core retains `clk`, `reset`, `inst[33:0]`, `D_xmem[31:0]`, `ofifo_valid`,
and `sfp_out[255:0]` from the course interface, with the explicit psum-width
change. It contains no additional instruction register: the testbench's
original external register stage is the only such stage.

| Instruction bits | Preserved meaning |
| --- | --- |
| `[33]` | SFU accumulation enable |
| `[32]`, `[31]`, `[30:20]` | PMEM CEN, WEN, address |
| `[19]`, `[18]`, `[17:7]` | XMEM CEN, WEN, address |
| `[6]` | OFIFO vector read/pop |
| `[5:4]` | Former IFIFO controls, reserved and held zero |
| `[3]`, `[2]` | L0 read/pop, L0 write/push |
| `[1]`, `[0]` | Execute, weight load |

Explicit sideband extensions complete operations absent from the unfinished
template: `acc_clear` clears SFU accumulators; `sfu_relu` captures ReLU of a
preceding PMEM read; `pmem_write_sel[1:0]` selects `0=OFIFO`, `1=accumulator`,
or `2=registered ReLU`. `sfp_out` selects the ReLU register for selector 2,
otherwise the accumulator. The testbench registers these sidebands with its
other controls. `pmem_out` exposes public SRAM readback; `array_busy`,
`l0_ready`, `l0_full`, and sticky `error` make scheduling/status observable.

```mermaid
flowchart TB
    T["Course core_tb: registered inst and data"]
    subgraph CORE["core"]
        X["XMEM 2048 x 32"]
        subgraph CL["corelet: FPGA top"]
            L["L0 vector FIFO"]
            A["8x8 MAC array with row skew"]
            O["8-lane OFIFO"]
            S["8-lane accumulator and ReLU"]
            M["PMEM write mux"]
            C["Cycle-control decode and validity checks"]
            L -->|"32 bits"| A
            A -->|"256 bits + 8 valid"| O
            O -->|"256 bits"| M
            S -->|"256 bits"| M
            C -.-> L
            C -.-> A
            C -.-> O
            C -.-> S
            C -.-> M
        end
        P["PMEM 2048 x 256: 2 width banks"]
        X -->|"32 bits"| L
        M -->|"256 bits"| P
        P -->|"256 bits"| S
    end
    T -->|"D_xmem"| X
    T -.->|"CEN/WEN/address from inst"| X
    T -.->|"CEN/WEN/address from inst"| P
    T -.->|"inst enables and explicit SFU sidebands"| C
    P -->|"pmem_out readback"| T
    S -->|"sfp_out"| T
```

## Timing and Numerical Contract

L0 stores unskewed vectors. The array delays row `r` by `r` cycles, carrying
data, mode, valid, and column tags together. Rows correspond to input channels;
columns to output channels. Load tokens enter from the west and successive
accepted loads target columns 0 through 7. Reset initializes this column index.
During execution activations travel east and psums travel south from north-side
zero. A vector accepted at edge `t` produces column `c` after edge `t+7+c` in
the 8x8 configuration. OFIFO captures each result on the following edge.

There is no automatic command sequencer in the primary corelet. The testbench
waits for `array_busy` to clear before switching between load and execute.
OFIFO accepts each column independently and pops a full vector only when all
lanes are nonempty. Output capacity is reserved at execution launch, including
in-flight waves; a malformed over-capacity launch is rejected and flags error.
Depth 64 accommodates the template's 36-vector scan before OFIFO draining.

At each SRAM edge, `CEN=0,WEN=0` writes, and `CEN=0,WEN=1` captures a read
address. Q then reflects that address. Thus a consumer acts on the next edge.
The testbench's `*_q` register precedes this memory stage. Corelet tracks the
preceding read to validate L0 push/SFU enables. Two parallel PMEM banks expand
width; both share a single address/read-write schedule. A writeback follows
the SFU computation edge so it stores the new register value, not the old one.

The sticky error flags invalid FIFO operations, unavailable read data,
reserved IFIFO bits, simultaneous load/execute, and illegal PMEM writes.
Core inhibits malformed OFIFO-to-PMEM writes. Reset clears datapath state,
weights, FIFO pointers, and SFU registers while preserving scratchpad contents.
Uninitialized SRAM reads remain the controller's responsibility.

The array reduces eight input channels for one kernel tap. SFU sums nine taps
before ReLU. Full-range W4A4 convolution is bounded by 7560, safely within
32-bit psums. Deliberate arithmetic overflow wraps rather than saturates;
it is not encountered by the supported target layer.

## Course Schedule and Files

The hardware follows the template's full padded 6x6 scan, not the old
supplemental test's preselected 16-position scan. Define `k=3*ky+kx` and
`p=4*y+x`:

| Memory region | Word address |
| --- | --- |
| XMEM padded activations | `6*py+px`, 0-35 |
| XMEM weights for current tap | `1024+c`, 1024-1031; reloaded for each tap |
| PMEM tap results | `36*k + 6*py + px`, 0-323 |
| PMEM accumulated/final output | `512+p`, 512-527 |

For output `(y,x)`, SFU gathers the nine addresses
`36*k + 6*(y+ky) + (x+kx)`. This shifted address selection is essential.
Accumulated results are written first; a separate final stage reads them,
applies ReLU, and writes them back to the same addresses.

Course fixture files have three one-token header lines and then fixed-width
binary words: `activation_tile0.txt`, nine `weight_itile0_otile0_kij*.txt`,
`kernel_psum.txt`, `acc_addr.txt`, `out.txt`, and `relu.txt`. Lane zero occupies
the least-significant bits. `kernel_psum.txt` checks all 324 vectors, including
padded positions. `out.txt` contains accumulated pre-ReLU expectations.

The Part 1 source files remain signed-decimal scalars: NCHW input/output and
OIHW weights. [prepare_trained_vectors.py](../../hardware/tb/prepare_trained_vectors.py)
validates checkpoint/evaluation/export hashes, independently recomputes the
integer convolution and exported kernel partials, then converts to the course
format. Actual SRAM results are unpacked back to NCHW before comparison with
the original decimal `psum.txt`; the expected output is never used to create
the actual-output file.

## Run and Inspect

Freshly export the actual checkpoint in the existing training environment:

```bash
conda run -n my_torch_env python -m software.export.export_layer \
  --checkpoint artifacts/runs/qat_w4a4/best.pt \
  --data-root data --split validation --sample-index 0 \
  --output-dir artifacts/vectors/part4_trained_validation_0000
```

Run generated tests plus the real case, then optionally inspect its waveform:

```bash
python3 hardware/tb/run_sim.py --part4 --vcd
gtkwave artifacts/sim/part4/part4_core_tb.vcd
```

The VS Code task **Verify Parts 3 and 4** runs this regression against the
existing export. Omit `--part4` for generated-only regression under
`artifacts/sim/part2`, or omit `--vcd` to avoid waveform output. The runner uses
only Python's standard library, Icarus Verilog, and vvp. PyTorch is needed only
for checkpoint export. The training environment is `my_torch_env`; the earlier
environment guide's `ece284` name describes the original local setup.

The measured full run passes 18 steps with zero compiler warnings. Seven
generated course cases check 20,832 lanes; the real case checks 2,976 lanes
and exactly matches 128 raw plus 128 final integers. It also runs the preserved
command-interface test, array shape/timing tests, and FIFO/SFU scoreboards.

On branch `part2-differential` the MAC, array, SFU, corelet, and core carry
the differential-input extensions described in the
[differential guide](differential.md): a per-token signed/unsigned activation
mode, two SFU term selects, and a Y0 psum bank. Their four controls are zero
in this flow, and its cycle counts and results equal those on `main`.
`--differential` adds that flow to the same command.
`--output-dir` changes the output location. Logs, binaries, converted fixtures,
and VCDs stay outside Git under artifacts/sim. Recorded evidence and the short
report are under docs/results. The Quartus flow for corelet is described in the
[Part 5 guide](part5_fpga.md), which also reports the measured results.
