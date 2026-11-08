# Part 4 independent audit — 2026-11-05

Audited HEAD `01907130f849d750bd48e9973ed78ad3b3737d19`. Source files were not changed. All new probes, copied fixtures, generated vectors and logs are below this directory. No RTL simulator, training job, Part5 check, or `latest` update was launched by this subtask.

## Current numerical path passes

The actual local checkpoint `Part1_VGGnet/artifacts/runs/vgg16_qat_w4a4_20261031_011045/best.pt` hashes to `cff2ffd760d19baa81150bf85ad7c92f4207938f6af36553b16fb323e1f61160`, matching all current native manifests and `course-template-best`.

An independent NumPy integer matrix-product calculation, without importing the repository's integer golden/generator implementation, checked all three samples. Per sample it checked 128 native accumulated values, 128 ReLU values and 1,152 native per-kernel values. For each of the two binary naming schemes it decoded every lane and checked 288 padded activation values, 576 weight values, 2,592 raw values, 128 accumulated values, 128 ReLU values and 144 accumulation addresses. All values and all declared source/vector hashes match. The packed files use U4 activation, S4 weight and S16 partial-sum lanes with lane 0 in the least significant bits. The padded 6x6 input and `kij*36+nij` raw-address order match the current core testbench contract.

The three saved next-layer hook comparisons reproduce maximum errors `3.1485723184232484e-07`, `5.681421271219733e-07`, and `2.143024744327704e-07`, each below `1e-5`. Accumulated ranges are `[-127,225]`, `[-132,302]`, and `[-93,200]`; no 16-bit overflow occurs for these vectors.

The Part1 agent's fresh CPU exports from today were also checked: all 24 data files (five decimal files and three NPY files per image) are byte-identical and tensor-equal to the current native sources. Generating templates directly from those fresh exports reproduces all 60 current template data files byte for byte. Fresh manifest timestamps/path metadata differ as expected. This completes the fresh checkpoint → native capture → integer reference → current RTL stimulus linkage; the root task owns the actual RTL simulations.

Evidence: `audit-reference.json`, `audit-reference.log`, `fresh-linkage.json`, `fresh-generator.log`, `regenerate.log`. The current generator also independently regenerated the original native-source vectors with 60/60 byte-identical data files.

## Findings

### P2 — Template runner can return PASS after a simulator exits nonzero or emits an invalid completion record

`Part4_Verification/scripts/run_template_tb.py:135–151` classifies using a substring and selected bad-marker blacklist. Its case gate at lines 210–215 records but never gates `native_exit`; it also does not enforce a unique completion record or the expected check count. Running the actual `main()` with only external tools mocked returns exit 0 and `summary.status=PASS` across all eight positive cases when XSim returns **37**. A separate probe returns the same overall PASS for `CORE_TB_PASS errors=19 checks=0`. The classifier also accepts `NOT_CORE_TB_PASS`, duplicate PASS lines, and a PASS followed by `Fatal: shutdown failed`. `Part3_TB/make_submission.py:53–55,97–98,127–130` has the same verdict limitation.

These are runner-unit fault probes, explicitly **not** claims that the real simulator emitted these failures today. They show that a tool/marker regression can escape the acceptance gate. Require successful tool termination, a unique valid completion record, and the expected checks for each mode before accepting a positive run.

Evidence: `probe-nonzero-sim.log`, `probe-invalid-completion.log`, `audit-reference.json` → `runner_acceptance_probes`; the retained mocked summaries include the contradictory native exit/status values.

### P2 — Available Icarus compiler failure is silently excluded from overall template-runner success

At `run_template_tb.py:199` an Icarus compile failure is recorded as `FAIL rc=N`, then lines 211–215 omit Icarus from every result set and calculate success using XSim alone. `all_ok` starts true at line 225 and never includes compiler status. A local execution of the actual runner with Icarus/vvp discovered and compile return code **17** produces `compile.iverilog="FAIL rc=17"` together with overall exit 0 / `status=PASS` and eight accepted cases. Treat a discovered compiler failure as failure, or expose an explicit non-success status that cannot be mistaken for validation on both simulators.

Evidence: `probe-iverilog-compile-fail.log`, `audit-reference.json`.

### P2 — Native-source and historical-vector manifests do not survive an LF checkout

Current Windows files hash correctly, but native decimal files are committed as LF while their manifests hash CRLF bytes; the native folder has no byte-preserving Git attributes. The historical `vgg-one-epoch` vectors have the same problem. This was reproduced by copying exact `git cat-file blob HEAD:path` bytes into a new isolated directory; no Git configuration or checkout file was altered. Running the current generator on the committed native copies fails with:

`GENERATOR_FAIL sample_00000/input.txt SHA256 differs from its manifest`

The historical verifier's preflight on exact committed copies raises `ValueError: hash mismatch: input.txt`. Native values remain identical after newline normalization, so this is a reproducibility/portability failure rather than a numerical difference. Preserve exact bytes for hash-pinned data, or define and consistently use a canonical representation for hashing. The current `course-template-best/.gitattributes` already protects its own 60 template files; their committed hashes all pass.

Evidence: `audit-portability.json`, `audit-portability.log`, `git-blob-generator.log`, `audit_portability.py`, and `git-raw-blob-snapshot/`. A preliminary `git archive` copy inherited the host checkout conversion and passed; the final conclusion uses raw `git cat-file` bytes to avoid that conversion.

### P2 — Template runner records a manifest hash without enforcing its file provenance

`run_template_tb.py:165–179` reads sample names and records the manifest's digest, but never validates `files_sha256`, `source_manifest_sha256`, or checkpoint linkage. A copy of the vectors with all sample-00000 data coherently replaced by sample-00001 still passes the oracle; the actual runner with tools mocked also exits 0 with overall PASS while **eight declared file hashes differ**. The recorded manifest therefore cannot establish that three distinct declared captures were tested. This does not invalidate today's source data: the independent audit explicitly checked all hashes and the fresh exports. Add a provenance preflight for ordinary manifest-driven runs; preserve intentional fault-injection bypasses separately.

Evidence: `probe-stale-manifest.log`, `audit-reference.json`, `coherently-replaced-vectors/`.

## Provenance and scope notes

- The template manifest's generator digest is stale: recorded `1744b5c...`, current working-file digest `089ca46d...` (also different after LF normalization). Commit `f589b0c` changed only the generator's source-folder path reporting after the original vector export. Current regeneration is byte-identical for all 60 data files, so this is stale metadata, not a numeric discrepancy.
- The historical `vectors/vgg-one-epoch` manifest names checkpoint `9e68b2a14630d9e941ef2ed3ea3e2d99e38cf2705000afff9e3e8d4679737f66`. Its command-bus verifier compiles `cmd_core`/`cmd_corelet` via `Part3_TB/filelists/course_vgg.f`. The current template flow compiles `core`/`corelet` via `Part2_RTL/filelists/core.f`. Historical PASS/performance evidence cannot substitute for current template-core evidence.
- The checkpoint is present locally but is not tracked by Git. Vector-only template replay uses tracked files and does not require it; reproducing a fresh model export on another machine additionally requires the checkpoint and dataset. The Part1 audit owns delivery/accuracy conclusions.
- Unique run directories and fresh compile steps prevent ordinary reuse of old simulation output in the reviewed template runner. The identified completion/compile gates are separate weaknesses.
- Twenty-five targeted Python tests passed. These cover integer packing/reference operations and the historical command-bus numeric/performance gate. `test_course_quartus_inputs` was intentionally excluded because it exercises Part5. These unit tests do not independently certify the current course-core RTL.

## Executed verification commands

Run from `F:\projects\zynq_research\ECE284_Team_Last_Legendary_Minute`, using `F:\Anaconda\python.exe -B`:

1. `-m unittest Part4_Verification.tests.test_course_integer Part4_Verification.tests.test_course_vgg_gate Part4_Verification.tests.test_course_performance -v` — exit 0, 25 tests; `unittest.log`.
2. `docs/verify/2026-11-05/part4/audit_reference.py` — exit 0 after accommodating the separately reported stale generator digest; `audit-reference.log` and JSON.
3. `Part4_Verification/scripts/gen_template_vectors.py --out docs/verify/2026-11-05/part4/regenerated-vectors` — exit 0; `regenerate.log`.
4. `docs/verify/2026-11-05/part4/audit_portability.py` — audit exit 0; embedded generator/preflight fail on committed LF bytes as reported; `audit-portability.log` and JSON.
5. `docs/verify/2026-11-05/part4/compare_fresh.py` — exit 0; `fresh-linkage.log` and JSON; embedded generator command is recorded exactly in `fresh-generator.log`.

The probe scripts deliberately create fresh evidence directories and should be copied to another unused output directory for a separate rerun. The simulated tool transcripts below `runner-probes/` are labeled `AUDIT MOCK, NOT RTL SIMULATION`.
