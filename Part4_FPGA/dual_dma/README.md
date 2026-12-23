# Two-DMA system on the ALINX AX7020

Eight cores in two clusters of four on the XC7Z020. Each cluster has its own Xilinx AXI DMA and its own DDR port. Cycles, area, timing, board times and limits are in the [report](../../Part3_Verification/multicore/DUAL_DMA_REPORT.md) (Chinese).

```text
DDR ── S_AXI_HP0 ── dma0 ── 64-bit streams ── cluster 0 (4 cores, output channels 0..255)
    └─ S_AXI_HP2 ── dma1 ── 64-bit streams ── cluster 1 (4 cores, output channels 256..511)
CPU ── M_AXI_GP0 ── registers of dma0, dma1 and dual_dma_top
```

Everything runs from FCLK_CLK0 at 100 MHz. HP0/HP1 share one port of the DDR controller and HP2/HP3 the other, so the two DMAs do not compete for a port.

## Files

| Path | Content |
| --- | --- |
| [scripts/build.py](scripts/build.py) | Runs both Vivado builds and checks their reports |
| [scripts/ooc.tcl](scripts/ooc.tcl) | `dual_dma_top` alone, out of context |
| [scripts/system.tcl](scripts/system.tcl) | Block design, implementation and bitstream of the complete system |
| [scripts/ps7_ax7020.tcl](scripts/ps7_ax7020.tcl) | PS7 settings of the board, DDR included, from the ALINX example `05_ps_axi_gpio` |
| [scripts/board.py](scripts/board.py) | Builds the test program, runs it over JTAG and checks the results |
| [software/main.c](software/main.c) | Bare-metal test, 100 runs with a weight load and 100 with resident weights |
| `evidence/` | Reports, logs and results of the archived runs |
| `work/` | Generated projects, ignored by Git |

The RTL is in [Part2_RTL/designs/multicore/dual_dma](../../Part2_RTL/designs/multicore/dual_dma/rtl/). `build.py` copies it together with the unchanged core RTL and records the hashes, which must equal those of the [simulation](../../Part3_Verification/multicore/results/dual-dma-v1/summary.json).

## Address map

| Block | Base address |
| --- | --- |
| dma0 | `0x40400000` |
| dma1 | `0x40410000` |
| dual_dma_top | `0x43C00000`, registers in the header of [dual_dma_top.v](../../Part2_RTL/designs/multicore/dual_dma/rtl/dual_dma_top.v) |

For one run, software writes back the input buffers from the data cache, sets TILES and RESIDENT, starts both S2MM channels, then both MM2S channels, and then the clusters. It waits until STATUS reads `0x0202` and both S2MM channels are idle, and invalidates the result buffers before reading them. After an error, reset the DMAs first and then the clusters, so that no beat of an aborted transfer reaches a clean input buffer.

Weights stay in the cores between runs. A run with RESIDENT set sends only the 144-byte input packet. It must follow a run that loaded the weights with the same tile count, without a reset in between.

## Run

From the repository root, with Vivado and SDK 2018.3:

```powershell
$py = 'F:\Anaconda\python.exe'

# Recheck the archived builds and board results, no tools needed
& $py -B Part4_FPGA/dual_dma/scripts/build.py verify
& $py -B Part4_FPGA/dual_dma/scripts/board.py verify

# Build again; use a new short tag for every run
& $py -B Part4_FPGA/dual_dma/scripts/build.py ooc --tag o2
& $py -B Part4_FPGA/dual_dma/scripts/build.py system --tag y2

# Test program and board. The bitstream and the program are loaded over JTAG only.
& $py -B Part4_FPGA/dual_dma/scripts/board.py scan
& $py -B Part4_FPGA/dual_dma/scripts/board.py sdk --tag y2
& $py -B Part4_FPGA/dual_dma/scripts/board.py run --tag y2
```
