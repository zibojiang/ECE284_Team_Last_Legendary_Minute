# Overnight 2026-11-02 — PROGRESS

Task: [TASK.md](TASK.md). Re-read both files after any context compaction.

## Starting point (Phase 0)

- Branch at start: `part6`, HEAD `19a3b12f75e8cd1990caf7bae412612b1a186cce` ("add part6", 2026-10-14).
- Created local branch `overnight/2026-11-02` from that HEAD. Nothing stashed, reset or discarded.
- Working tree at start (unchanged by me): old `Part1_Vanilla/ ... Part7_ProgressReport/` placeholders deleted (unstaged),
  `README.md`, `README_STRUCTURE.md` modified, and **all current work untracked**: `.gitignore`, `PROJECT_STATUS.md`,
  `Part1_VGGnet/ Part2_RTL/ Part3_TB/ Part4_Verification/ Part5_FPGA/ Part7_Presentation_Report/ docs/ ece284fa25-main/`,
  the requirements `.docx`.
- Commit policy tonight: only files I create or modify, added by explicit path. Because Part2–4 were untracked,
  a modified file is committed with its full (pre-existing + my) content. `ece284fa25-main/`, the .docx, datasets,
  checkpoints and `work/` are never added.

## Tools (recorded 2026-11-02)

| Tool | Version |
| --- | --- |
| F:\Anaconda\python.exe | Python 3.12.3, NumPy 1.26.4 |
| F:\Anaconda\envs\pytorch\python.exe | Python 3.12.15, torch 2.14.0+cu130 |
| Vivado/XSim | Vivado Simulator 2018.3 (`xvlog --version`) |
| Icarus Verilog | **not installed** (no `iverilog`/`vvp` on PATH, none under C:\ or F:\ root). Not installed per ground rules; xvlog without `--sv` used as the Verilog-2001 proxy. |

## Baseline (before any change) — [baseline/](baseline/)

Script: [baseline/run_baseline.sh](baseline/run_baseline.sh); statuses in [baseline/status.txt](baseline/status.txt).

| Check | Result | Log |
| --- | --- | --- |
| `python -B -m unittest discover -s Part4_Verification/tests -v` | PASS, 29 tests | [unittest.log](baseline/unittest.log) |
| `python -B Part2_RTL/run_checks.py --vivado-bin ...` | **FAIL (pre-existing)**: compile/SRAM/core/numeric stages PASS, then `source directory not found: Part1_VGGnet/artifacts/notebook_runs/20261031T181043Z_a20b237b`. The exports now live in `notebook_runs/20261031/`; manifest/input/weight SHA256 equal those recorded by the last passing run `Part2_RTL/results/run-20261101T010213Z-0a8af2`. | [part2_checks.log](baseline/part2_checks.log) |
| same with `--source-dir Part1_VGGnet/artifacts/notebook_runs/20261031` | PASS (all stages; `Part2_RTL/results/run-20261103T070723Z-bf3201`) | [part2_checks_sourcedir.log](baseline/part2_checks_sourcedir.log) |
| `Part3_TB/run.py --manifest ...vgg-one-epoch/manifest.json --compare-padding-skip --check-performance --check-failure-paths` | PASS (3 images x 2 schedules, 128 raw + 128 ReLU each, 0 mismatch; synthetic shapes PASS) | [part3_vgg.log](baseline/part3_vgg.log) |
| `Part3_TB/run.py --numeric --check-failure-paths` | PASS | [part3_numeric.log](baseline/part3_numeric.log) |

## Milestones

- [x] Phase 0 setup, baseline (above).
- [x] Order decision: Phase 2 done before Phase 1 (Phase 2 has priority if usage runs short).
- [x] Phase 2 design note: [PART3_DESIGN.md](PART3_DESIGN.md).
- [x] Phase 2 RTL: new template `Part2_RTL/rtl/core.v`, `corelet.v`; command-bus design renamed to
  `cmd_core.v`/`cmd_corelet.v` (names only, verified with `diff --strip-trailing-cr`); `course_sram.v`
  `$fatal` -> `$display`+`$finish`; filelists `cmd_core.f`/`cmd_corelet.f`; TBs/filelists/run_checks repointed;
  `prepare_part1_vectors.py` DEFAULT_SOURCE -> renamed folder.
