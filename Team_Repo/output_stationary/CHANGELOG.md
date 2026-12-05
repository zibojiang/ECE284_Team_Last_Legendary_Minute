# Project Changelog

Record every actual project change and its time. Use `America/Los_Angeles` and ISO 8601 timestamps with UTC offsets. Add new entries at the top and preserve historical entries. All project-file text must be written in English.

Each logical change records its time, affected paths, changes, validation, and remaining work or limitations. Updates to the README and this log belong to the same entry; do not create recursive entries for updating the log itself.

## 2026-11-26T16:30:14-08:00 - Implement the output-stationary core for Steps 2-4 on branch `output_stationary`

### Changes

- Discard the uncommitted edits found on this branch (`core.v`, `corelet.v`, and both filelists referenced `os_mac_tile.v` and `os_mac_array.v`, which existed nowhere), then implement the output-stationary version of Steps 2-4. Step 1 is reused; Step 5 is left to other collaborators.
- Add `hardware/rtl/pe/os_mac_tile.v` and `hardware/rtl/array/os_mac_array.v`. Array rows are output pixels and columns are output channels. Each PE keeps its partial sum, adds `activation * weight` per token, forwards the activation east and the weight south, and shifts its sum south on request. The array delays activation row `r` by `r` cycles and weight column `c` by `c` cycles. `mac.v` is reused unchanged.
- Add `hardware/rtl/buffers/ififo.v`, the weight-vector FIFO for the array's north edge.
- Rewrite `hardware/rtl/corelet.v` and `hardware/rtl/core.v` around the new array. `inst[5:4]` are now IFIFO push/pop, `inst[1]` launches a token and requires both the L0 and the IFIFO pop, and `inst[0]` (weight-stationary kernel load) is reserved. New ports: input `psum_shift`, outputs `ififo_ready` and `ififo_full`. `FIFO_DEPTH` defaults to 16 instead of 64. The corelet refuses and flags malformed cycles, including execute inside an unload and a shift while busy or into a full OFIFO.
- Rewrite `hardware/tb/core_tb.v` from the course template for this dataflow, with two schedules on the same hardware: in-place (default; the PEs accumulate all nine kernel positions and the SFU only applies ReLU) and tap-wise (`+TAPWISE`; unload per kernel position and accumulate in the SFU, covering all seven course stages). It counts tokens, shifts, SRAM accesses, and readback-check cycles.
- Change the course-format fixtures in `hardware/tb/generate_vectors.py` to the output-stationary layout: `activation_tile0.txt` and `activation_tile1.txt` (72 token words per pixel tile), transposed per-kernel weight files, 144-word `kernel_psum.txt`, and `acc_addr.txt` with addresses `16*tap+pixel`. The generator replays the packed token stream and requires it to equal direct scalar convolution. `out.txt`, `relu.txt`, and all hexadecimal fixtures are byte-identical to before. Regenerate `hardware/tb/vectors/` (142 files). Update `hardware/tb/prepare_trained_vectors.py` to the new kernel-partial addresses.
- Add `hardware/tb/unit/os_mac_array_tb.v` (arithmetic, skew timing, bubbles, signed extremes, reset, exact busy lifetime; 8x8, 3x5, 1x1) and `hardware/tb/unit/core_control_tb.v` (malformed cycles are refused and consume nothing). Add IFIFO checks to `hardware/tb/unit/buffers_sfu_tb.v`.
- Update `hardware/tb/run_sim.py` to run the new unit tests and both schedules for generated and trained vectors, and to record per-schedule results. Add the three new RTL files to `hardware/filelists/core.f` and `corelet.f`.
- Keep the weight-stationary `mac_array.v`, `mac_tile.v`, their unit test, and the supplemental `command_core*` regression unchanged; only that regression still uses them.
- Update `verification/tests/test_prepare_course_quartus.py` to this branch's corelet (19 ports, 9-file closure, 848 virtual-pin bits, 327 toggled input bits). No change to `fpga/`.
- Rewrite `docs/design/part2_rtl.md` and `docs/results/part3_part4_simulation_report.md` for this branch; replace `docs/results/part3_part4_validation.json` and the evidence in `docs/results/part4/` with this run's outputs (adding the tap-wise log and actual outputs). Add a branch note to `docs/design/part5_fpga.md`. Update README status, structure, commands, and remaining work.

### Validation

