# Phase 1 audit — Part1 and Part2 (2026-11-02)

Requirements source: `ECE 284 Final Project要求.docx` (repo root). Every number below was re-measured tonight
unless marked *historical*. Tonight's Part1 outputs (59 KB, committed):
[`Part1_VGGnet/artifacts/rechecks/overnight-20261102/`](../../../Part1_VGGnet/artifacts/rechecks/overnight-20261102/). Commands are run from
`Part1_VGGnet/` with `F:\Anaconda\envs\pytorch\python.exe`; checkpoint SHA256 checked first:
`cff2ffd760d19baa81150bf85ad7c92f4207938f6af36553b16fb323e1f61160` (matches).

## Part1 — VGG16 W4A4 QAT

| Requirement (docx) | Evidence tonight | Verdict | How a grader checks |
| --- | --- | --- | --- |
| 4-bit activation + 4-bit weight QAT | `structure.txt`: 28 `LearnedStepQuantizer`, all `bits=4`; inputs unsigned except `features.0` (normalized RGB, signed); weights signed. Loaded with `load_state_dict(strict=True)` | PASS | Reads the notebook/model code; looks for 4-bit quantizers on every conv |
| Accuracy > 90 % | `python -m software.training.evaluate --split test` → **9179/10000 = 91.79 %** (`test.json`, `test.log`); `--split validation` → **4598/5000 = 91.96 %** (`validation.json`) | PASS | Runs/reads the notebook accuracy cell |
| Squeeze one conv to 8→8 | `structure.txt`: `features.27 = QuantConv2d(8, 8, 3x3, stride 1, pad 1, bias=False)` (also `features.24` outputs 8 and `features.30` takes 8) | PASS | Prints the model |
| Remove the BN after the squeezed conv | `features.28 = Identity()`, `features.29 = ReLU()`, `features.30` = next conv (pre-hook target) | PASS | Prints the model |
| psum_recovered incl. ReLU vs real next-layer pre-hook, error < 1e-5 (measure of success: < 1e-3) | `python -m software.export.export_layer --split validation --sample-index 0 --output-dir .../export-sample0` → max abs error **3.1486e-7**, tolerance 1e-5, passed (`export-sample0/manifest.json`); input/weight codes byte-identical to the earlier export used by Part2/3/4. *Historical:* 32 validation images, CPU 7.82e-7 / GPU 1.14e-6 | PASS | Reads the notebook cell that prints the error |
| Recommended location ~features[27] | features.27 | PASS | — |
| Unsigned 4-bit activations / signed 4-bit weights at the hardware layer | export manifest `quantization.activation.signed=false, range [0,15]`; `weight.signed=true, range [-7,7]`; RTL `ACT_UNSIGNED=1` default in the new template `core` | PASS | Reads the report |

Part1 risks / gaps:

- **GAP (submission):** no PDF export of the notebook (`find -iname *.pdf` → none). Last year's grading
  asked for `.ipynb` + `.pdf`.
- **RISK (readability):** the notebook calls `software.*` modules; the pre-hook registration and
  `psum_recovered` computation are not visible inline (`register_forward_pre_hook` appears 0 times in the
  notebook source). A grader comparing with HW4_prob2 may want to see them. 7 of 8 code cells have saved
  outputs; no absolute paths in the notebook source.
- **RISK (portability):** running the notebook needs the 107 MB checkpoint and CIFAR-10, which are not in git.
- **Fixed tonight (doc):** `Part1_VGGnet/README.md` linked `notebook_runs/20261031T181043Z_a20b237b/`, which
  was renamed to `notebook_runs/20261031/` (same bytes; see PROGRESS baseline). Link corrected.

## Part2 — RTL core

