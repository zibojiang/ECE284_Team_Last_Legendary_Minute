# Versatile and Scalable Systolic Array Accelerator

A W4A4 neural-network accelerator project covering CNN and transformer matrix workloads, weight-stationary and output-stationary dataflows, multicore execution, and FPGA validation.

Workload-specific control schedules map CNN and transformer matrix operations onto the array. Hardware variants are selected at build time, with parameterized multicore execution for scaling. Each architecture has its own source list and verification.

Developed for ECE 284 by Team Last Legendary Minute. This portfolio integrates the maintained baseline and the team's extensions into functional directories, preserving source attribution and original experimental evidence. See [sources and contributions](docs/integration/SOURCES.md).

中文导览：模型与 NLP 看 **Part1_Models**；基线、流水线、OS、多核和差分硬件看 **Part2_RTL**；仿真入口看 **Part3_Verification**；综合与上板工程看 **Part4_FPGA**。完整目录见 [README_STRUCTURE.md](README_STRUCTURE.md)。

## CPU, GPU and FPGA comparison

See the [platform report](Part3_Verification/multicore/PLATFORM_REPORT.md) and [interactive latency calculator](Part3_Verification/multicore/results/platforms-v1/index.html). The eight-core design takes 3,842 cycles with a full weight load and 2,245 cycles with resident weights for a 512-channel convolution. Its 100 MHz OOC result projects to 38.42 µs and 22.45 µs respectively. The CPU and GPU medians are measured on the host. Board integration and transfer overhead remain unmeasured.

## Four-core convolution results

The [local accumulation benchmark](Part3_Verification/multicore/LOCAL_ACCUM_REPORT.md) measures **18.65×** equal-clock RTL speedup over the original single-core direct-command controller for a 64-output convolution (18,224 → 977 cycles). Holding the four cores, host schedule and resident inputs fixed, local accumulation reduces latency from 1,365 to 977 cycles. For a single 512-channel VGG16 convolution, the matched four-core pair takes 8,673 and 6,241 cycles. These results exclude board I/O and full-network inference.

## Capabilities

- **Quantized CNN:** VGG16 W4A4 training, integer layer export, and independent reference checking on CIFAR-10.
- **Transformer mapping:** all 22 BERT-tiny matrix products mapped onto an unchanged 8×8 WS core through tiling, signed-input correction and generated instruction schedules. Embeddings, normalization, softmax and other host operations remain in software.
- **Hardware variants:** a maintained baseline and a separate team baseline (both with 32-bit psums), an OS array, a parameterized multicore wrapper, and differential video-frame processing.
- **Autonomous multicore control:** one RTL sequencer per 8×8 core executes a complete fixed-size convolution tile after START, while payload writes and final reads retain a single shared host interface.
- **Fused per-core schedule:** a drop-in sequencer overlaps operand reads, array launches and partial-sum writeback, and launches only the vectors whose results are read, on the unchanged arithmetic core and host interface.
- **Scheduling:** streamed execution and padding-zero skipping, compared using common inputs and reference results.
- **Verification and implementation:** integer golden models, positive/negative RTL tests, Quartus reports and AX7020 board self-tests.

## Source organization

```text
Part1_Models/                         VGG16 software, notebook and exports
  bert_tiny/                         BERT model, quantization, mapping and RTL replay
Part2_RTL/
  rtl/                               maintained baseline (design A)
  designs/
    pipelined/                      streaming array RTL and source lists (design A variant)
    team_baseline/hardware/          32-bit WS core used by BERT (design B)
    output_stationary/hardware/      OS array, IFIFO, core and testbenches
    multicore/hardware/              scalable_core and its verification
    multicore/autonomous/            per-core RTL sequencers and shared host-transaction wrapper
    multicore/fused/                 fused-schedule replacement for the per-core sequencer
    multicore/broadcast/             multicast host writes and independent grant logic
    multicore/local_accum/           in-place pixel sums on output FIFO pops
    multicore/packed_weights/        paired weight writes and reusable per-core storage
    differential/hardware/           frame deltas and reference-frame accumulation
Part3_Verification/                  testbenches, golden models, vectors and unified runners
  pipelined/                        streaming / padding-skip regression, profiler and results
  multicore/                        equal-workload 1/2/4-core benchmark and bottleneck analysis
  dataflow/                         matched single-array WS / OS scheduling benchmarks
Part4_FPGA/                          baseline Quartus flow
  pipelined/                        streaming-array Quartus packaging and archived results
  ax7020/                           baseline A board RTL, ROMs, self-test and build tools
  team/                              team board/Quartus flows and evidence
Part5_Presentation_Report/           report sources, drafts and team presentation material
docs/                               design guides, course indexes and integration records
  part6/                            former Alpha1–6 explanations and reports
  part8/                            differential-processing explanation
archive/Team_Repo/                   original upstream snapshots for provenance
```

