# Overnight task (limited usage plan): ECE 284 final project — Parts 1–4

You are working unattended overnight in my repo F:\projects\zynq_research\ECE284_Team_Last_Legendary_Minute. I am asleep and cannot answer, and I am on a limited usage plan, so work efficiently. Never stop to ask me anything: make the most reasonable decision, write it down, and keep going. Do not end your turn until Phase 3 (wrap-up) is finished or everything left is blocked. My goal is the best project in the class: correctness and real, reproducible evidence first, polish second.

SCOPE TONIGHT: Phase 0 → Phase 1 (audit Part1/Part2) → Phase 2 (Part3 + Part4 on the course template) → Phase 3 (wrap-up). Do NOT work on Quartus/Part5 or the FPGA board/Part6 tonight; only list them as next steps in the report.

## Phase 0 — Setup
1. Save this whole prompt verbatim to docs/overnight/2026-11-02/TASK.md. After every milestone, update docs/overnight/2026-11-02/PROGRESS.md (done, evidence paths, next step, open issues, "Needs Zibo"). If your context gets compacted, re-read both files before continuing.
2. Track the phases in your todo list.
3. Record git status, the current branch and git log -1 in PROGRESS.md. Create a local branch overnight/2026-11-02 from the current HEAD without stashing, resetting or discarding any uncommitted changes. Commit at each milestone, adding files by explicit path. Never push, never touch main, never rewrite history.
4. Read README.md, PROJECT_STATUS.md, docs/REQUIREMENTS_MATRIX.md and the Part1–Part4 READMEs. The requirements are in "ECE 284 Final Project要求.docx" at the repo root (bilingual; if no converter is installed, extract the text with Python zipfile + XML). Its last section, "25Fall ECE 284 — Final Project Deliverables", is last year's submission format; use it only as a hint about how TAs grade. ece284fa25-main/ is read-only course reference material.
5. Tools: Python + NumPy F:\Anaconda\python.exe, PyTorch env F:\Anaconda\envs\pytorch\python.exe, Vivado/XSim 2018.3 F:\Vivado\Vivado\2018.3\bin. Check whether Icarus Verilog (iverilog/vvp) is available. Record versions.
6. Before changing anything, run the existing checks listed in README.md once (Part2_RTL/run_checks.py, the Part4 unit tests, the Part3_TB/run.py commands) and save the results as the baseline. Record anything that already fails as pre-existing.

## Ground rules
- Never fabricate or estimate numbers. Every accuracy, cycle or error number you write must come from a run you did tonight (link the log) or be labeled historical. Unmeasured values are "TBD".
- Do not retrain or overwrite the Part1 checkpoint (best.pt, SHA256 cff2ffd7...). Evaluating and exporting with it is fine.
- Follow the repo conventions: RTL lives only in Part2_RTL/rtl/ and other Parts reference it by relative path; run outputs go to work/ (git-ignored); evidence worth keeping goes to results/ or evidence/. Never delete or overwrite earlier results; add new runs beside them.
- Do not install or upgrade tools, drivers or system software; no admin actions; no system settings changes. Do not modify anything outside the repo except scratch folders.
- If a command is denied or blocked by permissions, do not retry it or work around it. Log it under "Needs Zibo" and move on.
- Run long simulations in the background and poll their logs so a tool timeout cannot kill them. Never open a GUI. The README commands are PowerShell; adapt them to your shell. XSim breaks on spaces and non-ASCII characters in paths; keep work directories ASCII-only.
- Be economical with usage: read large files (logs, notebooks, reports, waveforms) selectively with grep/head instead of whole; iterate on a single image and run the full multi-image regression only at milestones; don't explore code unrelated to the task; use a subagent only for the final review in Phase 2.
- Time-box: if something makes no real progress for about 90 minutes, write down exactly where it is stuck and move on.
- If usage runs short, Phase 2 has priority over Phase 1. Always try to finish Phase 3.

## Phase 1 — Audit Part1 and Part2 (time-box about 45 minutes)
Write docs/overnight/2026-11-02/AUDIT.md:
- For each Part1 and Part2 requirement and "Measure of success" in the .docx: the exact evidence (file, command, number), PASS / GAP / RISK, and how a grader would check it.
- Improvements ranked by grade impact versus effort, given about 4 weeks to the Dec 1 presentation, split into must-fix / should-do / nice-to-have, including submission readiness (notebook + PDF export, relative paths, READMEs).
- Do not implement Part1/Part2 improvements tonight except trivial documentation fixes; everything else goes into the plan.
Verify these claims rather than assume them: VGG16 W4A4 QAT, validation 91.96% / test 91.79%; features.27 squeezed to 8→8 with the following BN removed; psum_recovered vs the real features.30 pre-hook error < 1e-5; unsigned 4-bit activations (ACT_UNSIGNED=1) and signed 4-bit weights. Part2: core = corelet + HW7 SRAMs (1 L1 bank, 8 psum banks, 11-bit addresses), 8x8 weight-stationary array, L0, OFIFO, SFU, signed 32-bit psum lanes, and a command-bus interface (cmd_valid/cmd_ready/...) with an internal controller.