- `python3 hardware/tb/run_sim.py --part4 --vcd` (Icarus Verilog 14.0 devel, Verilog-2005, `-Wall`): all 26 steps pass with zero compiler warnings, recorded at `2026-11-26T01:27:45-08:00`.
- Real trained case (`features.27`, CIFAR-10 validation image 0): in both schedules all 128 raw and all 128 post-ReLU integers read back from psum SRAM match `psum_raw.txt` and `psum.txt` with zero error; the files are byte-identical (final-output SHA256 `68ba95d8a3d758a7eaed0f85230e0e3728cbeccebe97ae68c94fbfe378165c5d`, the same as on `main`). In-place: 256 lane checks, 1,056 testbench cycles (96 of them readback checks), 32 psum-SRAM writes. Tap-wise: 1,536 lane checks, 2,320 cycles (528 readback), 176 psum-SRAM writes.
- Seven generated cases: 1,792 lane checks in place and 10,752 tap-wise, zero mismatches.
- `os_mac_array_tb`: 8x8, 3x5, 1x1 pass (295 tokens, eight unloads each). `core_control_tb`: 492 checks, 11 malformed cycles refused. `buffers_sfu_tb`: 11,668 checks. The weight-stationary array tests and `command_core_tb` (10,400 lanes) still pass.
- Mutation checks, run on scratch copies and not kept: seven array/PE faults, four system faults, and nine removed corelet guards. All were detected except one array mutation that is functionally equivalent (forwarding operands without a token). One guard removal (shift into a full OFIFO) initially survived; the control test was strengthened and now detects it.
- `python3 -B -m fpga.scripts.prepare_course_quartus --check-only` reports 9 RTL files (`mac.v os_mac_tile.v os_mac_array.v fifo_sync.v l0.v ififo.v ofifo.v sfu.v corelet.v`), 848 virtual-pin bits, and 327 input bits at 20% toggle. `python3 -B -m unittest verification.tests.test_prepare_course_quartus`: all 18 tests pass.
- Yosys 0.64 (open-source; not a Quartus result) on the corelet closure: `hierarchy -check`, `proc`, `check -assert`, and generic `synth` report 0 problems and no latches; 19 ports, 849 port bits.
- Before the change, the committed weight-stationary regression was rerun from a clean export of `6e821d3` and passed all 16 steps (3,430 cycles on the trained case).

### Scope

- Step 5 is not done for this branch: no Quartus run, frequency, power, or resource figure exists for the output-stationary corelet. The Part 5 figures in README and `docs/design/part5_fpga.md` belong to the weight-stationary corelet on `main`.
- The weight-stationary cycle split and access counts quoted in `docs/design/part2_rtl.md` are derived from the structure of `main`'s testbench, not instrumented; only its 3,430-cycle total is measured. Both designs use template-style controllers with conservative waits.
- `hardware/tb/core_tb_fa.v` and `hardware/tb/core_tb_template.v` (weight-stationary testbench variants uploaded on `main`, outside the regression) are untouched and do not work with this core.
- The `software.*` unit tests were not rerun; no file under `software/` changed. The layer export was not regenerated; its hashes were verified against the checkpoint.
- The Part 2 differential video-frame requirement of the updated course description is not addressed.

## 2026-11-22T17:25:20-08:00 - Measure and document the Part 5 Quartus results for corelet

### Changes

- Add the official Part 5 summary `docs/results/part5/run-20261122T223701Z-ae4aa5/`, written by `fpga.scripts.summarize_quartus`. It contains `summary.md`, `summary.json`, and `reports/` with the Quartus summaries, `flow.rpt`, report excerpts, `warnings.txt`, the complete `compile.log`, and the `reg2reg/` timing files. The package was generated fresh by `fpga.scripts.prepare_course_quartus` and compiled once on ieng6 with Quartus Prime 19.1.0 Build 670 Lite.
- Update `docs/design/part5_fpga.md`:
  - Status now reads measured, and a new Measured Results section gives the timing per model, worst paths, register-to-register Fmax, resources, power, settings, and input-activity check.
  - A run-history note explains the rerun, and a Flow caution says to start the compile only once per package.
  - The warning table now has observed counts, and the Warning 10230 and 276020 analyses are added.
  - The provenance section is renamed Package Design and Pre-Quartus Checks and describes only this repository's package.
- Update README: Part 5 status, the stale "Quartus results pending" clause in the Part 4 bullet, the handoff milestone, and remaining work. Update the stale Part 5 pointer in `docs/design/part2_rtl.md`.
- Reword three comments in `fpga/`: `fpga/constraints/corelet.sdc` and `fpga/scripts/prepare_course_quartus.py` now call the 20 ns clock a fixed comparison budget, and `fpga/quartus/compile.tcl` now introduces its notes as the Quartus 19.1 behavior the flow relies on. No command, constraint, or value changes.

### Validation

- Run checks for `run-20261122T223701Z-ae4aa5`:
  - Exactly one `quartus_sh` process ran. `compile.exit.txt` = 0, and the run took 2026-11-22T22:37:05Z to 22:39:22Z.
  - `compile.log` is plain ASCII. It contains one Quartus Prime Shell session, six Processing started/ended pairs, no `Refusing to reuse` or `COURSE_CORELET_ERROR`, "Full Compilation was successful. 0 errors, 45 warnings", and `COURSE_CORELET_FLOW_COMPLETE_REPORT_REVIEW_REQUIRED`.
  - `reg2reg.exit.txt` = 0.
- Rerun reason: the compile command ran twice in each of the earlier packages. `run-20261122T221437Z-52160c` holds only the refusal. In `run-20261122T222154Z-e577b4`, the reports came from one run, but `compile.log` starts with the second invocation's refusal followed by 210,300 NUL bytes. Neither run's results are used or committed.
- Rerun agreement with `e577b4`: both have the same Git HEAD `948c95e` and byte-identical package inputs with `SEED 1`. `summary.md` differs only in the run ID and flow time. `warnings.txt` and the reg2reg files are identical after run-ID normalization. The full map/fit/sta/pow reports differ only in elapsed times and processor-usage percentages. From byte 214,005 onward the two compile logs differ only in one Fitter timing-analysis duration.
- Timing:
  - Slow 1200mV 100C: Fmax 67.91 MHz (restricted 67.91 MHz), setup slack 5.274 ns, hold slack 0.280 ns.
  - Slow 1200mV -40C: Fmax 73.86 MHz, setup 6.460 ns, hold 0.286 ns.
  - Fast 1200mV -40C: no Fmax panel, setup 11.541 ns, hold 0.103 ns.
  - The worst setup paths end at the virtual output `array_busy`.
  - Register-to-register Fmax: 80.33, 90.64, and 164.91 MHz.
