# Versatile and Scalable Systolic Array Accelerator

A neural-network accelerator with 4-bit weights and activations (W4A4). It covers quantization-aware training, an 8×8 weight-stationary systolic array in Verilog, a multicore version with a controller in every core, and FPGA implementation. The arrays run VGG16 convolutions and BERT-tiny matrix products, and the hardware results are compared with an integer reference.

中文导览：模型看 **Part1_Models**；单核和多核 RTL 看 **Part2_RTL**；仿真和对比看 **Part3_Verification**；综合和布线看 **Part4_FPGA**。完整目录见 [README_STRUCTURE.md](README_STRUCTURE.md)，项目现状见 [PROJECT_STATUS.md](PROJECT_STATUS.md)。

## Speedup over the single-core baseline

The baseline is this repository's [pipelined single core](Part2_RTL/designs/pipelined/README.md). It accepts one input vector per cycle, as published systolic arrays normally do, and is measured at its fastest setting, which skips zero padding. Every design uses 32-bit partial sums and computes the same W4A4 convolution (8 input channels, 64 output channels, 3×3 kernel, 4×4 output) on the same inputs, weights and expected outputs.

| Design | Cores | Cycles | Speedup |
| --- | ---: | ---: | ---: |
| Pipelined baseline | 1 | 5,224 | 1× |
| Multicore design | 1 | 2,660 | 1.96× |
| Multicore design | 2 | 1,443 | 3.62× |
| Multicore design | 4 | 977 | **5.35×** |
| Multicore design, 64-bit weight writes | 8 | 594 | **8.79×** |
| The same eight cores behind two data ports | 8 | 442 | **11.82×** |

