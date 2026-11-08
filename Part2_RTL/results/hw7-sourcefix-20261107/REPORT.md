# Part2 source-check repair and regression — 2026-11-07

**Result: PASS for the supplied Part2 criterion: a connected complete core and
successful compilation.** Functional regressions also pass for the current
course-interface core and the retained command-interface core. This is a
simulation result, not a new FPGA implementation or a full Part1–4 acceptance.

Repository HEAD: `01907130f849d750bd48e9973ed78ad3b3737d19` (`main`, dirty).
Working directory: `F:/projects/zynq_research/ECE284_Team_Last_Legendary_Minute`.
No commit, push, training or Quartus invocation was performed.

## Repair and source provenance

The previous runner compared a raw CRLF checkout hash with a pinned LF hash,
so it stopped before compilation even though the SRAM contents were unchanged.
The repair normalizes **CRLF pairs to LF only** for this SRAM source-identity
check. Raw hashes still protect run snapshots and input manifests. It does not
strip BOM, trim whitespace, remove comments, normalize bare CR or rewrite the
source. An actual RTL change still fails the pinned source check.

The separate course checkout was checked at
`ECE 284/homework/ece284fa26/hardware/wk7/hw1/verilog/sram_32b_w2048.v`.
Its clean checked-out file is byte-identical to the team's SRAM. Its normalized
bytes equal the Git blob in source commit
`5ed6e76af8d6d1ddf5a29ebf1284117143ef078a` (2026-11-04).

- Raw CRLF: 547 bytes, SHA256
  `bbb4d499b22c08f470498b1ee23ac6092eaa37a2032f772bde497047271d4aad`.
- Canonical LF / Git blob: 521 bytes, SHA256
  `fb969e80d9706b63d518501d04ade58ef3e4aa59771eafe1b6f6205e00aa4669`.
- Complete source record: [wk7_sram_2026.json](../../provenance/wk7_sram_2026.json).
  The external local course path is informational, not a runtime dependency.

The runner also handles the requirements document's existing rename. It accepts
exactly one current/legacy default filename or an explicit `--requirements`.
It records and protects the actual document hash. This run used
`ECE 284 Final Project Requirements.docx`, SHA256
`dc3cd27fa9e2818348b236ed14509799353a0143a979a33cc78d81d7bccbf287`.
The extracted Part2 text is preserved in the formal run summary.

Changes are limited to `run_checks.py`, its new source-input tests and provenance
record, this report/README, and generated test results/latest pointer. RTL,
testbenches, Part1 captures/checkpoint and reference files were unchanged.

## Actual test results

1. **Source-input tests: 9/9 pass.** LF, CRLF and mixed line endings accepted;
   real logic/parameter changes, BOM, bare CR, altered whitespace/EOF and a
   forged provenance digest rejected. Current/legacy/ambiguous/missing document
   paths checked. [Log](source-input-tests.log).

2. **Formal Part2 runner: PASS, native exit 0, 113.36 seconds.** Fresh XSim2018.3
   compilation/elaboration of the command core and testbenches; isolated
   `cmd_corelet`; current `core` and isolated SRAM-free `corelet` in
   Verilog-2001 mode. No reported compile/elaboration warnings.
   SRAM: 263 checks, 6 boundary addresses, 8 adapter banks.
   Command-core integration: 1,353 checks, 31 vectors, 271 commands.
   Independent arithmetic: 3,584 PE + 768 core + 24 SFU scalar checks.
   Four intentional faults were rejected (SRAM/core golden corruption,
   unknown layer output, corrupted layer golden).
   [Summary and raw-log directory](../run-20261107T223208Z-ffc494/summary.json),
   [execution record](part2-execution.json).