- [x] Phase 2 TB: `Part3_TB/core_tb.v` (template + all placeholders, stages 6/7, readback, error counter, markers).
- [x] Phase 2 vectors: `Part4_Verification/scripts/gen_template_vectors.py` -> `Part4_Verification/vectors/course-template-best/`
  (3 images, both naming schemes, manifest + SHA256, golden cross-checked against 3 PyTorch-derived Part1 files).
- [x] Phase 2 runner: `Part4_Verification/scripts/run_template_tb.py`. First full run 14/14 as expected:
  [evidence/template-tb-20261103T071821Z-3d9544](../../../Part4_Verification/evidence/template-tb-20261103T071821Z-3d9544/summary.json).
- [x] Submission-style folder: `Part3_TB/make_submission.py` -> PASS from its own sim/, bad psum FAILs:
  [evidence/submission-20261103T071952Z-f55e61](../../../Part4_Verification/evidence/submission-20261103T071952Z-f55e61/).
- [x] Phase 1 audit: [AUDIT.md](AUDIT.md); Part1 re-measured tonight (test 91.79 %, validation 91.96 %,
  prehook error 3.15e-7, structure) in `Part1_VGGnet/artifacts/rechecks/overnight-20261102/`.
- [x] After-change regression [after/status.txt](after/status.txt): unittest 26/29 (3 expected Part5 preflight), run_checks PASS,
  Part3 vgg PASS, numeric PASS, template TB 14/14 ([evidence](../../../Part4_Verification/evidence/template-tb-20261103T072500Z-3681d0/summary.json)), submission PASS.
- [x] Commit 3e0c1b4 (Phase 2 milestone).
- [x] Independent subagent review + clean re-run: clean clone 14/14 + submission PASS, vectors byte-reproducible;
  1 confirmed bug (grader drop-in ignored) + 7 risks/nits -> fixed or documented (MORNING_REPORT §6).
- [x] Second after-run after the fixes [after2/status.txt](after2/status.txt): unittest 26/29 (same 3), run_checks PASS,
  Part3 vgg/numeric PASS, template TB 22/22 ([evidence](../../../Part4_Verification/evidence/template-tb-20261103T074735Z-16597b/summary.json)),
  submission PASS ([evidence](../../../Part4_Verification/evidence/submission-20261103T074904Z-eee801/)).
- [ ] Phase 3 final docs + commit
- [x] Phase 3 wrap-up docs: README, PROJECT_STATUS, REQUIREMENTS_MATRIX, Part1-4 READMEs, MORNING_REPORT.

## Decisions

- Template forces module names `core`/`corelet`; the command-bus design became `cmd_core`/`cmd_corelet`
  (not yet a wrapper over the new core: it needs psum read-out the template core does not expose).
- One extra control bit `inst_relu` (stage 7 ReLU select); inst[33:0] identical to the template.
- Bit order: row/col 0 at the LSB of each line (row7/col7 leftmost) — matches the existing RTL lane order and the
  header text we write. Must be re-confirmed against the 2026 template / TA files.
- psum.txt / out.txt = final ReLU output; a file with negative lanes is treated as pre-ReLU (checked at stage 6).
- (revised after review) TB resolves one file per role; two accepted names for one role -> FAIL (ambiguous).
  Submission `datafiles/` ships the Part4 names input.txt/weight.txt/psum.txt.
- Part5 config NOT edited (scope). Consequence: 3 Part5 preflight unit tests now fail because
  `Part5_FPGA/config/corelet.sdc`/`compile.tcl` and `prepare_course_quartus.read_ports` describe the old corelet ports.

## Needs Zibo

- Install Icarus Verilog (not installed; I did not install tools). Then re-run `run_template_tb.py` and `make_submission.py`.
- Part5: approve/perform the port-list sync to the new corelet and run Quartus 19.1 (see MORNING_REPORT).
- Keep the GitHub repo private (template-derived `Part3_TB/core_tb.v`).

## Open issues

- (fixed) `prepare_part1_vectors.py` DEFAULT_SOURCE pointed to a renamed folder.
- 3 Part5 preflight unit tests fail by design until Part5 config is synced (see Decisions).