- Resources: 6,200 / 149,760 LEs, 3,043 registers, 18,432 memory bits in 9 / 720 M9Ks, 0 / 720 embedded 9-bit multipliers (64 `lpm_mult` built in logic), 1 / 508 pins, and 845 virtual pins.
- Power: 184.76 mW total thermal, made up of core dynamic 55.71 mW, core static 119.01 mW, and I/O 10.04 mW. Confidence is Low (vectorless), at the 50.00 MHz clock domain.
- Input activity: all 326 assigned bits are present in the `.qsf`. The 304 reported bits are all "Node assignment" at 10.000 Mtransitions/s and probability 0.500. The 22 absent bits are exactly `inst[17:7]` and `inst[30:20]`, matching the 22 Warning 215008 messages. `reset` shows 0/0. `clk` shows 100.000 Mtransitions/s and 0.500 from the SDC clock, with no POWER assignment in the `.qsf`.
- Warnings traced to RTL:
  - The 8 Warning 10230 messages come from `hardware/rtl/pe/mac_tile.v:32`. They are lossless truncations of `COL_INDEX` 0..7 to `COL_W` = 3 bits.
  - The 9 Warning 276020 messages come from the `fifo_sync.v` storage of the 8 OFIFO lanes and the L0 FIFO. Each is inferred as a 64 x 32 M9K with bypass logic that preserves the RTL read-during-write behavior.
  - Neither indicates a functional problem.
- After the `fpga/` comment edits, `python3.11 -B -m unittest verification.tests.test_prepare_course_quartus` passes all 18 tests. `python3.11 -B -m fpga.scripts.prepare_course_quartus --check-only` reports the same inputs: top `corelet`, 8 RTL files, 845 virtual-pin bits, 326 toggled bits, 1 inactive input.

### Scope

- No RTL or test file is changed, and only comments change in `fpga/`. The committed run was made at Git HEAD `948c95e`, before the comment edits. Its verbatim `reports/compile.tcl` and `reports/corelet.sdc` copies therefore keep the earlier comment text. Generated packages under `artifacts/fpga/` stay ignored, and the superseded `e577b4` summary is not versioned.
- The power estimate is vectorless (Low confidence) and uses the 50 MHz constraint clock, not the Fmax. The official Fmax is limited by the register-to-virtual-output path to `array_busy` under the 2 ns output budget. The register-to-register figure is supplementary.
- The additional contribution and the final course report remain pending.

## 2026-11-22T13:27:32-08:00 - Integrate the Part 5 Quartus flow for corelet

### Changes

- Port the team's Part 5 Quartus Prime 19.1 flow (team repository `Part5_FPGA`) into `fpga/`: `fpga/quartus/compile.tcl`, `fpga/quartus/reg2reg_sta.tcl`, `fpga/constraints/corelet.sdc`, `fpga/scripts/prepare_course_quartus.py`, and `fpga/scripts/summarize_quartus.py`, with `fpga/__init__.py` and `fpga/scripts/__init__.py` for module execution.
- Adapt the package generator to this repository: read `hardware/filelists/corelet.f` and `hardware/rtl/corelet.v`, write packages to the ignored `artifacts/fpga/`, and summaries to `docs/results/part5/`. Compute the instantiation closure of `corelet` instead of copying the whole filelist, so the supplemental `command_corelet.v` and its `` `include "core_commands.vh"`` stay out of the Quartus project. The manifest records both the closure and the exclusion. Reject `` `include`` inside the closure.
- Copy `reg2reg_sta.tcl` into every package automatically. Run the read-only Git provenance queries with `GIT_OPTIONAL_LOCKS=0`. Record the RTL closure and sources in the run summary.
- Add `verification/tests/test_prepare_course_quartus.py` (18 standard-library tests) for this corelet's 16 ports, closure computation, template validation, package contents, and report parsing.
- Add `docs/design/part5_fpga.md`, describing the mapped ports, the 20 ns budget clock and I/O delays, the per-bit meaning of 20% input activity, the expected pruning of the 22 SRAM-address `inst` bits, the ieng6 commands, expected warnings, and provenance. Update README status, structure, commands, and remaining work, and point `docs/design/part2_rtl.md` to the new guide.

### Validation

- `python3 -B -m fpga.scripts.prepare_course_quartus --check-only` reports top `corelet`, part `EP4CGX150DF31I7AD`, 8 RTL files (`mac.v mac_tile.v mac_array.v fifo_sync.v l0.v ofifo.v sfu.v corelet.v`), 845 virtual-pin bits, 326 input bits at 20% toggle, 1 inactive input (`reset`), and the excluded `hardware/rtl/command_corelet.v`.
- `python3 -B -m unittest -v verification.tests.test_prepare_course_quartus`: all 18 tests pass (Python 3.13 cloud workspace and Python 3.10 on the CRLF Windows working tree).
- A generated package was checked with Yosys 0.71 (open-source; not a Quartus result): `hierarchy -check -top corelet`, `proc`, and `check -assert` report 0 problems and no latches; generic synthesis reports 846 port bits, 64 multiply-accumulate cells, and 9 inferred memories.

### Scope

- No Quartus run has been executed for this repository's corelet. Device utilization, slow-corner Fmax, and power at 20% input activity remain unmeasured. The team repository's earlier run mapped a different corelet (16-bit psums and other ports), so its numbers are not carried over.
- No Git commit or push is performed in this change.