## Phase 2 — Part3 + Part4 on the course template (most important)
This is the biggest grading gap: the course requires its testbench template, and our core's command interface does not fit it.
Reference: ece284fa25-main/project/core_tb.v (the 2025 template; the 2026 one is not released). For the exact text-file formats (bit order, 3 header lines, kij order, address files) read the relevant parts of ece284fa25-main/software/[Code14]_VGGNet_Hardware_Mapping.ipynb and ece284fa25-main/hardware/wk7/.
Template facts:
- core ports: clk, reset, inst[33:0], D_xmem[bw*row-1:0], ofifo_valid, sfp_out[psum_bw*col-1:0]. Parameters bw=4, psum_bw=16, row=col=8, len_kij=9, len_nij=36, len_onij=16, which match features.27 (4x4 output, 6x6 padded input).
- inst bits: [33] acc, [32] CEN_pmem, [31] WEN_pmem, [30:20] A_pmem, [19] CEN_xmem, [18] WEN_xmem, [17:7] A_xmem, [6] ofifo_rd, [5] ififo_wr, [4] ififo_rd, [3] l0_rd, [2] l0_wr, [1] execute, [0] load. There is no IFIFO this year. Activations are written from A_xmem 0, weights from 11'b10000000000.
- Files: activation_tile0.txt, weight_itile0_otile0_kij0..8.txt, out.txt (128-bit lines), and an accumulation-address file the template reads through acc_file but never opens. The 2026 text names input.txt / weight.txt / psum.txt, so support both naming schemes.
- The template has "..." placeholders and checks sfp_out during accumulation. The 2026 spec adds stage 6 (accumulate in SFU and store back to psum SRAM) and stage 7 (ReLU in SFU and store back). Implement and verify both.
- psum_bw is 16 in the template, while our lanes are 32-bit. 16 bits are enough for this layer (|psum| <= 15 x 8 x 8 x 9 = 8640 < 2^15); prove it in the design note and make the width a parameter.
- Last year's TAs compiled a plain `filelist` of relative paths with Icarus Verilog (ece284fa25-main/hardware/example/compiled is an iverilog 10.2 vvp file), then swapped in their own data files and checked that a wrong psum file FAILS.
Build:
1. Design note first (docs/overnight/2026-11-02/PART3_DESIGN.md, keep it short): template-compatible interface, per-stage timing, memory map, and how stages 6-7 are controlled. Keep inst[33:0] identical to the template; put any extra control in clearly documented extra bits.
2. A template-compatible core/corelet that reuses the verified PE array, L0, OFIFO, SFU and SRAM blocks, with the testbench as the controller. Keep the existing command-interface design and its regressions passing (for example as a controller wrapper on top of the new core; it will later serve as the host interface for an FPGA-board demo). corelet must still exclude the SRAMs, because Part5 maps corelet only.
3. Part3 (in Part3_TB/): core_tb.v = the template with every placeholder filled, all 7 stages, an error counter and clear PASS/FAIL marker lines. Keep the professor's header. Write the TB and RTL in plain Verilog-2001: they must also compile with xvlog without --sv (a proxy for iverilog). If iverilog is available, run it too.
4. Part4 (in Part4_Verification/): a generator that writes the template-format files (both naming schemes) for the squeezed layer from the existing Part1 checkpoint/exports, for the 3 existing validation images (more only if cheap), with a manifest + SHA256, an independent golden, and a runner that executes the template TB per image in XSim (and iverilog if available).
5. Acceptance: zero mismatches on every image for raw psum, accumulated and ReLU outputs; a corrupted expected file and a corrupted weight file must both FAIL; all existing regressions still pass. Also add a script that assembles a submission-style folder (verilog/, datafiles/, sim/ with a relative filelist) into a git-ignored location and runs it from its own directory.
6. Before marking Phase 2 done, have one independent subagent review the diff against the requirements and re-run the regression from a clean work directory.
The template header says not to distribute it: never put template-derived files anywhere public, and note in the report that the GitHub repo must stay private.

## Phase 3 — Wrap-up (always)
- Update the README.md status table, PROJECT_STATUS.md, docs/REQUIREMENTS_MATRIX.md and every Part README you touched (facts only, with evidence links).
- Write docs/overnight/2026-11-02/MORNING_REPORT.md in Simplified Chinese (technical terms in English): a per-Part status table (before -> after, evidence link); files changed; every test command run and its PASS/FAIL; "Needs Zibo" (things only I can do); what is left unfinished and exactly where to resume; next steps for Part5 (Quartus 19.1 flow on the new corelet: update the virtual-pin/toggle-rate port lists in Part5_FPGA/config/compile.tcl) and for a Part6 alpha running the design on my ALINX AX7020 (Zynq XC7Z020) board; a ranked list of alpha options (on-board demo, WS/OS reconfiguration, 2-bit/4-bit SIMD, sparsity/zero-skipping, multi-layer or tiled verification, ...) with effort and expected payoff; risks.
- Make a final commit on the branch. Do not push.