These are RTL simulation cycles at equal clock frequency. The last configuration also runs [on the board](#two-dmas-on-the-zynq-7020-board), the others do not. One core of the multicore design is already 1.96× faster because its sequencer overlaps reads, launches and accumulation, and going from one core to four adds 2.72×. The multicore design does not skip zero padding, so the comparison is conservative: with the same input vectors on both sides, four and eight cores are 6.07× and 9.98× faster.

On the trained VGG16 layer with 512 output channels, eight cores are 10.88× faster with one data port and 16.40× with two. See the [comparison report](Part3_Verification/multicore/SPEEDUP_REPORT.md) for this layer, the baseline settings and the timing windows.

## Single-core baseline

| Item | Pipelined core |
| --- | --- |
| Cycles per layer, stages 1–7 | 921; 653 with padding skip |
| PE utilization, stages 1–5 of the 921-cycle schedule | 52.6% |
| Fmax, Cyclone IV GX, Slow 1200mV 100C | 92.63 MHz |
| Power, 20% input activity, vectorless estimate | 178.41 mW |
| Logic elements / registers | 6,928 / 4,132 |
| Regression | 55 cases on this core, all as expected; 15 of them are deliberate errors in data, RTL or schedule that must fail |

One layer here has 8 output channels, so the 64-channel convolution above runs it eight times (8 × 653 = 5,224). See the [design notes](docs/part6/alpha2/README.md), the [regression](Part3_Verification/pipelined/results/verify-20261222T060604Z-993fa9/summary.md) (its other 15 cases run an earlier design) and the [Quartus results](Part4_FPGA/README.md).

## Multicore design

Every core has its own sequencer, so the host only writes data, starts cores and reads results. This is how the cycles of the 64-channel convolution came down, step by step:

| Step, cumulative | Cores | Cycles |
| --- | ---: | ---: |
| [One controller per core](Part3_Verification/multicore/AUTONOMOUS_REPORT.md) | 4 | 5,334 |
| [Overlapped reads, launches and writeback](Part3_Verification/multicore/FUSED_REPORT.md); unused input positions skipped; cores refilled as soon as they finish | 4 | 1,506 |
| Inputs written once and shared by all cores | 4 | 1,365 |
| [Partial sums accumulated inside the core](Part3_Verification/multicore/LOCAL_ACCUM_REPORT.md) | 4 | 977 |
| [64-bit weight writes](Part3_Verification/multicore/PLATFORM_REPORT.md) | 4 | 797 |
| Eight cores | 8 | 594 |

Module-level place and route on the XC7Z020 (Vivado 2018.3, 100 MHz constraint, 0 DSP):

| Configuration | LUT | FF | BRAM | Setup slack |
| --- | ---: | ---: | ---: | ---: |
| [4 cores](Part3_Verification/multicore/results/local-ooc/local/summary.json) | 13,859 | 8,964 | 8 | +0.153 ns |
| [4 cores, 64-bit weight writes](Part3_Verification/multicore/results/packed-ooc/c4/summary.json) | 14,936 | 9,304 | 8 | +0.094 ns |
| [8 cores, 64-bit weight writes](Part3_Verification/multicore/results/packed-ooc/c8-idx/summary.json) | 29,895 | 18,682 | 16 | +0.028 ns |
| [8 cores in two clusters, with stream logic](Part4_FPGA/dual_dma/evidence/ooc-v1/summary.json) | 30,709 | 18,222 | 26 | +0.311 ns |
| [4 cores for convolution and BERT layers](Part3_Verification/multicore/results/unified-ooc/README.md) | 13,999 | 10,086 | 8 | +0.596 ns |

Interface delays are not constrained in these runs, so they do not give a board frequency.

## Two DMAs on the Zynq-7020 board

The eight cores are split into two clusters of four. Each cluster has its own Xilinx AXI DMA and its own DDR port. The complete system runs at 100 MHz on the ALINX AX7020. It computed the 512-channel VGG16 layer 100 times with a full weight load and 100 times with the weights already in the cores, and all 1,638,400 results are correct.

| 512-channel layer | Weight load | Resident weights |
| --- | ---: | ---: |
| Simulation, one DMA with 8 cores | 4,443 cycles | 4,382 cycles |
| Simulation, two DMAs with 4 cores each | 2,618 cycles | 2,330 cycles |
| Board, two DMAs, median | 2,629 cycles | 2,341 cycles |
| Board, from DMA start until the results are in DDR, median | 29.19 µs | 26.66 µs |
| Board, from DMA start until the CPU can read them, invalidating after the DMA, median | 60.02 µs | 57.14 µs |
| Board, from DMA start until the CPU can read them, invalidating during the computation, median | 30.16 µs | 28.96 µs |

Cycles count from the start command to the last 64-bit beat of the results. Before the CPU reads the results, it must invalidate the old copy of the 32 KB buffer in its caches. The Xilinx library function takes about 30 µs for this, longer than the computation. [cache.h](Part4_FPGA/dual_dma/software/cache.h) invalidates the buffer while the hardware computes, so the CPU waits only 0.9 µs longer than with an uncached buffer, or 2.3 µs with resident weights. The last two rows come from a second board test that compares both ways on the same data.

The system uses 34,907 LUT (65.6%), 24,173 FF (22.7%) and 32 BRAM (22.9%), with a setup slack of +0.488 ns. Each DMA takes about 1,640 LUT. A test version with one corrupted weight fails in all 200 runs, as it must. The [report](Part3_Verification/multicore/DUAL_DMA_REPORT.md) (Chinese) has the details, and [Part4_FPGA/dual_dma](Part4_FPGA/dual_dma/README.md) shows how to build and run the system.

## CPU, GPU and FPGA comparison

On the 512-channel VGG16 layer, eight cores with one data port take 3,842 cycles with a full weight load and 2,245 with resident weights. At 100 MHz this projects to 38.42 µs and 22.45 µs. The measured medians are 23.30 µs on the CPU (i7-14700KF) and 30.70 µs for one synchronous call on the GPU (RTX 4080 SUPER). The FPGA values are projections without board transfers, and the GPU needs only 8.48 µs per call when calls run back to back. On the board, the results of the two-DMA system are readable after 28.96 µs with resident weights. This is slower than the i7 and close to one synchronous GPU call. The ARM CPU has read all of them after 47.32 µs. See the [platform report](Part3_Verification/multicore/PLATFORM_REPORT.md) and the [interactive latency calculator](Part3_Verification/multicore/results/platforms-v1/index.html).

## Models

- **VGG16 on CIFAR-10:** 91.79% test accuracy at W4A4, and integer recovery error below 1e-5; see [model evidence](Part1_Models/README.md).
- **BERT-tiny:** 82.45% on SST-2 and 93.03% on AG News at W4A4. All 22 matrix products run on an 8×8 array in RTL simulation, and 921,280 results from 10 sentences match the integer model; see [mapping and evidence](Part1_Models/bert_tiny/README.md).
- **Both on one four-core instance:** a VGG16 convolution and two BERT feed-forward layers run without recompiling. With a continuous host, four cores are 1.64–1.71× faster than two. With a 3-cycle pause before every command the gain falls below 1%; see the [scheduling study](docs/research/unified.md).

## Limits

- The pipelined core has not run on the board. The multicore design has run there on one VGG16 layer only, with inputs and weights prepared in DDR. Power is a tool estimate, not a measurement.
- The multicore controllers handle fixed shapes: 3×3 convolutions with 8 input channels and a 4×4 output, and the two BERT feed-forward layers.
- There is no full-network frame rate.

## Source organization

```text
Part1_Models/                  VGG16 training, evaluation and export
  bert_tiny/                   BERT-tiny model, quantization and array mapping
Part2_RTL/designs/
  pipelined/                   single-core baseline
  multicore/
    autonomous/                one controller per core
    fused/                     overlapped schedule
    broadcast/                 shared input writes
    local_accum/               partial sums accumulated in the core
    packed_weights/            64-bit weight writes, reusable weights, eight cores
    dual_dma/                  two clusters of four cores, one AXI DMA each
    unified/                   convolution and BERT layers on one instance
Part3_Verification/
  pipelined/                   baseline testbench, regression and profiler
  multicore/                   benchmarks, comparisons and archived results
Part4_FPGA/                    Quartus and Vivado flows and results
  dual_dma/                    two-DMA system on the AX7020 board
docs/research/                 scheduling studies
```

[README_STRUCTURE.md](README_STRUCTURE.md) lists every directory. Each design has its own source list; compile one design at a time.

## Run locally

Run from the repository root with Python 3.10 or later. RTL simulation also needs Icarus Verilog (`iverilog`, `vvp`). Checked-in vectors support RTL testing without retraining.

```bash
# Recheck the archived comparison and multicore results; no simulator needed
python -B Part3_Verification/multicore/run_speedup.py --verify speedup-32b
python -B Part3_Verification/multicore/verify_local_accum.py
python -B Part3_Verification/multicore/verify_packed.py

# Recheck the two-DMA simulation, implementation and board records
python -B Part3_Verification/multicore/run_dual_dma.py --verify dual-dma-v1
python -B Part4_FPGA/dual_dma/scripts/build.py verify
python -B Part4_FPGA/dual_dma/scripts/board.py verify
python -B Part4_FPGA/dual_dma/scripts/cache_board.py verify

# Simulate the baseline on the multicore workloads again
python -B Part3_Verification/multicore/run_speedup.py

# Full regression of the single-core baseline
python -B Part3_Verification/pipelined/scripts/run_alpha2.py --iverilog /path/to/iverilog --vvp /path/to/vvp

# Unit tests
python -B -m unittest discover -s Part3_Verification/multicore/tests -v
python -B -m unittest discover -s Part1_Models/bert_tiny/tests -v

# Check the Quartus package inputs of the baseline; does not run synthesis
python -B Part4_FPGA/pipelined/scripts/prepare_quartus_alpha2.py --check-only
```

The [Part2](Part2_RTL/README.md), [Part3](Part3_Verification/README.md), [multicore](Part3_Verification/multicore/README.md) and [FPGA](Part4_FPGA/README.md) guides have the detailed commands. Windows and ieng6 setup is in [IENG6_WORKFLOW.md](docs/IENG6_WORKFLOW.md).

## Credits and earlier work

- Developed for ECE 284 by Team Last Legendary Minute. The 8×8 array, L0, OFIFO and corelet inside each multicore core, also used for BERT-tiny, come from the team's baseline, and the VGG16 training code comes from a teammate. See [sources and contributions](docs/integration/SOURCES.md) and the [original team repository](https://github.com/CreamPumpkinCat/ece284-final-project).
- Results of earlier designs and of the other team designs are in [EARLIER_DESIGNS.md](docs/EARLIER_DESIGNS.md). Results with 16-bit partial sums are in [PSUM16_ARCHIVE.md](docs/PSUM16_ARCHIVE.md).
- Other records: [report drafts](Part5_Presentation_Report/README.md), [file audit](docs/integration/PROJECT_FILE_AUDIT.md), [extension migration](docs/integration/EXTENSIONS_REORGANIZATION.md) and [integration record](docs/integration/REORGANIZATION.md).

This personal repository is maintained directly on `main`, as requested by its owner. Commit source, configuration, small inputs and selected evidence; keep datasets, checkpoints and generated EDA workspaces out of Git. Resume claims should identify the actual contribution and its corresponding evidence.