## 2026-11-01T14:10:13-08:00 - Complete the actual course template and verify trained Part 4 vectors

### Changes

- Correct the earlier approach: the initial primary testbench reused only the course's stage flow. Complete `hardware/tb/core_tb.v` from the actual 2025 template, preserving its instruction-bit assignments, external registered controls, manual clock, 36-position padded activation scan, weight address 1024, per-kernel reset/load/execute/OFIFO loops, binary file conventions, and accumulation-address file.
- Replace the primary core/corelet command interface with direct course cycle controls. Add explicit SFU clear/ReLU/writeback selection and public SRAM readback/status ports; keep IFIFO bits zero. Preserve the prior implementation under `command_core.v`, `command_corelet.v`, and `command_core_tb.v` solely for supplemental regression.
- Complete missing template functionality: all exercise blocks, the accumulation file open, all nine shifted PMEM reads per output, accumulated-result writeback, separate ReLU writeback, strict comparisons, and actual-output capture from public SRAM readback.
- Extend the independent generator with course binary vectors and a reusable scalar tensor conversion. Add `prepare_trained_vectors.py` to verify checkpoint/evaluation/export hashes and map NCHW/OIHW decimal exports into the template's padded scan and address-gather format.
- Use the user-confirmed `my_torch_env` to freshly export `artifacts/runs/qat_w4a4/best.pt` on CPU for CIFAR-10 validation index 0. Preserve input.txt, weight.txt, psum.txt, raw/kernel psums, hook arrays, and manifest in `artifacts/vectors/part4_trained_validation_0000/`. No retraining or dataset download is performed.
- Add `--part4` to the runner and the VS Code task `Verify Parts 3 and 4`. Update README, environment handoff, and RTL documentation. Add the requested simulation report and archive measured results, actual integer outputs, provenance, and the trained simulation log under `docs/results/`.

### Validation

- The selected checkpoint SHA256 is `306e9d952b36503f23810e0760e843706d177d87db22bfab8d66bf78e5834367`, matching the existing full-test evaluation (91.57%) and fresh export. CPU float32 recovery error is `2.394651303916362e-7`, below `1e-5`.
- Independently recompute and match 128 raw results, 128 ReLU results, and 1,152 exported kernel partials before packing course vectors. Check all eight exported-artifact hashes and checkpoint identity.
- Execute `python3 hardware/tb/run_sim.py --part4 --vcd`: all 16 generation/compile/simulation steps pass with zero compiler warnings. Regenerate 135 synthetic fixture/metadata files with byte-for-byte agreement.
- The course-template testbench passes seven generated cases with 20,832 lane comparisons. The real checkpoint case executes all seven stages, passes 2,976 lane comparisons, and completes 3,430 controller cycles including reset/loading/readback overhead.
- The actual raw and post-ReLU SRAM output files each match all 128 expected integers with maximum integer error 0 and byte-identical files. Final output SHA256 is `68ba95d8a3d758a7eaed0f85230e0e3728cbeccebe97ae68c94fbfe378165c5d`.
- Supplemental command-interface tests, 8x8/3x5/1x1 array tests, and 10,606 FIFO/SFU checks remain passing. Original course template SHA256 remains `7bcfcba27477c9af0951851f964bc7d7cc68d40d8b440ce418601cb567229bf0`.

### Scope

- Part 3 staged execution and Part 4 exact target-layer verification pass for the documented real validation sample. Whole-network hardware execution, exhaustive image coverage, and Quartus/FPGA results are not claimed.
- Runtime binaries and waveforms remain ignored; source, small verification vectors, and report evidence are retained. No Git commit or push is performed in this change.

## 2026-11-01T13:44:10-08:00 - Implement Part 2 RTL and verify generated convolution vectors

### Changes

- Implement Verilog-2005 core/corelet hierarchy, unsigned-activation/signed-weight MACs, a pipelined weight-stationary array, vector L0, independent-column OFIFO, signed SFU accumulators, ReLU, and PMEM writeback selection.
- Integrate the newly supplied 2025 course HW7 behavioral memories as one 32-bit XMEM and two parallel 128-bit PMEM banks. Preserve reference files; project copies add only compilation directives and provenance comments around the original SRAM logic.
- Define a documented command/response controller with explicit read latency, weight-load fences, empty/full rejection, and output-slot reservation. Place row skew inside the array; omit IFIFO. Adapt the course testbench's seven-stage workflow to public commands rather than copying its unfinished control bus.
- Add an independent scalar Python vector generator, seven small deterministic fixture sets, public-port core testbench, array and FIFO/SFU unit scoreboards, filelists, regression runner, and the VS Code task `Verify Part 2 RTL`.
- Add `docs/design/part2_rtl.md` and archive the measured run in `docs/results/part2_validation.json`. Update README structure, commands, and current hardware status; ignore generated hardware build output. Existing local Part 1 records show 91.57% test accuracy and recovery error `2.394651303916362e-7`; training/evaluation were not rerun in this change.

### Validation

