# ECE 284 Final Project: VGG16 on an 8x8 Systolic Array

Train a 4-bit VGG16 in PyTorch, map an 8-input/8-output convolution onto a Verilog systolic array, verify its integer results, and implement the corelet on a Cyclone IV GX FPGA. The course requirements are in [project_requirement.md](project_requirement.md).

Last updated: `2026-11-26T16:30:14-08:00` (America/Los_Angeles).

> **Branch `output_stationary`.** Steps 2-4 here use an output-stationary systolic array: partial sums stay in the PEs, activations enter from the west through L0, and weights enter from the north through IFIFO. `main` holds the weight-stationary version. Step 1 is shared. Step 5 has not been run for this branch's corelet.

## Current Status

- Part 1 software provides one workflow: randomly initialized W4A4 QAT trained with CIFAR-10 class labels, followed by accuracy evaluation and target-layer export.
- The target is fixed at `features.27`, with 8 input and 8 output channels. Its following BatchNorm is replaced by `Identity`; adjacent convolution channels are adapted accordingly.
- The completed local Part 1 run records 200 CUDA epochs, 92.10% best validation accuracy, 91.57% official test accuracy (9,157/10,000), and target-layer recovery error `2.394651303916362e-7` from the same selected checkpoint. These existing training results were not rerun during hardware implementation. The earlier [part1_validation.json](docs/results/part1_validation.json) remains a historical synthetic software-check record.
- Parts 2/3 use a full core/corelet built around an output-stationary 8x8 array (rows are output pixels, columns are output channels) and a completed copy of the course testbench template, preserving its 34-bit control interface and registered controls. Weights use the template's IFIFO bits; a `psum_shift` sideband unloads the array. The testbench runs two schedules on the same hardware: in-place (the PEs accumulate all nine kernel positions; no SFU accumulation) and tap-wise (unload per kernel position and accumulate in the SFU, covering all seven course stages). The weight-stationary array and the command-based version remain as a supplemental regression. See the [current RTL/interface guide](docs/design/part2_rtl.md).
- Part 4 passes for the selected checkpoint's CIFAR-10 validation image 0 in both schedules: all 128 final SRAM outputs exactly match the exported expected integers, with zero error and byte-identical files. The real case takes 1,056 testbench cycles and 32 psum-SRAM writes in place, and 2,320 cycles and 176 writes tap-wise; the weight-stationary core on `main` recorded 3,430 cycles. See the [simulation report](docs/results/part3_part4_simulation_report.md) and [full measured results](docs/results/part3_part4_validation.json). The final course report remains pending.
- Part 5 is **not measured for this branch**. The figures below were measured on `main` for the weight-stationary corelet and are kept for reference only. The package check for this branch's corelet passes (9 RTL files, 848 virtual pins, 327 toggled input bits), so the flow is ready to run. On `main`, the Quartus Prime 19.1 flow in `fpga/` compiled `corelet` for EP4CGX150DF31I7AD in run `run-20261122T223701Z-ae4aa5` (Quartus Prime 19.1.0 Build 670 Lite, 0 errors, 45 warnings). Results:
  - Fmax 67.91 MHz in the slowest timing model, Slow 1200mV 100C. The supplementary register-to-register Fmax is 80.33 MHz.
  - Total thermal power 184.76 mW at 20% input activity and the 50 MHz constraint clock: core dynamic 55.71 mW, core static 119.01 mW, I/O 10.04 mW. Confidence is Low because the estimate is vectorless.
  - Resources: 6,200 logic elements, 3,043 registers, 18,432 memory bits in 9 M9Ks, 0 embedded multipliers, 1 pin plus 845 virtual pins.

  See the [Part 5 guide](docs/design/part5_fpga.md#measured-results-run-20261122t223701z-ae4aa5) and the [run summary](docs/results/part5/run-20261122T223701Z-ae4aa5/summary.md).
- The existing [environment check](setup/environment-check.json) records basic PyTorch CPU/MPS success. It does not establish project acceptance.
- The project is versioned in the private [GitHub repository](https://github.com/CreamPumpkinCat/ece284-final-project). Use `git log -1` and `git status` to inspect the checked-out version and local changes. The QAT implementation and server handoff were published in commit [`a7f4d74`](https://github.com/CreamPumpkinCat/ece284-final-project/commit/a7f4d749327d9126f07923a659111c0ac631e0c0); a fresh GitHub clone verified all 208 versioned files and reference snapshots. Later documentation commits record upload verification.

## Handoff to a Server Agent

Read this README, [project_requirement.md](project_requirement.md), the [QAT experiment guide](docs/design/qat_experiments.md), and the newest [CHANGELOG](CHANGELOG.md) entries before continuing. The current workflow is from-scratch, label-supervised W4A4 QAT. Historical log entries describing FP32 training, fine-tuning, or teachers describe removed functionality; the current code and single `configs/qat_w4a4.json` configuration implement the agreed scope.

On this branch the Quartus flow has not been run: the measured Part 5 results in the [Part 5 guide](docs/design/part5_fpga.md) belong to the weight-stationary corelet on `main`. The remaining milestones here are Step 5 for the output-stationary corelet and the course report. Read the [RTL/interface guide](docs/design/part2_rtl.md) and [Part 3/4 simulation report](docs/results/part3_part4_simulation_report.md) before changing scheduling. The primary testbench completes the actual 2025 course template for the output-stationary core; generated and real trained-model vectors pass in both schedules. `hardware/tb/core_tb_fa.v` and `hardware/tb/core_tb_template.v` are weight-stationary testbench variants uploaded on `main`; they are not part of the regression and have not been ported to this core. Original reference files remain unchanged. The server's existing training environment is `my_torch_env`, as confirmed by the user; the original Mac environment remains `ece284`.

Use the [Linux/CUDA environment instructions](ENVIRONMENT_SETUP.md#linuxcuda-server-setup) and [server cloning instructions](docs/design/git_workflow.md#9-clone-on-a-server). The macOS package snapshot and Apple-specific check script do not validate a Linux server. Run Python modules and root-project Git commands from the cloned project root.

Cloning includes source, configuration, documentation, reference files, and version history. Dataset contents, training checkpoints, large run outputs, and the `/private/tmp` validation artifacts are absent from the repository. Download CIFAR-10 on the server and create a fresh run directory. Reference files are ordinary snapshots and need no submodule initialization. Keep project-file text in English, maintain README and CHANGELOG, and preserve all reference snapshots.

## Project Structure

The tree shows implemented software and RTL plus the remaining directory skeleton. Reference contents, local Git metadata, generated fixtures, caches, and `.gitkeep` markers are abbreviated or omitted.

```text
final_project/
├── project_requirement.md       # Course requirements
├── README.md                    # Current structure, status, and commands
├── CHANGELOG.md                 # Timestamped change history
├── .gitattributes
├── .gitignore
├── environment.yml
├── ENVIRONMENT_SETUP.md
├── .vscode/
│   └── tasks.json              # Generated RTL tests and real Parts 3/4 replay
├── scripts/
│   └── check_pytorch.py
├── setup/
│   ├── environment-check.json
│   └── environment-resolved.yml
├── references/
│   ├── README.md                # Source revisions and local modifications
│   ├── ece284fa25/              # Newly supplied HW5-HW7/project references
│   ├── ece284fa26/
│   ├── homework1/
│   ├── homework2/
│   ├── homework3/
│   └── homework4/
├── configs/
│   └── qat_w4a4.json            # The from-scratch QAT experiment
├── software/                    # step 1 model training
│   ├── __init__.py
│   ├── models/
│   │   ├── __init__.py
│   │   └── vgg.py               # Fixed squeezed W4A4 VGG16
│   ├── quantization/
│   │   ├── __init__.py
│   │   └── uniform.py           # Learned steps and integer encoding
│   ├── training/
│   │   ├── __init__.py
│   │   ├── common.py            # Checkpoints, devices, and shared helpers
│   │   ├── data.py              # CIFAR-10 download, splits, and transforms
│   │   ├── train.py             # Label-supervised QAT and resume
│   │   └── evaluate.py          # Validation/test accuracy
│   └── export/
│       ├── __init__.py
│       └── export_layer.py      # Hook capture and integer vectors
├── hardware/                    # part 2 RTL; part 3 & 4 validation
│   ├── rtl/
│   │   ├── core.v             # Full simulation core including SRAMs
│   │   ├── corelet.v          # Output-stationary cycle-control datapath; FPGA top
│   │   ├── command_core.v     # Preserved supplemental command interface
│   │   ├── command_corelet.v  # (weight stationary)
│   │   ├── core_commands.vh   # Supplemental command opcodes
│   │   ├── pe/                # mac.v, os_mac_tile.v; mac_tile.v (weight stationary)
│   │   ├── array/             # os_mac_array.v; mac_array.v (weight stationary)
│   │   ├── buffers/           # fifo_sync.v, l0.v, ififo.v, ofifo.v
│   │   ├── sfu/               # sfu.v
│   │   └── memory/            # HW7 32-bit and 128-bit SRAM models
│   ├── tb/
│   │   ├── core_tb.v          # Completed course template; primary testbench
│   │   ├── command_core_tb.v  # Supplemental regression
│   │   ├── generate_vectors.py
│   │   ├── prepare_trained_vectors.py
│   │   ├── run_sim.py
│   │   ├── vectors/           # Seven deterministic convolution cases
│   │   └── unit/              # Array, control-rule, and FIFO/SFU scoreboards
│   └── filelists/             # core.f and SRAM-free corelet.f
├── verification/
│   ├── __init__.py
│   ├── golden/
│   │   ├── __init__.py
│   │   └── integer_conv2d.py    # Independent NumPy integer reference
│   ├── checks/
│   └── tests/
│       ├── test_qat.py
│       ├── test_training.py
│       └── test_prepare_course_quartus.py  # Part 5 package/report checks
├── fpga/                      # part 5 fpga
│   ├── __init__.py
│   ├── quartus/
│   │   ├── compile.tcl          # Quartus 19.1 map/fit/sta/pow entry point
│   │   └── reg2reg_sta.tcl      # Supplementary register-to-register STA
│   ├── constraints/
│   │   └── corelet.sdc          # Clock and I/O-delay template
│   └── scripts/
│       ├── __init__.py
│       ├── prepare_course_quartus.py  # Self-contained Quartus package
│       └── summarize_quartus.py       # Report values -> docs/results/part5
├── data/                       # Downloaded datasets
├── artifacts/
│   ├── runs/                   # Per-run weights, configuration, and metrics
│   ├── vectors/                # Exported verification cases
│   ├── sim/                    # RTL binaries, logs, results, and waveforms
│   └── fpga/                   # Quartus packages and full project databases
└── docs/
    ├── design/
    │   ├── git_workflow.md
    │   ├── part2_rtl.md
    │   ├── part5_fpga.md       # Quartus flow, 20% activity, expected warnings
    │   └── qat_experiments.md
    ├── results/
    │   ├── part1_validation.json
    │   ├── part2_validation.json
    │   ├── part3_part4_validation.json
    │   ├── part3_part4_simulation_report.md
    │   ├── part4/             # Actual outputs and provenance evidence
    │   └── part5/             # Per-run Quartus summaries (created by the summarizer)
    └── report/
```

[core.v](hardware/rtl/core.v) connects the scratchpad SRAMs and [corelet.v](hardware/rtl/corelet.v). The corelet contains the output-stationary array, L0, IFIFO, OFIFO, SFU, and controller and is the FPGA synthesis top. [core_tb.v](hardware/tb/core_tb.v) controls and checks the execution stages through public ports only.

## Run Part 1

Run the following commands from the project root. On this server use the existing `my_torch_env`; on the original Mac use `ece284`. A new installation can use `conda env create --file environment.yml`; see [ENVIRONMENT_SETUP.md](ENVIRONMENT_SETUP.md).

```bash
conda activate my_torch_env
```

1. Download CIFAR-10 and verify the dataset split:

```bash
python -m software.training.data --data-root data --download
```

2. Train the squeezed W4A4 model from random initialization using the dataset labels:

```bash
python -m software.training.train --config configs/qat_w4a4.json \
  --data-root data --device auto --run-dir artifacts/runs/qat_w4a4
```

3. Evaluate the validation-selected checkpoint on the complete official test set:

```bash
python -m software.training.evaluate \
  --checkpoint artifacts/runs/qat_w4a4/best.pt \
  --data-root data --split test --device auto --require-accuracy \
  --output artifacts/runs/qat_w4a4/final_test.json
```

The training configuration uses 200 epochs, batch size 128, SGD at initial learning rate 0.04, five warmup epochs, and cosine decay. This is an experiment plan; its final accuracy must be measured. `auto` selects CUDA, MPS, or CPU in that order. The [experiment guide](docs/design/qat_experiments.md) explains the model, quantization, split, and outputs.

Training uses a fixed 45,000/5,000 training/validation split. Validation selects `best.pt`; the official 10,000-image test set is reserved for final evaluation. `--require-accuracy` exits with status 2 unless a complete real-test evaluation of the squeezed W4A4 model achieves accuracy strictly greater than 90%. The result JSON records the measured accuracy and acceptance status.

Use a fresh output directory for a new run. After an interruption, continue the same saved plan with:

```bash
python -m software.training.train \
  --resume artifacts/runs/qat_w4a4/last.pt --device auto
```

Resume restores the latest model, optimizer, scheduler, random-number states, and data-loader state. It continues the original experiment rather than starting another training method.

## Export for Hardware Verification

After training, export a validation image and compare integer-recovered partial sums with the next convolution's pre-hook input:

```bash
python -m software.export.export_layer \
  --checkpoint artifacts/runs/qat_w4a4/best.pt \
  --data-root data --split validation --sample-index 0 \
  --output-dir artifacts/vectors/qat_w4a4_validation_0000
```

The CPU float32 comparison requires maximum absolute error strictly below `1e-5`. The case includes `input.txt`, `weight.txt`, post-ReLU `psum.txt`, intermediate partial sums, captured arrays, and `manifest.json`. Text files contain one signed decimal integer per line, with NCHW input/output and OIHW weight layouts. The manifest records scales, shapes, checksums, and comparison results. This software check and classification accuracy are separate requirements; later RTL verification must produce exact integer agreement.

For software regression checks without downloading a dataset:

```bash
python -m unittest discover -s verification/tests -v
```

## Run Parts 2-4 RTL Verification

To freshly generate Part 4's actual input/weight/expected-output files from the selected checkpoint:

```bash
conda run -n my_torch_env python -m software.export.export_layer \
  --checkpoint artifacts/runs/qat_w4a4/best.pt \
  --data-root data --split validation --sample-index 0 \
  --output-dir artifacts/vectors/part4_trained_validation_0000
```

Then run Python 3 plus the installed `iverilog`/`vvp` tools. The conversion and RTL runner do not require PyTorch:

```bash
python3 hardware/tb/run_sim.py --part4 --vcd
```

The VS Code task **Verify Parts 3 and 4** runs this command against the existing export. All 26 steps pass with zero compiler warnings. The primary course-template testbench runs every case in both schedules: seven generated cases check 1,792 lanes in place and 10,752 lanes tap-wise, and the real model case checks 256 and 1,536 lanes. In both schedules raw and post-ReLU outputs each match all 128 original expected integers exactly. The output-stationary array timing tests, 492 control-rule checks, 11,668 FIFO/SFU checks, and the preserved weight-stationary array and command regressions also pass. See the [detailed result record](docs/results/part3_part4_validation.json).

Logs and results are written under `artifacts/sim/part4/`. Omit `--vcd` for a smaller run; omit `--part4` for generated-only tests under `artifacts/sim/part2/`. Inspect the real case waveform with:

```bash
gtkwave artifacts/sim/part4/part4_core_tb.vcd            # in-place schedule
gtkwave artifacts/sim/part4/part4_core_tb_tap_wise.vcd   # tap-wise schedule
```

The [hardware guide](docs/design/part2_rtl.md) defines the dataflow, the course instruction bits, added controls, packing, SRAM latency, both schedules, and a comparison with the weight-stationary core. The [short report](docs/results/part3_part4_simulation_report.md) links the real input, weights, expected output, and actual SRAM output. This is target-layer verification on one documented real sample, not whole-network hardware execution.

## Run Part 5 Quartus Flow

Part 5 maps `corelet.v` onto `Cyclone IV GX EP4CGX150DF31I7AD` with Quartus Prime 19.1. On this branch that is the output-stationary corelet, which has not been compiled yet; the commands are unchanged. Check the inputs anywhere with Python 3.7 or newer:

```bash
python3 -B -m unittest -v verification.tests.test_prepare_course_quartus
python3 -B -m fpga.scripts.prepare_course_quartus --check-only
```

On the Quartus machine, generate a package, compile it, and summarize the reports:

```bash
python3 -B -m fpga.scripts.prepare_course_quartus     # -> artifacts/fpga/run-<utc>-<id>/
cd artifacts/fpga/run-<id> && quartus_sh -t compile.tcl > compile.log 2>&1
quartus_sta -t reg2reg_sta.tcl > reg2reg.log 2>&1      # optional register-to-register view
cd - && python3 -B -m fpga.scripts.summarize_quartus artifacts/fpga/run-<id>
```

The summary lands in `docs/results/part5/run-<id>/`; the full Quartus project stays under the ignored `artifacts/fpga/`. Report the Fmax of the slowest timing model and the total thermal power. The [Part 5 guide](docs/design/part5_fpga.md) explains the 20 ns budget clock, virtual pins, the per-bit meaning of 20% input activity, the ieng6 tool paths, and the warnings to expect.

## Remaining Project Work

- Run Step 5 for this branch's output-stationary corelet and record its frequency, power, and resources next to the weight-stationary figures of run `run-20261122T223701Z-ae4aa5` on `main` (67.91 MHz in Slow 1200mV 100C and 184.76 mW total thermal power at 20% input activity, with Low power-estimation confidence).
- Prepare the report with work completed, observations, and inferences. The normal limit is four pages, or five for a predominantly graphical report.

## Version Control and Documentation

The private remote is `https://github.com/CreamPumpkinCat/ece284-final-project.git`, and `main` tracks `origin/main`. The repository-local author is `CreamPumpkinCat <163966003+CreamPumpkinCat@users.noreply.github.com>`; GitHub CLI authentication is configured. See the [Git workflow guide](docs/design/git_workflow.md) for committing and uploading changes.

Reference repositories are preserved as ordinary file snapshots, with their local Git metadata retained. Their source revisions and local modifications are documented in [references/README.md](references/README.md). Runtime datasets, checkpoints, and large build outputs are excluded according to `.gitignore`.

All project-file text must use English, including documentation, comments, logs, notebook prose, and displayed messages. Conversation with the user may use Chinese. Maintain this README and [CHANGELOG.md](CHANGELOG.md) whenever files, structure, commands, or verified results change. Log the actual date, time, and UTC offset in `America/Los_Angeles`; preserve historical entries and distinguish plans from measured results.