| Requirement (docx) | Evidence | Verdict | How a grader checks |
| --- | --- | --- | --- |
| 2D array of MAC units | `Part2_RTL/rtl/course_ws_array.v`: 8x8 `course_ws_pe` (64 PEs), weight-stationary, weights west→east, psum north→south | PASS | Reads RTL / block diagram |
| Activation & weight SRAM | template `core.v`: `u_xmem` = 1 x HW7 `sram_32b_w2048` (11-bit address; activations from 0, weights from 1024) | PASS | Reads core.v |
| psum SRAM (multiple banks) | template `core.v`: `u_pmem` = psum_bw*col = 128 bits = **4** HW7 banks (psum_bw=16, template default). The command-bus `cmd_core` keeps 1 + **8** banks (signed 32-bit lanes) | PASS (claim "8 psum banks" now true only for cmd_core) | Reads core.v |
| L0 and OFIFO, no IFIFO | `course_l0.v` (8 weight slots + 1 activation register), `course_ofifo.v` (2 entries); inst `ififo_wr/ififo_rd` ignored | PASS | Reads RTL |
| SFU (accumulation and ReLU) | `course_sfu.v`; template corelet uses it twice (add, ReLU) around an `sfp` register; verified by stages 6/7 of the template TB | PASS | Template TB stage 6/7 output |
| core.v = corelet + SRAMs; corelet without SRAMs | `Part2_RTL/filelists/corelet.f` closure (no SRAM) compiled and elaborated alone by `run_checks.py` (`template_corelet_only`) | PASS | Compiles corelet alone / Part5 |
| Measure of success: complete core, no compile error | `run_checks.py` after-run (see PROGRESS) compiles template `core` and `corelet` with xvlog **without** `--sv` and elaborates both; cmd_core design and TBs compile with `--sv` | PASS | `iverilog filelist` (TAs) — **not runnable here: iverilog not installed** |

Claims checked: 11-bit addresses (both SRAMs, `inst[30:20]`, `inst[17:7]`) — PASS. 8x8 weight-stationary — PASS.
Signed 32-bit psum lanes — PASS inside array and OFIFO; psum SRAM lanes are now `psum_bw` (16) in the
template core, lossless for this layer (proof + measured max |psum| 302 in PART3_DESIGN.md §6).
Command bus (`cmd_valid/cmd_ready/...`) with internal controller — still exists, renamed `cmd_core`/`cmd_corelet`;
the template `core` has the course `inst` bus instead, with the testbench as controller.

Part2 risks:

- **RISK (performance credibility):** the array runs one activation vector per ~17-cycle pass (not pipelined
  across nij). Stages 1–5 of the layer take 7951 cycles in the template TB (`CORE_TB_CYCLES`). Correct, but
  a grader expecting systolic streaming may note low utilization. Pipelining is the most natural Alpha.
- **RISK (interpretation):** L0 is slot-addressed, not a FIFO; ififo bits unused; l0_rd has no effect. Explain in the report.
- **RISK (iverilog):** XSim (`xvlog` without `--sv`) is only a proxy for Icarus Verilog 10.2.
- **Stale doc:** Part2 README describes the command interface as the public core; updated tonight.

## Improvements ranked by grade impact vs effort (≈4 weeks to Dec 1)

**Must-fix**

1. Part5 on the new corelet: sync `Part5_FPGA/config/corelet.sdc` + `compile.tcl` port lists (and the
   `read_ports` parser in `prepare_course_quartus.py`, which rejects parameterized widths) to the new
   `corelet` ports, then run Quartus 19.1: slow-corner Fmax + 20 % toggle power. The 3 Part5 preflight unit
   tests fail until this is done. *Impact: high (Part5 measure of success). Effort: low (sync) + Quartus time.*
2. Install Icarus Verilog (10.2 like the TAs, or current) and run `Part3_TB/make_submission.py` /
   `run_template_tb.py` with it (both already call iverilog when on PATH). *High / low.*
3. When the 2026 `core_tb.v` template is released, diff it against `Part3_TB/core_tb.v` and adapt (keep
   placeholders' fills, file names, bit order). Confirm the expected bit order of the data files with the TAs.
   *High / low-medium.*
4. Part1 notebook PDF export; add 2–3 inline cells that show the pre-hook capture and `psum_recovered` vs
   pre-hook error (the HW4_prob2 style). *Medium / low.*
5. Final report (≤ 4–5 pages) with the summary table (accuracy, Fmax, power, verification, Alpha benefit).

**Should-do**

6. Pipelined execution in the array (new activation every cycle) — cut stages 3–5 from ~22 to ~1–2 cycles
   per nij; strong Alpha with measured cycles. *High / medium.*
7. More images through the template flow (generator + runner are per-image; needs only more Part1 exports,
   e.g. the 32 historical images). *Medium / low.*
8. Turn `cmd_core` into a host wrapper over the template `core` for the board demo. *Medium / medium.*
9. Submission ZIP dry run with the final 2026 layout (relative filelists already proven by
   `make_submission.py`).

**Nice-to-have**

10. VCD/waveform figure of one nij for the report; stage-cycle breakdown chart.
11. Unit tests for the generator (bit packing round trip).
