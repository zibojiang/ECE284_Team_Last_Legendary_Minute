# Part3 requirements and controller audit

Audited source commit: `01907130f849d750bd48e9973ed78ad3b3737d19`. This audit read the actual source and ran fresh, isolated Icarus simulations against the unchanged RTL and testbench. It did not modify source, existing reports, or run training/Quartus. The broader Part1–4 simulation matrix belongs to the parent audit.

The seven required stages are implemented. The interface and timing review found no missing Part3 stage or functional blocker for the supplied 8×8, 4-bit, 3×3 layer. A fresh baseline passed 64 vector comparisons at 8,385 cycles; flipping one bit of the expected result failed with four comparison errors. Two malformed-file probes expose input-validation weaknesses described below; these should not be represented as failure of the valid-vector convolution run.

## Confirmed findings

### P2 — Local rtl.zip contains the obsolete interface and cannot compile with current core_tb

The local `Part2_RTL/rtl.zip` contains nine HDL files, including an old `core` with `rst/cmd_valid/cmd_data` ports. The current testbench instantiation at `Part3_TB/core_tb.v:130` requires `inst`, `inst_relu`, `ofifo_valid`, `D_xmem`, `sfp_out`, and `reset`. A fresh Icarus compile of only safely extracted archive HDL plus the unchanged current testbench exits **6**, reporting all six ports missing and four missing-parameter warnings. This is an actual incompatible handoff if that ZIP is selected.

Evidence: `archive_probe.json`, `archive_probe.log`, and contained extraction `archive_probe/rtl/`. ZIP SHA256: `167e71a3d1e53b44aa22df1e058b534df53073b57677f197278d374567a57e77`. The ZIP and design sources were not changed. Git does not track this ZIP; no README reference explicitly labels its purpose. Therefore this is a **stale local packaging risk**, not evidence that the current tracked source or the submission assembled by `make_submission.py` fails. `Part2_RTL/README.md:3`–`:20` accurately describes the new interface and the old command design's rename to `cmd_core/cmd_corelet`; the archive predates that arrangement.

### P2 — An oversized expected vector is silently truncated and passes

`Part3_TB/core_tb.v:205` accepts a binary number into a 256-bit temporary without checking its digit count. `Part3_TB/core_tb.v:311` then retains only `psum_bw*col` low bits, which is 128 bits with the default parameters. Prepending a `1` to the first valid 128-bit line of `psum.txt` changes that line's numeric value but is silently discarded. The unchanged testbench prints `CORE_TB_PASS errors=0 checks=64`, without a `FILE_ERROR`.

Reproduction and evidence: `run_parser_probes.py`, `oversized_expected_line.log`, `parser_probes.json`. The folder is `parser_cases/oversized_expected_line/datafiles/`. This is a malformed-vector acceptance bug; correct-width, wrong-value expected data was independently rejected in `flipped_expected_bit.log`. The same reader and slicing pattern also apply to activation/weight data at `core_tb.v:362` and `core_tb.v:424`. A fix would validate the full binary token and expected width for each role before slicing.

### P2 — A malformed trailing expected line prints both FILE_ERROR and PASS

The reader's parse-failure branch at `Part3_TB/core_tb.v:206` prints `FILE_ERROR` but neither increments `error` nor distinguishes malformed content from EOF through `rv_ok`. After the 16 expected vectors, `core_tb.v:313` reads one extra line and `core_tb.v:314` increments the error count only when `rv_ok` is true. Appending `this_is_not_a_binary_vector` therefore prints `FILE_ERROR line is not a binary number`, followed by `CORE_TB_PASS errors=0 checks=64`.

Evidence: `trailing_nonbinary_expected_line.log` and `parser_probes.json`. The repository runner's `classify()` rejects `FILE_ERROR` (`Part4_Verification/scripts/run_template_tb.py:35`, `:136`), so this does not fool that runner. It does make the raw testbench's PASS marker contradictory and fails a negative-test contract requiring `CORE_TB_FAIL`. A fix would report malformed input separately from EOF and increment the common error counter on parse failure.

## Additional limitations

- Extra activation data is ignored after 36 vectors: `Part3_TB/core_tb.v:361` consumes the fixed count and `:370` closes the file without checking for extra data. The fresh `extra_activation_line.log` confirms a 37th binary vector is ignored and the run passes. Weights and intermediate files likewise lack an extra-data check. This is input-length robustness, not an explicit standalone course criterion.
- `Part4_Verification/scripts/run_template_tb.py:210` and `:213` record simulator exit codes, but `:214`–`:215` decide success only from output markers and the oracle. An abnormal simulator exit after a PASS marker would be accepted. The optional Icarus compile result at `:199` is also not folded into `all_ok`; a compile failure skips Icarus execution at `:211` while the overall summary can still pass. These are source-confirmed runner weaknesses; this audit did not inject fake external tool failures. All fresh parser-probe tool exit codes were zero after a successful compile.
- The testbench ends with `$finish` on both pass and fail (`Part3_TB/core_tb.v:644`). The negative control returned native exit code zero while printing `CORE_TB_FAIL`. Its documented contract is marker-based, and the repository runner observes those markers; a generic exit-code-only wrapper must not infer correctness.
- Default mode compares the accumulated result after applying a software ReLU (`Part3_TB/core_tb.v:555`), then separately checks actual hardware ReLU (`:610`) and its SRAM readback (`:622`). This is legitimate final-output checking. Use `+check_intermediate` to check every pre-ReLU value exactly (`:532`, `:564`, `:620`); default mode cannot distinguish different negative values that have the same final zero.

## Requirement authority and template compatibility