The design directories contain actual source files, filelists, testbenches and required small inputs, with pinned source records. The integrated model and hardware entry points use these functional directories. The original snapshots remain available for comparison and historical evidence.

## Evidence highlights

Results retain the source and measurement scope linked below. The baseline A FPGA and AX7020 entries use the current 32-bit-psum source (2026-12-21 and 2026-12-22). The 2026-12-05 multicore experiments compare control architectures; the 2026-12-06 dataflow experiment compares matched single-array schedules; the 2026-12-08 experiment replaces the per-core schedule. Other entries preserve historical evidence.

- **VGG16:** 91.79% CIFAR-10 test accuracy and integer recovery error below 1e-5; see [model evidence](Part1_Models/README.md).
- **Streaming and padding skip:** 8,256 → 921 → 653 cycles over stages 1–7, excluding verification readback; see [Alpha2](docs/part6/alpha2/README.md). The counts are the same with 32-bit psums ([2026-12-21 regression](Part3_Verification/pipelined/results/verify-20261222T060604Z-993fa9/summary.md)).
- **Baseline A FPGA (32-bit psums):** 96.79 MHz and 170.89 mW on Cyclone IV GX ([run](Part4_FPGA/results/run-20261222T205234Z-4ab797/summary.md)); the streaming variant reaches 92.63 MHz and 178.41 mW ([run](Part4_FPGA/pipelined/results/run-20261222T205235Z-4b2388/summary.md)). The earlier 16-bit-psum versions reached 98.16 MHz ([archived run](Part4_FPGA/results/run-20261104T041133Z-41eec2/summary.md)) and 99.03 MHz ([archived run](Part4_FPGA/pipelined/results/run-20261104T202839Z-ad9d09/summary.md)).
- **Baseline A on the AX7020 board (32-bit psums):** timing is met at 50 and 100 MHz (WNS 8.849 and 1.461 ns), and all seven self-test runs pass at both clocks with zero mismatches. A build with corrupted reference data fails on sample 0 only, as intended; see [board evidence](Part4_FPGA/ax7020/README.md).
- **Team architectures:** OS 69.96 MHz; multicore configurations 1/2/4 cores at 62.09/58.99/55.01 MHz. Corelet and full multicore designs have different SRAM boundaries; see [FPGA evidence](Part4_FPGA/README.md).
- **Multicore scaling (2026-12-05):** identical 32-output-channel convolution takes 9,112 / 8,568 / 8,296 cycles on 1/2/4 cores; four-core speedup is 1.098× and parallel efficiency is 27.46%. All 18 runs pass. The shared command port limits scaling; see the [benchmark and analysis](Part3_Verification/multicore/PERFORMANCE_REPORT.md).
- **Autonomous multicore scaling:** the same 32-output-channel task takes 9,120 / 4,818 / 2,667 cycles on 1/2/4 cores, giving 3.4196× four-core speedup relative to the autonomous one-core baseline and 85.49% parallel efficiency. See the [new RTL design](Part2_RTL/designs/multicore/autonomous/README.md) and [comparison report](Part3_Verification/multicore/AUTONOMOUS_REPORT.md). These are RTL cycle comparisons at a common assumed frequency; the new variant has single-core out-of-context synthesis only, without place-and-route, board validation, or a measured Fmax.
- **Fused per-core schedule (2026-12-08):** with only the per-core sequencer replaced, the same task takes 2,232 / 1,374 / 945 cycles on 1/2/4 cores, which is 4.08× / 6.63× / 9.64× over the original one-core run of 9,112 cycles; the one-core gain uses no additional PEs. Letting the host read and refill finished cores without a wave barrier gives 891 cycles (10.23×), and 12.10× on the 64-output-channel task, with identical hardware and transactions. All 36 runs are bit-exact. See the [RTL design](Part2_RTL/designs/multicore/fused/README.md) and [report](Part3_Verification/multicore/FUSED_REPORT.md). These are RTL cycles at a common assumed frequency: one-core out-of-context synthesis passes with essentially unchanged area, while two- and four-core synthesis reports a combinational-loop alert in the shared wrapper, present with the earlier sequencer as well, that must be removed before place-and-route.
- **BERT-tiny:** SST-2 82.45%, AG News 93.03%; 220 RTL matrix calls from 10 sentences compared 921,280 results with zero mismatches; see [mapping and evidence](Part1_Models/bert_tiny/README.md).
- **Single-array dataflow comparison (2026-12-06):** one 8×8 W4A4 array takes 4,916 / 3,244 / 5,996 cycles for WS / OS in-place / OS tap-wise on the same 32-output-channel convolution. OS in-place reaches 1.5154× relative to the matched WS schedule; OS tap-wise takes 21.97% more cycles. All packed-data writes and final reads are included. See the [dataflow report](Part3_Verification/dataflow/PERFORMANCE_REPORT.md) for scheduling and measurement boundaries; these cycles use a separate baseline from the multicore experiment.
- **Differential frames:** four frames use 5 array passes instead of 8, with 118,896 → 75,402 scheduling cycles on the archived case; see [differential processing](docs/part8/README.md).