- Run `python3 hardware/tb/run_sim.py --vcd` using Icarus Verilog 14.0 development build. All 12 generation/compile/simulation steps pass with zero compiler warnings.
- Elaborate corelet without SRAM models or the full-core wrapper, confirming the intended FPGA hierarchy boundary at compile time.
- Regenerate all 37 vector/metadata files and require byte-for-byte agreement with the stored fixtures. Independent direct convolution and per-tap accumulation agree; full-range cases reach -7560 and +7560.
- Array tests check 82 execution vectors per configuration: 656 signed results for 8x8, 410 for 3x5, and 82 for 1x1, including exact valid/busy timing, bubbles, continuous inputs, reloads, and reset.
- FIFO/SFU tests pass 10,606 checks, including randomized queues, full/empty simultaneous operations, non-power-of-two and depth-one FIFOs, overflow rejection, staggered output lanes, signed arithmetic, and ReLU.
- Complete-core tests pass seven convolution cases and 10,400 lane comparisons, processing 8,562 commands with 10 expected error responses. Check each tap result, raw accumulation, ReLU writeback, 64-slot output capacity, FIFO reuse, and reset with preserved SRAM contents. No hierarchical testbench access is used.
- Generate `artifacts/sim/part2/core_tb.vcd` plus per-step logs and JSON results. VS Code has no registered test controller, so the configured Icarus regression task supplies the executed validation.

### Scope and remaining work

- Generated-vector tests establish the implemented RTL behavior; real trained-checkpoint vector replay remains a separate Part 4 task.
- No Quartus synthesis/place-and-route, FPGA timing/power, or additional-contribution result is claimed. The 32-bit psum choice matches the project's export convention; the original course template defaults to 16 bits.
- This implementation step does not commit or push Git history. The user's new 2025 reference snapshot is preserved as supplied.

## 2026-10-30T16:47:14-07:00 - Verify the latest implementation upload and server clone

### Completed synchronization

- Commit the reviewed QAT implementation and server handoff as `a7f4d749327d9126f07923a659111c0ac631e0c0` (`Implement from-scratch W4A4 QAT and document server workflow`). The commit changes 24 files, including 20 new implementation/configuration/test/documentation files.
- Push `main` to the existing private GitHub repository without force pushing. Verify GitHub `refs/heads/main` equals the local implementation commit and the working tree is clean immediately after that upload.
- Make a fresh authenticated GitHub clone at `/private/tmp/ece284-github-clone-check-2zu67r43/ece284-final-project`. Confirm its HEAD equals the uploaded commit, all 208 versioned paths match the source checkout, and its working tree is clean.
- Confirm all three course reference snapshots arrive as ordinary directories without nested Git metadata or submodule initialization. Check that the QAT training module and experiment guide are present.
- Update README and this log with the observed upload and clone results. This follow-up documentation commit records the successful implementation upload; it does not change training behavior or add experiment results.

### Scope

- Keep the repository private. Credentials, datasets, checkpoints, runtime outputs, and original nested Git histories are not uploaded.
- The server can clone the complete versioned project after its own authentication and follow the README handoff. No server installation, CUDA training, real-data accuracy evaluation, RTL simulation, or FPGA build has been executed in this synchronization step.

## 2026-10-30T16:45:37-07:00 - Prepare the latest QAT implementation for GitHub and server handoff

### Changes

- Review README, project requirements, QAT guide, change history, environment guide, Git workflow, and reference provenance for handoff to a server agent.
- Add a README reading order, accepted scope, next experiments, evidence boundaries, and the distinction between current implementation and removed historical training methods.
- Extend `ENVIRONMENT_SETUP.md` with Linux/CUDA setup, GPU/version and backward checks, unit tests, and a one-batch synthetic QAT command. Keep Mac verification and the macOS resolved environment as historical machine-specific evidence.
- Add server authentication, cloning, fast-forward updates, and commit identity examples to `docs/design/git_workflow.md`. Explain that reference snapshots require no submodule setup and Mac credentials are not part of a clone.
- Prepare the previously uncommitted Part 1 model, quantization, training, evaluation, export, configurations, tests, and validation record for the user's requested commit and push to the existing private repository.
- Normalize an extra blank line at the model file end and refresh its validation-record hash. Preserve English-only file text and the approved directory structure. Dataset files, checkpoints, large runtime outputs, credentials, caches, and nested reference Git histories remain outside the upload.

### Validation and remaining work

- Re-run all 14 software regression tests: all pass. Review the server handoff documentation for internal consistency and current implementation coverage.
- Confirm the GitHub repository is private, the authenticated account has administrative access, and fetched `origin/main` agrees with local HEAD before the new commit. No force push or history replacement is needed.
- Server installation and CUDA execution have not been performed. Full CIFAR-10 training, test accuracy above 90%, real-data layer recovery, RTL, and FPGA acceptance remain future work.
- Record successful upload verification after the push completes; this entry records preparation and checks rather than claiming an unexecuted upload.

## 2026-10-30T16:38:58-07:00 - Simplify Part 1 to from-scratch label-supervised W4A4 QAT

### Changes

- Keep one experiment configuration, `configs/qat_w4a4.json`, and the workflow of CIFAR-10 download, random-initialized QAT, and final accuracy evaluation.
- Remove `fp32_baseline.json`, `fp32_squeezed.json`, and `qat_w4a4_finetune.json`, along with FP32 model/training paths, checkpoint initialization and weight transfer, teacher loading, distillation losses, and their command-line options.
- Fix the architecture at the 8-input/8-output `features.27` convolution with no following BatchNorm. Quantize all convolution and classifier inputs/weights from the first update. Build and load only native checkpoints for this architecture.
- Use dataset class labels and cross-entropy only. Set the single plan to 200 epochs with SGD, five warmup epochs, cosine decay, and BatchNorm statistics frozen after 180 completed epochs. Remove alternate scheduling and auxiliary objective settings.
- Retain same-experiment resume and the integer export needed by later hardware verification. Repair `best.pt` from an authoritative best-epoch `last.pt` if saving was interrupted between the two files.
- Rewrite README and the experiment guide around the three necessary commands. Refresh `docs/results/part1_validation.json`. Preserve course references and historical log entries.

