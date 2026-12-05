> 后续 Alpha2/Alpha3 与归档目录已迁移，当前路径和本轮运行结果见 [扩展整合记录](EXTENSIONS_REORGANIZATION.md)。本文保留此前检查时的命令和证据。

# Integration validation — 2026-12-04

Scope: verify the functional directory integration and its execution paths. Archived training, FPGA timing/power and full-sentence NLP results retain their original provenance; they are not new measurements from this work.

## FPGA directory rename

The current FPGA directory is `Part4_FPGA`, renamed from `Part5_FPGA` at the user's request. Earlier commands below keep the path used when they were executed; their report links resolve to the renamed directory. The formerly separate `Part4_Verification` and `Part3_TB` directories have since been merged into `Part3_Verification`; see [the merge validation](VERIFICATION_MERGE.md).

After the rename, all 19 existing tests in `Part4_FPGA.tests.test_prepare_course_quartus` and `Part4_Verification.tests.test_course_quartus_inputs` passed. Package input checks also passed for the original baseline, Alpha2 streaming, the team baseline and the two-core team design. Active imports/configuration paths, ignore rules, README links and the integrated team README hash were updated. No RTL simulation or FPGA implementation was rerun for this path-only change.

## Models and independent verification

- VGG software: 14 existing tests passed. The notebook parses, its source cells use the renamed directory, and historical outputs are preserved.
- BERT: 63 software tests and 5 small RTL/source tests passed (68 total). The real RTL cases cover integer equality, segmented/grouped scheduling, an illegal program and a corrupted weight. Eleven core RTL files match the pinned source blobs.
- Part4 support suite: `python -B -m unittest discover -s Part4_Verification/tests -v` — 24 tests passed, including legacy/current model paths, missing/tampered sources and repository-boundary checks.
- Part2 source and Part5 package suites: `python -B -m unittest Part2_RTL.tests.test_source_inputs Part5_FPGA.tests.test_prepare_course_quartus -v` — 24 tests passed.
- Regenerated all three template samples from the relocated VGG integer exports with `Part4_Verification/scripts/gen_template_vectors.py`; generation passed without modifying frozen fixtures.

The original VGG best/last checkpoint hashes match their recorded values. The 64 imported NLP files have source and integrated hashes in [INTEGRATION.json](../../Part1_Models/bert_tiny/INTEGRATION.json); historical results and figures retain their original bytes.

## Integrated hardware

The original baseline A course-template regression also passed all **22 cases on both XSim and Icarus** (44 simulator-case executions), including all three samples in both file-naming formats, expected failures for damaged inputs, and file-format/ambiguity checks. See its [summary](evidence/template-tb-20261205T032200Z-ceb689/summary.json). Command: `python -B Part3_TB/run.py --vivado-bin F:/Vivado/Vivado/2018.3/bin --work-root docs/integration/work/baseline-template --evidence-root docs/integration/evidence`.

See the [hardware integration record](../../Part2_RTL/results/design-integration-20261204/README.md) for actual commands, logs, source checks and the initial simulator failure followed by a complete successful OS retry.

- Team WS baseline: 14 regression steps passed, 7 generated cases, 20,832 checks, zero mismatches.
- Output-stationary: 23 steps passed; 7 cases in each schedule, 1,792 in-place and 10,752 tap-wise checks, zero mismatches.
- Multicore: 6 steps passed; 1–4-core compilation and 2-core functional simulation with 280 checks.
- Differential: vectors, complete frame-testbench compilation and small control simulation passed. Full-frame replay was not rerun.
- All four source/filelist preflights passed. Altered RTL, repeated source entries and out-of-tree references were rejected.
- Four sets of trained exports passed the text-source checks. Only text CRLF/LF equivalence is accepted; damaged text and changed binary files are rejected. The optional checkpoint-backed `--part4` end-to-end run was not repeated.

## FPGA inputs and board compilation

The original baseline package check passed: six corelet RTL sources, 453 virtual pins and 195 toggled input bits. No synthesis was launched.

The integrated team flow has its own [validation record](../../Part4_FPGA/team/results/integration-20261204/summary.json): CLI/path checks, corelet and multicore package checks, source extraction, board patches, vector/ROM generation and board-selftest compilation. These checks do not constitute physical board execution or a fresh Quartus/Vivado implementation.

Specifically: 12 CLI help checks; six Quartus input configurations (WS/OS/differential corelets and 1/2/4 cores); eight baseline and eight OS ROM cases including the trained layer; four multicore ROM cases; three board-selftest compilations; and rejection of altered RTL and unrecorded Python adapters. Of 601 imported FPGA files, all 541 archived evidence files remain byte-identical.

## Preservation and environment

- `python -B Team_Repo/sync_team_repo.py --verify` passed for all five original snapshots: 2,146 pinned files unchanged.
- The team GitHub branch heads matched the local clone; newer material and the two distinct progress reports are recorded in [SOURCES.md](SOURCES.md).
- Dataset/checkpoint and new build-workspace ignore rules were checked. Raw-byte integration provenance and archived evidence are protected from checkout newline conversion.
- Windows sandbox execution of Icarus produced DLL relocation error 623. The same validation commands were run successfully with approved normal local execution. No RTL workaround was added for this environment issue.
- `git diff --check` passed. No commit or push was made; existing user changes and original snapshots remain present.

Not rerun: training, full ten-sentence BERT RTL inference, the complete differential frame replay, checkpoint-backed team Part4 acceptance, complete supplemental multicore simulation, FPGA implementation or physical-board tests.