3. **Current course-interface core: 22/22 expected outcomes on each of XSim2018.3
   and Icarus, 44 simulations total; outer exit 0, 139.015 seconds.** Per engine:
   10 successful-input cases and 12 expected-failure cases. Six full cases
   (3 images × 2 naming schemes) each completed 420 checks, including intermediate
   psums, accumulated values and hardware ReLU readback. Four other positive
   cases each completed 64 checks. Deliberately wrong weights/activations/expected
   output, truncated expected data and ambiguous filenames were rejected.
   [Summary](course-template/template-tb-20261107T223211Z-1266b2/summary.json),
   [raw logs](course-template/template-tb-20261107T223211Z-1266b2/logs),
   [execution record](template-execution.json).

4. **Independent result readback: PASS.** All 44 course-interface logs were
   checked for exact completion-marker counts, expected check counts and native
   exit status. Expected-failure tests use explicit failure markers, since the
   existing Verilog `$finish` can return native exit 0. Source hashes, 60 generated
   vector files, 18 native input/manifest files and the checkpoint hash matched.
   [Readback record](course-template-log-readback.json).

The formal Part2 run independently converted and checked saved Part1 validation
positions 0/1/2, then ran both baseline and padding-skip command schedules:
**768 raw + 768 ReLU values matched, zero mismatches**. Checkpoint:
`Part1_VGGnet/artifacts/runs/vgg16_qat_w4a4_20261031_011045/best.pt`, SHA256
`cff2ffd760d19baa81150bf85ad7c92f4207938f6af36553b16fb323e1f61160`.
These are existing captures; there was no new model inference or accuracy test.
The preparation manifest's `READY_FOR_RTL_NOT_SIMULATED` is its pre-simulation
stage label; actual completed simulations are under `tests.current_model_full_layers`.

All **27** formal-run source/dependency snapshots and **41** protected data files
were unchanged throughout the run. Current `core.v` SHA256:
`35b2d8e378463886bcfb7d62dbcb8d2d0a0e72e63d57d846abfaf4a5447da0de`;
`corelet.v` SHA256:
`e21f200d54ae7b07084a823454643b63198c6fbbbd2b1d6dd9206391474846e0`.

## Mapping to Part2 requirements and limits

- **8×8 MAC array:** `corelet` instantiates `course_ws_array`, containing 64 PEs;
  arithmetic and real exported-layer regressions pass.
- **Activation/weight and psum SRAM:** current `core` adds HW7 `course_sram`
  adapters. Default xmem is 32 bits (one bank); pmem is 128 bits (four banks).
  The retained command core's 256-bit psum uses eight banks. The 8-bank SRAM
  stress-test result must not be confused with the current core's bank count.
- **L0 and output FIFO, no IFIFO:** current `corelet` connects L0, array and OFIFO.
  Legacy instruction bits named `ififo_*` are unused; no IFIFO is instantiated.
- **Accumulation and ReLU:** connected SFU operations pass current-core
  intermediate/accumulated/ReLU readback, in addition to command-core checks.
- **Hierarchy and compilation:** `core = corelet + SRAM`; the current
  `corelet.f` closure contains no SRAM and elaborates by itself. No connection
  or compilation errors occurred.

This verifies the provided Part2 acceptance criterion. It does not prove behavior
under every arbitrary instruction sequence or certify the wider Part3/4 harness.
The Nov5 audit's separate parser/failure-detection findings were not modified by
this scoped fix. A new official 2026 final-project `core_tb.v` has not been
identified locally; the exercised testbench is the existing course-derived one.
`v2025`/`v2026` case names label local data naming schemes, not official approval.

Old failures remain retained. The existing `Part2_RTL/rtl.zip` contains the older
command-interface snapshot and is **not** the tested current RTL; use `rtl/`
and its current filelists. It was not silently replaced. Earlier FPGA metrics
for `reset0-20261014-a69562d2` continue to describe only that frozen implementation.

## Reproduction and process state

Commands are in the updated [Part2 README](../../README.md). Both original
test entry points remain in place; no parallel verification framework was added.

Both test process trees exited normally with zero active children. The local
post-run snapshot at `2026-11-07T22:37:48Z` found no XSim/Vivado/Icarus/Quartus
process. Existing user notebook Python processes (PIDs 39460, 44392, 40540,
24988) remained untouched. [Process snapshot](processes-after.json).
No remote process was started or queried in this task.