### Validation and limits

- All 14 unit/regression tests pass, including fixed architecture, active four-bit quantization, STE gradients, independent integer convolution, calibration without weight updates, native checkpoint/vector replay, float32 numerical gates, and recovery of an interrupted best-checkpoint save.
- Short synthetic CPU training and epoch-boundary resume pass; model, optimizer, scheduler, random states, and loader-generator states agree bitwise with an uninterrupted CPU run. Interrupted metric-log repair, invalid resume guards, and rejection of removed CLI flags pass.
- A one-batch synthetic QAT run on this Mac's MPS device passes and saves finite model tensors in a native checkpoint. No dataset is downloaded.
- Synthetic evaluation correctly exits with status 2 under `--require-accuracy`. A synthetic trained-QAT layer export has maximum absolute recovery error `4.70522854013e-09`, below `1e-5`, with matching float32 integer codes and accumulation bound 7560.
- Validation checkpoints and vectors are outside the project under `/private/tmp/ece284-simple-qat-hikhhdp6`. Full CIFAR-10 training, official test accuracy above 90%, RTL, and FPGA results remain unverified. No Git commit or upload is performed.

## 2026-10-27T14:57:08-07:00 - Implement Part 1 VGG16 quantization-aware training and experiment tools

### Affected paths

- Add model and learned-step quantization modules under `software/models/` and `software/quantization/`.
- Add data, shared checkpoint utilities, training, and evaluation entry points under `software/training/`.
- Add `software/export/export_layer.py`, independent integer references under `verification/golden/`, and regression tests under `verification/tests/`.
- Add three experiment configurations under `configs/`, `docs/design/qat_experiments.md`, and `docs/results/part1_validation.json`.
- Update `README.md`, this log, and Python package initializers. Existing course reference materials and project requirements are not edited.

### Implementation

- Preserve the course CIFAR VGG16 architecture and stable feature indices. Default target `features.27` is truly 8 input/8 output channels: adapt preceding/following convolutions, replace its BatchNorm with Identity, and retain ReLU. Support `features.37` as an alternative.
- Implement positive learned per-tensor steps and STE gradients. Quantize all 13 convolution and classifier inputs/weights to four bits: signed first RGB inputs `[-8,7]`, hidden ReLU inputs `[0,15]`, and symmetric weights `[-7,7]`. Classifier bias and other training computation remain floating point; this is fake-quantized training, not packed integer inference.
- Use course CIFAR-10 normalization and augmentation. Select checkpoints on a reproducible 45,000/5,000 training/validation split; reserve the official 10,000-image test set for final evaluation. Dataset downloads require explicit opt-in.
- Provide full-width FP32, squeezed FP32, and QAT schedules, optional full-width teacher distillation, consistent L1 channel-slicing transfer, and legacy course FP32 checkpoint compatibility. No trained teacher is bundled.
- Calibrate activation scales on training-only data using training-mode BatchNorm under no_grad, then disable observers. Support freezing BatchNorm statistics after 40 completed QAT epochs by default.
- Save best/last checkpoints, optimizer/scheduler state, random states, loader-generator state, configuration, provenance, transfer reports, and per-epoch metrics. Resume only the latest `last.pt` with unchanged plan/batch coverage; rebuild metrics from authoritative checkpoint history to recover incomplete log writes.
- Export signed-decimal vectors, per-kernel partial sums, raw/final integer psums, hook arrays, and a manifest. Default acceptance compares independent integer recovery with the actual FP32 next-convolution pre-hook using maximum absolute error strictly below `1e-5`. Explicit FP64 replay is diagnostic; FP32 failures or changed integer codes cannot be hidden by a FP64 pass.
- Correct the README's stale tolerance summary: both statements in the current project requirements specify `<1e-5`.

### Validation and observed results

- All 12 unit/regression tests pass, covering four-bit grids, STE gradients, stable parameter identity, both squeezed architectures, hand-computed integer convolution cases, overflow bounds, native checkpoint/vector replay, calibration behavior/cleanup, and rejection of misleading FP64-only acceptance.
- Execute the complete staged FP32-to-squeezed-to-QAT workflow on short synthetic CPU batches, including teacher distillation and checkpoint writing. Verify the course FP32 model forward agrees bitwise after legacy/DataParallel checkpoint import.
- Run a short QAT training/checkpoint check on this machine's MPS device outside the restricted sandbox; it passes without downloading data.
- Verify FP32 and QAT CPU epoch-boundary resume against uninterrupted runs. QAT model tensors, optimizer, scheduler, random states, and loader-generator state match exactly. Simulated interrupted-log recovery and invalid-resume guards pass.
- The synthetic FP32 export case has input shape `[1,8,4,4]`, weight shape `[8,8,3,3]`, and maximum absolute error `2.2646130659609298e-7`. The full-range accumulation bound is 7560, fitting signed 32-bit psums.
- Confirm synthetic/partial evaluations cannot satisfy the final accuracy acceptance gate. Runtime checkpoints and vectors used for validation are outside the project under `/private/tmp/ece284-part1-smoke`; the small validation report records source hashes and scope.
- Check syntax, documentation links/tree, and English-only project text. This implementation step does not create a Git commit or push changes.

### Remaining experiments

