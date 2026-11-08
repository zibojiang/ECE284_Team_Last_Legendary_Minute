# Part1 audit — 2026-11-05

Model/numerical checks pass; the documented notebook **Run All fails** on this checkout.

## Finding

- **P1 — Notebook provenance gate rejects the current checkout** (`Part1_VGGnet/ECE284_Part1.ipynb:164–165`, invoked at line 311). Executing its exact `source_check` function raises `ValueError: Source does not match the checkpoint: software\__init__.py`. All 12 byte hashes differ because checkout uses CRLF; after LF normalization 10 match. The other two (`uniform.py`, `train.py`) differ only in comments/formatting: both ASTs equal original files whose SHA256 matches the checkpoint. This blocks the default notebook before model checks/evaluation/export even though direct commands pass. No fix applied. Evidence: `source_provenance.json`, `source_provenance.diff`, `source_probe.log`.

## Measured results

- HEAD `01907130f849d750bd48e9973ed78ad3b3737d19`; best SHA256 `cff2ffd760d19baa81150bf85ad7c92f4207938f6af36553b16fb323e1f61160` unchanged.
- Fresh full validation, one CUDA run: **4598/5000 = 91.96%**. `accuracy_pass=false` in the native validation JSON is intentional: that flag applies only to full test.
- Actual forward hooks: **28/28** enabled W4A4 quantizers execute, each changes its input and exactly equals integer codes × scale. Target `features.27` is `[8,8,3,3]`, bias-free; `features.28=Identity`, `features.29=ReLU`; forward leaves model state unchanged.
- Three fresh fixed validation positions 0/1/2 (CIFAR training indices 16780/11584/32934), real next-layer prehook: errors **3.148572318e-7 / 5.681421271e-7 / 2.143024744e-7**, all strictly <1e-5; 384 output values. All exported file hashes verified.
- **13/13 distinct unit tests pass**. First pass: 11 pass and 2 environment errors from denied `torch.save` in sandbox Temp; only those 2 reran and passed in an audit-local temp directory. The synthetic resume/training test was excluded.
- Training evidence: 200 contiguous full-data epochs, 45,000/5,000 disjoint train/validation images, best epoch 178 at 91.96%, last epoch 200 at 91.50%; best/last embedded histories exactly match logs. No test-set metric enters model selection.
- Test **9179/10000 = 91.79%** is **historical**, linked by current checkpoint hash and verified source semantic equivalence; no test inference was repeated.

## Scope and evidence

`result.json` contains all findings, command arguments, log paths, counts and limits. `audit.json` includes per-quantizer forward observations. `validation.json` and `sample_00000`–`sample_00002` are fresh outputs. Source/checkpoint/log/notebook before/after hashes match. All audit sessions ended; no training, optimizer steps, fixes, commits or pushes were performed. Initial process inventory was sandbox-limited; process completion here refers to this audit's own recorded sessions.

The current requirements DOCX SHA256 is `e8b5eb5404286c6039ba96db8bde6ca7ec27c8ecfa6eec93944a1ec03ff9e893`; Part1 requires W4A4, >90%, 8→8/no following BN and true next-prehook comparison. Body error threshold is <1e-5; success text also lists <1e-3. This audit applies the stricter threshold. No claims about RTL or final packaging are made here.