Baseline A and the team baseline B are different implementations. Team extensions compare against baseline B (67.91 MHz), not baseline A. Power estimates, timing, RTL cycle counts and board observations retain their original conditions and scopes.

The AX7020 results and Quartus frequencies belong to the designs named in each entry. They do not establish the operating frequency or power of the autonomous or fused sequencers.

## Run locally

Run from the repository root. Python is required; RTL simulation additionally needs Icarus Verilog (`iverilog`, `vvp`) or the documented Vivado 2018.3 tools. Datasets and checkpoints are prepared separately. Checked-in small vectors support RTL testing without retraining.

```bash
# Check integrated source provenance and filelists
python -B Part3_Verification/run_design.py --design team_baseline --check-only

# Run one architecture; also supports output_stationary and multicore
python -B Part3_Verification/run_design.py --design team_baseline

# Measure 1/2/4-core scaling on identical convolution workloads
python -B Part3_Verification/multicore/run_perf.py

# Repeat the same workloads with autonomous per-core RTL control
python -B Part3_Verification/multicore/run_autonomous.py

# Repeat them with the fused per-core schedule
python -B Part3_Verification/multicore/run_fused.py

# Compare WS and both OS schedules on one 8x8 array
python -B Part3_Verification/dataflow/run_compare.py

# Prepare differential vectors and compile/check its testbench
python -B Part3_Verification/run_design.py --design differential --prepare-only

# Independent reference and input-validation tests
python -B -m unittest discover -s Part3_Verification/tests -v
python -B -m unittest Part2_RTL.tests.test_source_inputs Part4_FPGA.tests.test_prepare_course_quartus -v

# Existing baseline A RTL suite: provide your Vivado bin directory
python -B Part3_Verification/run.py --vivado-bin /path/to/Vivado/2018.3/bin

# Streaming array and padding-skip regression (select your Icarus executables)
python -B Part3_Verification/pipelined/scripts/run_alpha2.py --iverilog /path/to/iverilog --vvp /path/to/vvp

# Check baseline A AX7020 build inputs without synthesis or board programming
python -B Part4_FPGA/ax7020/scripts/run_build.py --check-only

# BERT mapping, schedule and small RTL tests
python -B -m unittest discover -s Part1_Models/bert_tiny/tests -v

# Validate baseline Quartus package inputs; does not run synthesis
python -B -m Part4_FPGA.scripts.prepare_course_quartus --check-only
```

See the [Part2](Part2_RTL/README.md), [Part3](Part3_Verification/README.md), [BERT](Part1_Models/bert_tiny/README.md) and [FPGA](Part4_FPGA/README.md) guides for dependencies and detailed commands. Windows/ieng6 setup is in [IENG6_WORKFLOW.md](docs/IENG6_WORKFLOW.md).

## Reports and collaboration

- [Directory and dependency guide](README_STRUCTURE.md)
- [Project file audit and Part5 report relocation](docs/integration/PROJECT_FILE_AUDIT.md)
- [Extension migration and validation](docs/integration/EXTENSIONS_REORGANIZATION.md)
- [Integration record](docs/integration/REORGANIZATION.md) and [source attribution](docs/integration/SOURCES.md)
- [Project status and historical acceptance records](PROJECT_STATUS.md)
- [Report drafts](Part5_Presentation_Report/README.md): PDF/LaTeX and Word have different revision dates.
- [Original team repository](https://github.com/CreamPumpkinCat/ece284-final-project)

This personal repository is maintained directly on `main`, as requested by its owner. Commit source, configuration, small inputs and selected evidence; keep datasets, checkpoints and generated EDA workspaces out of Git. Resume claims should identify the actual contribution and its corresponding evidence.