- Download or reuse CIFAR-10, run the full schedules or import an actual trained FP32 teacher, and select the squeezed/QAT checkpoint using validation results.
- Evaluate the final checkpoint on all 10,000 official test images and separately export a real-data case satisfying the FP32 numerical gate. Accuracy greater than 90% is not yet demonstrated.
- Adapt the documented vector format to the course HW7 template when available; RTL execution, exact hardware-vector comparison, and FPGA implementation remain future work.

## 2026-10-27T14:21:37-07:00 - Complete the first project commit and GitHub upload

### Affected paths and version history

- Commit the 187 prepared project files as `3c99db1` (`Initialize ECE284 final project`).
- Preserve remote initialization `4da8ae5` through merge `009dd7a` (`Preserve GitHub repository initialization`), adding its `.gitattributes` file for a total of 188 versioned files.
- Update `README.md`, `docs/design/git_workflow.md`, and this log to record the completed setup and everyday workflow.

### Changes and validation

- Push the merged `main` branch to `https://github.com/CreamPumpkinCat/ece284-final-project.git`; the push succeeds and establishes tracking of `origin/main`.
- Retain both the original remote history and the local project snapshot without force pushing or discarding remote files.
- Authenticate as `CreamPumpkinCat`, verify repository-private visibility and push permission, and use the exact user-provided noreply author address.
- Preserve all course reference files as ordinary snapshots, all 26 `.gitkeep` files, and the English-only project-file convention. Existing ignore rules continue to exclude caches, credentials, datasets, and large generated outputs.
- The follow-up documentation commit records this completed upload; no training, RTL simulation, or FPGA build is performed during repository setup.

### Ongoing workflow

- Save changes, update README and CHANGELOG, inspect `git status` and `git diff`, stage the intended files, review the staged diff, create a descriptive commit, and run `git push`.
- Keep project-file text in English. Continue the main project implementation from the established directory scaffold.

## 2026-10-27T14:20:19-07:00 - Connect the supplied GitHub remote and complete terminal authentication

### Affected paths and environment

- Update repository-local Git configuration in `.git/config`.
- Install GitHub CLI 2.103.2 through the existing Homebrew installation.
- Update `README.md`, `docs/design/git_workflow.md`, and this log.

### Changes

- Record the user-created repository at `https://github.com/CreamPumpkinCat/ece284-final-project` and configure its HTTPS Git URL as `origin`.
- Set the repository-local author to `CreamPumpkinCat` with the exact user-provided email `163966003+CreamPumpkinCat@users.noreply.github.com`.
- Install and verify `gh` 2.103.2 and complete browser device authorization for `github.com` over HTTPS as `CreamPumpkinCat`.
- Configure a GitHub credential helper only for this repository, using `/opt/homebrew/bin/gh auth git-credential`, while leaving global Git settings unchanged.
- Update the beginner's guide with the actual repository URL and completed setup steps. Do not record a temporary device code or any authentication secret in project files.

### Validation and current status

- Verify `origin` for fetch and push, the local author name, and the installed CLI version.
- Verify browser authorization and the exact local author name/email. The authenticated account ID matches the user-provided noreply address.
- Authenticated GitHub metadata confirms the repository is private and the account has push permission.
- Remote inspection finds an existing `Initial commit`, `4da8ae59452c7ed0e1f6d0b926c7b728103ac97c`, containing only a 66-byte `.gitattributes` file. Fetch `origin/main` and preserve that history when merging the local project; do not force push.
- No project commit or upload has yet been performed at this preparation step. The next actions are to commit the staged project, merge the fetched remote initialization, push, and verify the remote result.
- Keep all updated project-file text in English and refresh the existing staging area.

## 2026-10-27T14:09:55-07:00 - Translate project text into English

### Affected files

- `README.md`, `CHANGELOG.md`, and `ENVIRONMENT_SETUP.md`.
- `docs/design/git_workflow.md` and `references/README.md`.
- `references/homework4/[Code8]_Weight_and_Activation_Quantization.ipynb`.

### Changes

- Apply the user's requirement that all project-file text use English; conversation with the user may continue in Chinese.
- Translate project documentation and historical changelog entries, preserving timestamps, technical facts, commands, paths, and validation results.
- Translate the reference notebook's Markdown, comments, exception messages, and printed explanations without changing numerical logic, settings, execution state, or recorded results.
- Add the English-only convention to the README and this log.
- Refresh the existing Git staging area with the English versions for the initial upload.

### Validation and scope

- Inventory 239 project files outside Git metadata and scan 187 UTF-8 files, all 52 decoded notebooks, ignored readable text, and file paths. The final scan finds no Chinese characters.
- Inspect both ZIP archives and their readable members. Extract text and metadata from all 10 PDFs using system PDFKit; no Chinese text was found in those archive members or extracted PDF contents.
- Translate 77 notebook source strings in 12 cells while retaining all 18 cells. Validate JSON, cell structure, metadata, outputs, and execution counts. All 11 code cells compile; their Python syntax trees and non-Chinese literals are unchanged except for translated display and exception strings.
- Compare file hashes with the pre-edit inventory: exactly the six listed files change, with no files added or removed.
- Check Markdown links, code fences, documented paths, and staged files. No commit or upload is performed during this language cleanup.

### Ongoing convention and next steps

- Write documentation, logs, comments, notebook prose, generated explanations, and user-facing project strings in English.
- Continue maintaining this changelog and the README with every project change.
- Resume pending GitHub setup after this cleanup: create the empty private repository, configure commit identity and terminal authentication, then commit and upload.