`requirements_docx_paragraphs.txt` is a direct, read-only extraction of text nodes from `ECE 284 Final Project要求.docx` (`word/document.xml`), retaining the original paragraph indexes. It is an exact text extraction, not a layout reproduction. Parts1–4 begin at paragraphs 009, 040, 122, and 166. Paragraphs 261–262 explicitly identify the later submission rules as `25Fall ECE 284 — Final Project Deliverables` and `去年的final project`; the user has confirmed that these are historical. We therefore do not claim that the old folder layout, poster, SIMD, or reconfigurable-mode requirements are confirmed 2026 criteria.

Relevant English requirements (indentation normalized here; exact text is preserved in the extraction):

- Paragraph 123: `     - Please use the testbench template (core_tb.v in the "project" directory in git)`.
- Paragraph 124: `     - Your testbench has accessibility to the ports of your core.v (So, your testbench is a sort of controller)`.
- Paragraphs 126–132 require L1 loading; kernel loading via L0; L0 loading; PE execution; psum movement via OFIFO; SFU accumulation and SRAM writeback; and SFU ReLU and SRAM writeback.
- Paragraph 133: `     - Measure of success: Implementation of all above stages without compilation error including your all Verilog + testbench`.
- Paragraph 167 requires `input.txt`, `weight.txt`, and `psum.txt`; paragraph 170 requires zero verification error compared with `psum.txt`.

The available reference template is `ece284fa25-main/project/core_tb.v`. No `project/core_tb.v` was found in the local `F:/projects/zynq_research/ECE 284/homework/ece284fa26` copy, which contains `hardware/`, `software/`, and `README.md`. No remote 2026 template was assumed or fetched.

The current testbench preserves the template's instruction mapping: `acc[33]`, pmem controls/address `[32:20]`, xmem controls/address `[19:7]`, OFIFO read `[6]`, unused IFIFO controls `[5:4]`, L0 read/write `[3:2]`, execute `[1]`, and load `[0]` (`Part3_TB/core_tb.v:114`–`:127`). `Part2_RTL/rtl/core.v:34`–`:40` and `corelet.v:39`–`:44` consume this mapping. No IFIFO is instantiated. L0 read is retained in the instruction bus but not decoded by the implementation; load/execute drive the actual L0 consumers. The requirement does not demand standalone L0-read semantics.

Both the historical template and current TB default to `psum_bw=16`; the explicit `.psum_bw(psum_bw)` connection at current `core_tb.v:130` is an addition, not a width mismatch. Unsigned 4-bit activation and signed 4-bit weight give a conservative 3×3×8 accumulation bound of `9*8*15*8 = 8640`, below the signed-16 limit. The extra `inst_relu` port (`core_tb.v:133`, `core.v:20`) is a documented interface extension used for stage7. The main requirement does not forbid extra controls or require a byte-identical template. It remains a compatibility caveat if a future official template specifies a frozen interface.

The `v2026` data-directory name is this repository's label for the Part4 naming scheme, not proof of an official 2026 template. The TB accepts `input.txt/weight.txt/psum.txt` and the 2025 names, rejects duplicate names for a role, and requires the generated `acc_address.txt` for traversal (`core_tb.v:265`–`:303`).

Part1's text has two different thresholds: paragraph016 says error `<10^(-5)`, while paragraph019's measure of success says `<10^-3`; both must be reported faithfully. Embedded strings `PART2_CORE_PASS` and `PART2_SRAM_PASS` in DOCX paragraphs101/121 are old result text, not independently rerun evidence.

## Stage and timing evidence

- Stage1: activation SRAM writes `Part3_TB/core_tb.v:360`–`:368`; weight SRAM writes `:419`–`:430`.
- Stage2: SRAM-to-L0 weight reads/writes `:435`–`:446`; eight L0-to-PE shifts `:451`–`:456`. `Part2_RTL/rtl/corelet.v:61`–`:75` reverses slots so channels end in the correct lanes.
- Stages3–4: activation SRAM read/L0 write at `core_tb.v:484`, then execute at `:487`.
- Stage5: finite OFIFO-valid wait `:494`, timeout increments `error` at `:500`, then OFIFO/psum-SRAM write at `:503`. Each output is drained before the next vector, compatible with the two-vector OFIFO.
- Stage6: nine psum SRAM reads and SFU accumulations `:574`–`:583`, followed by SRAM writeback at `:586`.
- Stage7: accumulated SRAM read `:602`, hardware `acc+relu` `:604`, SRAM writeback `:606`, hardware result comparison `:610`.
- Stored-region verification: `sfu_read` returns at a falling edge (`:216`–`:229`); accumulated and ReLU regions are read and compared at `:617`–`:623`.

The testbench drives controls on falling edges and registers them on rising edges (`core_tb.v:648`–`:665`). `corelet.v:126`–`:129` adds one decode register for L0 writes, load, and execute. This aligns L0 capture with the HW7 memory's registered read address (`sram_32b_w2048.v:19`–`:20`). SFU accumulation consumes the preceding read result, and the following write stores the settled SFU register. Reset clears the corelet but leaves SRAM contents intact. No force, hierarchical memory write, or golden-to-DUT data injection occurs in the testbench; expected arrays are used for comparisons and expected-output interpretation only.

## Fresh execution and reproducibility

Run `python -B docs/verify/2026-11-05/part3/run_parser_probes.py` from the repository root. It compiles the actual `Part2_RTL/filelists/core.f` sources plus the actual `Part3_TB/core_tb.v`, with Icarus Verilog-2001 and VCD disabled, then runs five isolated copied-data cases. `parser_probes.json` records source hashes, compile command, exit codes, and result markers. Compilation succeeded without diagnostics. Original sources and original vectors were not modified.

The installed Windows Icarus binary initially failed to launch inside the sandbox with `WinError 623`. The same authorized probe succeeded outside the sandbox. This was a tool-launch environment issue, not an RTL compile failure.