## 2026-10-27T13:38:56-07:00 - Prepare local version control for a private GitHub repository

### Affected paths

- Initialize local `.git/` metadata at the project root with default branch `main`.
- Create `.gitignore`, `docs/design/git_workflow.md`, and `references/README.md`.
- Update `README.md` and this log, and stage eligible project files.

### Changes

- The user requested GitHub version management, selected repository name `ece284-final-project` with `Private` visibility, and confirmed browser sign-in.
- Add ignore rules for macOS/editor/Python caches, local credentials, waveforms and simulation executables, datasets, large runtime outputs, and Quartus build caches. Retain the directory skeleton, existing source code, homework documents, notebooks, ZIP archives, small verification vectors, and environment records.
- Identify three embedded course repositories, recording upstream commits and local additions/modifications. Keep their `.git` directories in place and stage eligible contents as ordinary file snapshots rather than submodule references.
- Write a beginner's guide covering staging, local commits, uploads, authentication, empty private repository creation, commit identity, the first upload, and everyday maintenance.
- Prepare local staging only; do not create a commit, configure a remote, or upload files.

### Validation and scope

- Check the method for staging files inside embedded repositories in a temporary test repository, then confirm ordinary `git add .` can stage later modifications and additions. These checks did not alter project reference content.
- Confirm no mode `160000` gitlinks are staged and eligible contents from all three reference repositories are ordinary files, including locally added notebooks and modified MAC source files.
- Check ignore rules, all 26 `.gitkeep` files, documentation links, the directory tree, and staged contents. Compare SHA-256 hashes: only the README and this log change among pre-existing files.
- Do not install `gh`, set the author name/email, or change global Git settings. Browser sign-in does not authorize the terminal; terminal authentication remains a later step.

### Next steps

- The user creates an empty private repository on GitHub and supplies its URL, without pre-populating a README, `.gitignore`, or license.
- Set the project's commit author name/email, configure terminal authentication, create the first commit, connect the remote, push, and verify uploaded contents.
- Git records versions from the first commit and cannot reconstruct earlier uncommitted states automatically. The GitHub upload is not yet complete.

## 2026-10-27T13:22:05-07:00 - Build the approved directory skeleton

### Affected paths

- Create `configs/`, `software/`, `hardware/`, `verification/`, `fpga/`, `data/`, `artifacts/`, `docs/`, and their approved subdirectories: 34 directories in total.
- Add `.gitkeep` placeholders to 26 empty leaf directories.
- Update `README.md` and this log.

### Changes

- Following explicit user approval, create the software, hardware, verification, FPGA, data, artifact, and documentation skeleton while preserving existing paths.
- Under `artifacts/`, create only `runs/`, `vectors/`, `sim/`, and `fpga/`; create run-ID directories when actual runs need them.
- Update the README's actual directory tree, remove the obsolete pending-approval status, and identify `core.v`, `corelet.v`, and `core_tb.v` as future files.
- Use `.gitkeep` only to retain empty directories, without placeholder model, hardware, or verification implementations.

### Validation and scope

- Check all 34 new directories and 26 `.gitkeep` files against the approved plan, and validate README paths, links, and status.
- Compare SHA-256 manifests: among existing files, only the README and this log change. Requirements, reference repositories, environment configuration, check scripts, and original environment results remain unchanged.
- Do not create empty `core.v`, `corelet.v`, or `core_tb.v` files, generate run-instance directories, or initialize the project Git repository in this step.
- This directory/documentation change does not run training, RTL simulation, FPGA builds, or another environment check.

### Follow-up work

- Build the software training and quantization workflow; define the target layer and numerical conventions.
- Obtain the course testbench, HW7 SRAM model, and vector conventions before hardware implementation.

## 2026-10-27T13:17:29-07:00 - Initialize project documentation and propose the directory structure

### Affected files

- Create `README.md`.
- Create `CHANGELOG.md`.

### Changes

- Read `project_requirement.md` and organize requirements for QAT, the 8-to-8 target layer, complete RTL, the seven-stage testbench, integer verification, FPGA implementation, the additional contribution, and the report.
- Inspect existing environment configuration, the check script, environment validation records, and course reference code in `references/ece284fa26/`.
- Record the actual directory structure and propose `configs/`, `software/`, `hardware/`, `verification/`, `fpga/`, `data/`, `artifacts/`, and `docs/` for approval. Explain the SRAM/corelet boundary, shared vector location, and runtime artifact organization.
- Add examples using existing files only, distinguish existing basic environment results from unfinished project acceptance criteria, and require synchronized README/changelog maintenance.

### Validation and scope

- Create only the two Markdown files. Do not create, move, or rename project subdirectories or alter requirements, reference code, environment configuration, or existing results.
- Check the file inventory and inspect reference source to confirm BatchNorm ordering and input quantization placement; review both documents for accuracy and scope.
- Do not train, install dependencies, download data, simulate RTL, or build for FPGA. The basic environment `PASS` comes from existing `setup/environment-check.json` and is not rerun during this step.

### Pending work and approval

- Await the user's review of the directory plan before creating the skeleton.
- The current reference repository lacks the required `project/core_tb.v`, HW7 SRAM behavioral model, and related vector conventions; obtain them before hardware implementation.
- Later confirm the dataset, stable target-layer name, quantization encoding, and hook boundary, and check available simulation and Quartus environments.

### Boundary for pre-existing content

Environment configuration, the check script, `setup/`, and the course reference repository predate this log. Logging starts with this initialization; do not attribute those files to this change or invent unverified creation times.
