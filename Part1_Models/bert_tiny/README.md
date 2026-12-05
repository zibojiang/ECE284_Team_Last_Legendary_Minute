# BERT-tiny：W4A4 模型与 8×8 阵列映射

本模块已集成到 `Part1_Models/bert_tiny`，包含模型、量化训练、整数参考、矩阵分块调度、testbench 和回归测试。RTL 从 [Part2_RTL/designs/team_baseline](../../Part2_RTL/designs/team_baseline/) 编译，使用该变体的 32-bit 部分和及课程扩展接口。它与 `Part2_RTL/rtl` 的 16-bit 默认基线分别维护。

来源为团队仓库 `CreamPumpkinCat/ece284-final-project` 的 `alpha-nlp` 分支，固定提交 `4379cbc773dbb2e77a6c6953107ad4361f6263aa`；每文件原始 blob、SHA256 和本次适配记录见 [INTEGRATION.json](INTEGRATION.json)。源快照保留在 `Team_Repo/onboard`。RTL 身份检查读取 Part2 的 `provenance.json` 并核对固定 Git blob，不依赖当前项目的 HEAD 或 origin/main。

下文准确率、10 句 RTL 验证和性能数据来自导入的历史结果，迁移不会重新训练或把历史结果标作本次运行。`results/` 原始字节与旧路径记录保留；当前脚本能将其中 `alpha/nlp/work/...` checkpoint 引用解析到本目录的 `work/...`。预训练模型、训练 checkpoint、数据集缓存及完整句子仿真文件需要单独准备。

**执行边界：** 22 个矩阵乘法可在 RTL 仿真中执行；embedding、LayerNorm、softmax 和重标定等步骤仍在 host。BERT 调度尚未上板。以下时延/能耗是团队基线的历史工具估计推导值，不是当前工程整体实测。

## Original method and archived evidence

Course option "Mapping other networks, e.g. ResNet / NLP". The array of this
project was built for one 3x3 convolution of VGG16. Here the same RTL, with not
a single line changed, runs **every matrix product of a BERT-tiny text
classifier**: all linear layers, both attention products, the pooler and the
classifier. Only the controller schedule (which is the testbench in this
design) and the software are new.

| | Result |
|---|---|
| RTL change | No arithmetic changes to the imported team baseline; new runs verify its pinned provenance and record file hashes |
| Model | BERT-tiny with 4-bit weights and 4-bit activations (W4A4), attention included |
| Accuracy | SST-2 dev: 82.45% at W4A4 against 83.03% in FP32. AG News test: 93.03% against 92.87% |
| On the array | All 22 matrix products of a sentence, 100% of its multiply-accumulates (10.3 million for an average SST-2 sentence) |
| RTL evidence | 10 real sentences, 220 calls, 921,280 result values compared with the integer model, 0 mismatches; the logits recomputed from the RTL outputs are identical |
| Cost | 483k clocks for an average SST-2 sentence: 7.1 ms at the 67.91 MHz Fmax estimate of Part 5 (9.7 ms at 50 MHz), about 1.8 mJ |

No new FPGA run was made for this part. The imported RTL files retain their source bytes, so the
source project's Part 5 compile of `corelet` and the AX7020 board run of `core` (with the conv
schedule) apply to the same sources; the new schedule itself is verified in RTL
simulation only.

## 1. Motivation

A convolution layer and a transformer layer look different, but for the
hardware they are the same thing: sums of 4-bit products. One sentence of T
tokens through BERT-tiny (2 layers, hidden size 128, 2 heads, FFN 512) needs
393,216 x T multiply-accumulates in linear layers and 512 x T^2 in attention,
about 10 million for an average SST-2 sentence, against 9,216 useful ones for
the VGG layer of Parts 1 to 3. The question of this part is whether the 8x8
W4A4 array with its two SRAMs and its SFU is general enough for that, with the
RTL untouched. Five things stand in the way:

| Obstacle | Why it is one | How it is solved here |
|---|---|---|
| Matrices are 128, 512 or T wide, the array is 8x8 | One weight tile holds 8 inputs x 8 outputs | Tiling: input tile k plays the role of a kernel tap, token t the role of a pixel, the SFU adds the taps (Section 2.2) |
| Transformer activations are signed | The MAC treats the activation as unsigned 4-bit | Store q + 8 and fold -8 x (row sum of the weights) into a constant (Section 2.1) |
| Biases and that constant must be added | The host cannot write PMEM, and the SFU only adds PMEM words | "Bias taps": the array itself computes the constant from a weight tile and a fixed activation vector |
| Attention multiplies data by data (Q.K^T, P.V) | A weight-stationary array expects stored weights | The 4-bit codes of K and V are loaded as the weight tiles of that sentence |
| Accuracy at 4 bits, attention included | The products inside attention must be quantized as well, not only the linear layers | Quantization-aware training with learnable steps and distillation from the FP32 model (Section 2.3) |

## 2. Method

### 2.1 One hardware primitive

Every matrix product of the model is brought into one form
([nlpmap/primitive.py](nlpmap/primitive.py) is its executable specification):

    y[t][o] = f( sum_i w[o][i] * x[t][i] + c[o] )

with x unsigned 4-bit codes for T <= 64 positions (a bound chosen for the
schedule, equal to the FIFO depth of the core), w signed 4-bit codes, c an
integer per output, y a signed 32-bit integer, and f the identity or the ReLU
of the SFU.

- **Signed inputs.** A signed code q in [-8, 7] is stored as q + 8. Since
  sum w x (q + 8) = sum w x q + 8 x sum w, the correction -8 x sum_i w[o][i]
  goes into c[o] together with the integer bias.
- **Constants through the array.** A weight tile with entries in [-7, 7],
  executed once on the activation vector (15, 15, 15, 15, 15, 15, 15, 1),
  yields any integer in [-742, 742] in each of its 8 columns. Larger constants
  take more such bias taps. The SFU adds the tap like any other partial sum.
- **Attention.** Scores of one head: x = codes of Q (T x 64), w = codes of K
  (T outputs x 64), so y[t][u] = sum_j Q[t][j] K[u][j]. Context: x = the 4-bit
  codes of the attention probabilities (T x T, unsigned), w = codes of V
  transposed (64 outputs x T), c = 0. The "weights" of these two products are
  data of the sentence and are loaded for every sentence.

### 2.2 Tiling and the control schedule

```
          input tiles (8 lanes each)
          k=0    k=1   ...  k=K-1         one tile pass (m, k):
 m=0    [ 8x8 ][ 8x8 ]     [ 8x8 ]         8 weight words  -> XMEM -> L0 -> load tokens
 m=1    [ 8x8 ][ 8x8 ]     [ 8x8 ]         T activations   -> XMEM -> L0 -> execute tokens
 ...                                        T result vectors -> OFIFO -> PMEM
 m=M-1  [ 8x8 ][ 8x8 ]     [ 8x8 ]        per output tile m and position t:
          weight matrix, d_out x d_in       SFU adds the K taps and the bias taps,
          (K = d_in / 8, M = d_out / 8)     optional ReLU, result stays in PMEM
```

The core has no controller: a 34-bit instruction word and three side signals
drive it every clock, and in the course design the testbench plays that role.
[nlpmap/schedule.py](nlpmap/schedule.py) generates this word stream for one
primitive call, one word per clock, with every latency of the RTL resolved in
advance, and [tb/nlp_matmul_tb.v](tb/nlp_matmul_tb.v) only plays it and records
what the core returns. Three properties of the RTL make the schedule compact:

- XMEM read, L0 push and L0 pop form a three-stage pipeline that moves one
  word per clock.
- Load and execute tokens travel through the array on the same registers, so
  an execute token always sees the weights of the loads issued before it.
  Weights and activations are therefore streamed back to back, without waiting
  for `array_busy` as the course testbench does. The comments in the RTL ask
  the controller to fence loads and executes with `array_busy`; the schedule
  relies on the token order instead, and the RTL simulation is what verifies
  that this is safe.
- An execute issued at clock t can be popped from the OFIFO at t + 16, so the
  pops into PMEM run in parallel with the following executes.

Both SRAMs have 2,048 words, less than a layer needs (FFN 1 alone has 8,192
weight words). XMEM is therefore a staging buffer: 8 weight words per tile
pass, plus as many activation tiles as fit (a "segment"). PMEM holds the raw
tap results of one group of taps and the running sums. A call costs about

    M x K x (T + 16)  +  M x T x (K + taps + 2)  +  K x T  +  M x T   clocks

(tile passes, SFU accumulation, activation writes, read-out; ReLU adds
3 x M x T). `schedule.check_program` replays the conditions under which the
RTL raises its sticky `error` flag, and
[nlpmap/coremodel.py](nlpmap/coremodel.py) is a functional model of the core
that executes the same programs about a thousand times faster than the RTL
simulation.

### 2.3 The 4-bit model

- **Model.** `google/bert_uncased_L-2_H-128_A-2` (BERT-tiny, Turc et al.,
  2019), fine-tuned per task. The FFN activation is changed from GELU to ReLU
  so that the SFU ReLU implements it and its output is unsigned.
- **Quantizers.** Learned step sizes (LSQ, Esser et al., 2020). Inputs of
  linear layers: signed 4-bit; FFN 2 input and attention probabilities:
  unsigned 4-bit; weights and the K and V operands: symmetric in [-7, 7];
  biases: rounded to the product grid, so they are exact integers.
- **Training.** FP32 ReLU model first, then quantization-aware training from
  it with logit distillation (weight 1) plus the label loss.
- **Two forward paths.** `fake` (fake quantization, for training) and `int`:
  every matrix product is computed on integer codes exactly as the primitive
  defines it, and only then scaled. The `int` path is the software reference
  of the hardware; its 22 calls per sentence can be recorded and exported.
- **What stays on the host, in floating point:** embedding lookup, LayerNorm,
  softmax, residual additions, the rescaling and re-quantization between
  products (divide by the learned step, round, clamp to 4 bits), and tanh of
  the pooler. None of them is a matrix product.

### 2.4 Verification chain

1. The primitive, the tiling and the bias taps are unit-tested against plain
   integer loops ([tests/](tests/)).
2. `int` path against `fake` path: same predictions on the full evaluation
   sets, and every recorded call accepted by the primitive specification.
3. Every generated program passes the control-level checker; the functional
   model reproduces the integer reference.
4. **RTL simulation** (Icarus Verilog, sources taken from `Part2_RTL/designs/team_baseline/hardware/rtl`
   unchanged): every output word of every call of real sentences is compared
   with the integer reference.
5. **Closed loop**: the inference is repeated with every integer result
   replaced by the word the RTL returned; logits and prediction must be
   identical.

## 3. Results

### 3.1 Accuracy at 4 bits

![Accuracy of every configuration](figures/accuracy.png)

| Configuration | SST-2 dev (872) | AG News test (7,600) |
|---|---|---|
| FP32, GELU (the original activation) | 82.91% (723) | |
| FP32, ReLU (teacher and starting point) | 83.03% (724) | 92.87% (7,058) |
| W4A4 linear layers | 82.68% (721) | |
| W4A4 linear layers and attention | 83.14% (725) | 92.99% (7,067) |
| **W4A4 everything, classifier included (final)** | **82.45% (719)** | **93.03% (7,070)** |

- All numbers are from the integer path, the one the hardware reproduces. It
  gives the same prediction as the fake-quantization path for every sentence
  of both sets (0 of 872 and 0 of 7,600 differ), and every recorded call
  matches its floating-point counterpart to better than 5e-6 (checked on all
  872 SST-2 dev sentences and on the 5,000 AG News hold-out sentences).
- The differences are inside the noise. One binomial standard error is 1.3
  points on SST-2 and 0.3 points on AG News, and other seeds of the final
  configuration give 81.42% and 82.91% (SST-2) and 92.87% (AG News). The
  supported statement is that 4-bit quantization of the whole encoder,
  attention included, costs no accuracy that these test sets can resolve, not
  that it is free or that one configuration beats another.
- Caveats: SST-2 has no labelled test set, so its dev set is also the model
  selection set. AG News is selected on a 5,000-example hold-out of the
  training set and tested once; 25 of its 7,600 test examples have a
  token-identical copy in the training set, a property of the dataset
  ([results/ag_news_duplicates.json](results/ag_news_duplicates.json)).

Full tables, seeds and ablations: [results/accuracy_tables.md](results/accuracy_tables.md).

### 3.2 Bit-exact on the unmodified RTL

<!-- RTL_TABLE_BEGIN -->
| Task | Sentence | Tokens | Ops bit-exact | Results compared | Mismatches | Clocks | Time at 67.91 / 50 MHz | Energy at 50 MHz | MAC/clock | Label | Integer model | From RTL outputs | Logit difference |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| sst2 | 2 | 24 | 22 / 22 | 63,874 | 0 | 459,469 | 6.77 / 9.19 ms | 1.70 mJ | 21.2 | 1 | 1 | 1 | 0.0 |
| sst2 | 6 | 8 | 22 / 22 | 20,866 | 0 | 220,101 | 3.24 / 4.40 ms | 0.81 mJ | 14.5 | 0 | 0 | 0 | 0.0 |
| sst2 | 9 | 40 | 22 / 22 | 108,930 | 0 | 713,845 | 10.51 / 14.28 ms | 2.64 mJ | 23.2 | 0 | 0 | 0 | 0.0 |
| sst2 | 104 | 55 | 22 / 22 | 153,030 | 0 | 963,701 | 14.19 / 19.27 ms | 3.56 mJ | 24.1 | 1 | 1 | 1 | 0.0 |
| sst2 | 130 | 16 | 22 / 22 | 42,114 | 0 | 338,601 | 4.99 / 6.77 ms | 1.25 mJ | 19.0 | 0 | 0 | 0 | 0.0 |
| sst2 | 203 | 4 | 22 / 22 | 10,434 | 0 | 162,549 | 2.39 / 3.25 ms | 0.60 mJ | 9.9 | 0 | 0 | 0 | 0.0 |
| ag_news | 1 | 64 | 22 / 22 | 180,356 | 0 | 1,132,466 | 16.68 / 22.65 ms | 4.18 mJ | 24.1 | 3 | 3 | 3 | 0.0 |
| ag_news | 38 | 50 | 22 / 22 | 138,132 | 0 | 881,740 | 12.98 / 17.63 ms | 3.26 mJ | 23.9 | 0 | 0 | 0 | 0.0 |
| ag_news | 440 | 56 | 22 / 22 | 156,036 | 0 | 979,263 | 14.42 / 19.59 ms | 3.62 mJ | 24.1 | 2 | 3 | 3 | 0.0 |
| ag_news | 2939 | 18 | 22 / 22 | 47,508 | 0 | 371,400 | 5.47 / 7.43 ms | 1.37 mJ | 19.7 | 2 | 3 | 3 | 0.0 |

Total: 10 sentences, 220 of 220 ops bit-exact, 921,280 results compared, 0 mismatches, 6,223,135 simulated clocks. The source run recorded RTL identical to its own origin/main with no local modification; this statement describes that archived run.

Time is the program length divided by the clock: 67.91 MHz is the slow-corner Fmax estimate of `corelet`, 50 MHz the clock of the power estimate (184.76 mW, vectorless). SRAM timing, the controller and the host-side steps between the 22 calls are not included.
<!-- RTL_TABLE_END -->

- **Closed loop.** For each of these sentences the inference was repeated
  with all 22 integer results replaced by the words read back from the RTL.
  Logits and predictions are identical to the integer model (difference
  exactly 0.0). Two of the AG News sentences are misclassified, by the RTL
  exactly as by the model: the hardware reproduces the model, errors included.
- **Corner cases covered by these sentences.** 4 to 64 tokens (64 is the upper
  bound of the schedule), calls with two bias taps (AG News, attention output
  projection and one attention score product), and FFN 2 from 32 tokens on,
  where the inputs no longer fit XMEM and the schedule switches to segments
  (the sentences of 40, 50, 55, 56 and 64 tokens).
- **Negative controls** ([tests/test_rtl.py](tests/test_rtl.py)): one flipped
  weight bit changes the RTL result, and one illegal control word sets the
  `error` flag of the core in the clock the checker predicts.
- **Wider coverage with the functional model.** The RTL simulation takes
  about 19 ms per clock, 33 CPU-hours for these ten sentences. The
  functional model returns the same captured words as the RTL for all 220
  calls above (115,406 words,
  [results/model_vs_rtl.json](results/model_vs_rtl.json)) and was therefore
  run on more sentences: all 872 SST-2 dev sentences and 760 random AG News
  test sentences, 35,904 calls, 163,133,372 result values, 0 mismatches against the
  integer model.

### 3.3 What it costs

Program lengths are exact for every sentence of both evaluation sets (the
length depends only on the dimensions and the number of bias taps).

| | SST-2 dev, 872 sentences | AG News test, 7,600 sentences |
|---|---|---|
| Tokens per sentence, mean (max) | 25.2 (55) | 50.0 (64) |
| Clocks per sentence, mean (max) | 482,881 (963,701) | 885,414 (1,132,547) |
| Time at 67.91 MHz, mean (max) | 7.11 ms (14.19 ms) | 13.04 ms (16.68 ms) |
| Time at 50 MHz, mean (max) | 9.66 ms (19.27 ms) | 17.71 ms (22.65 ms) |
| Energy at 50 MHz and 184.76 mW, mean | 1.78 mJ | 3.27 mJ |
| Array MACs per clock | 21.4 (33% of the peak of 64) | 23.8 (37%) |

![Latency against sentence length](figures/latency_vs_tokens.png)
![Where the clocks go](figures/cycle_breakdown.png)

- **Reading the numbers.** Time is program length divided by the clock.
  67.91 MHz is the slow-corner Fmax estimate of the team baseline `corelet` from its archived Part 5 and
  50 MHz the clock of its power estimate (vectorless, 184.76 mW in total).
  The two SRAMs, a controller and the host-side steps between the 22 calls
  are not in these numbers, so they describe the array, not a system.
- **Where the clocks go** (SST-2 mean): the two FFN layers 63%, the four
  projections 32%, the two attention products 4.6%, pooler and classifier 1.1%.
- **Utilization.** The array performs 21 to 24 multiply-accumulates per
  clock, a third of its peak. The datapath bounds this below one half: every
  partial sum is written to PMEM by the OFIFO and read back by the SFU, and
  PMEM has a single port. Each tile pass also spends 16 clocks moving its 8
  weight words through XMEM. For context, the course testbench of the conv
  layer (written for verification, with waits and read-back checks) reaches
  6.0.

### 3.4 What runs where

| | SST-2 (mean per sentence) | AG News (mean per sentence) |
|---|---|---|
| Multiply-accumulates in matrix products | 10,290,780 | 21,000,981 |
| of these on the array | 100% (22 products) | 100% (22 products) |
| Linear layers / attention products / head | 96.2% / 3.7% / 0.2% | 93.6% / 6.4% / 0.1% |
| Host-side element operations (not MACs) | about 180,000 | about 371,000 |

Details and formulas: [results/mac_coverage.json](results/mac_coverage.json).

## 4. Limits

- **Simulation only.** The schedule has not been run on a board. The RTL is
  the board-proven one, but the controller for it exists only as a program
  file. The stream is long (483k words for an average sentence) and regular
  (nested loops over tiles and positions), so a real system would generate it
  with a small sequencer; that sequencer is not built.
- **Ten sentences on the RTL.** The other sentences rest on the functional
  model, which is itself checked against the RTL on those ten.
- **The host still works in floating point** between the products
  (LayerNorm, softmax, rescaling). An integer-only encoder in the style of
  I-BERT (Kim et al., 2021) would be the next step.
- **Derived time and energy.** Clock counts are exact; milliseconds and
  millijoules are those counts multiplied by FPGA tool estimates.
- **Sentences of at most 64 tokens.** The bound is a choice of the schedule
  (it equals the FIFO depth of the core, so no FIFO can overflow whatever the
  timing); longer bursts were not tried. 16% of the AG News test sentences
  reach this limit, truncated or exactly that long.
- **Accuracy claims** are limited as stated in Section 3.1.

## 5. Reproduce

All commands run from this project's repository root with the `pytorch` environment
(PyTorch, transformers, datasets) and Icarus Verilog on the PATH. The
pretrained checkpoint and the two datasets come from the Hugging Face cache.

```bash
PY="python -B"                      # F:/Anaconda/envs/pytorch/python.exe -B on the author's machine
export HF_HUB_OFFLINE=1 HF_DATASETS_OFFLINE=1
$PY -m unittest discover -s Part1_Models/bert_tiny/tests -p "test_*.py"        # offline unit tests and small RTL cases

# training: every configuration of the tables (the FP32 teachers sort first; 2 to 10
# minutes per run on one GPU), two more seeds of the final models, then the summaries
for c in Part1_Models/bert_tiny/configs/*.json; do $PY Part1_Models/bert_tiny/scripts/train.py --config $c; done
$PY Part1_Models/bert_tiny/scripts/train.py --config Part1_Models/bert_tiny/configs/sst2_e4_w4a4_all.json --seed 1 \
    --out Part1_Models/bert_tiny/work/runs/sst2_x3_e4_seed1
$PY Part1_Models/bert_tiny/scripts/train.py --config Part1_Models/bert_tiny/configs/sst2_e4_w4a4_all.json --seed 2 \
    --out Part1_Models/bert_tiny/work/runs/sst2_x4_e4_seed2
$PY Part1_Models/bert_tiny/scripts/train.py --config Part1_Models/bert_tiny/configs/ag_news_a2_w4a4_all.json --seed 1 \
    --out Part1_Models/bert_tiny/work/runs/ag_news_x1_a2_seed1
$PY Part1_Models/bert_tiny/scripts/collect_results.py
$PY Part1_Models/bert_tiny/scripts/evaluate.py --checkpoint Part1_Models/bert_tiny/work/runs/sst2_e4_w4a4_all/best.pt \
    --op_error_sentences 0 --out Part1_Models/bert_tiny/results/sst2_e4_eval.json
$PY Part1_Models/bert_tiny/scripts/evaluate.py --checkpoint Part1_Models/bert_tiny/work/runs/ag_news_a2_w4a4_all/best.pt \
    --op_error_sentences 0 --out Part1_Models/bert_tiny/results/ag_news_a2_eval.json
$PY Part1_Models/bert_tiny/scripts/check_duplicates.py

# real sentences: export, RTL simulation, closed loop, accounting
$PY Part1_Models/bert_tiny/scripts/export_cases.py --task sst2
$PY Part1_Models/bert_tiny/scripts/export_cases.py --task ag_news --find_two_tap
$PY Part1_Models/bert_tiny/scripts/run_rtl.py --cases Part1_Models/bert_tiny/work/cases --out Part1_Models/bert_tiny/work/sim/real \
    --jobs 26 --summary Part1_Models/bert_tiny/results/rtl_real.json            # about 1.3 hours on 26 threads
$PY Part1_Models/bert_tiny/scripts/crosscheck_model_rtl.py --cases Part1_Models/bert_tiny/work/cases \
    --sim Part1_Models/bert_tiny/work/sim/real --jobs 24
$PY Part1_Models/bert_tiny/scripts/replay_from_rtl.py --task sst2 --cases Part1_Models/bert_tiny/work/cases \
    --sim Part1_Models/bert_tiny/work/sim/real --out Part1_Models/bert_tiny/results/replay_sst2.json
$PY Part1_Models/bert_tiny/scripts/replay_from_rtl.py --task ag_news --cases Part1_Models/bert_tiny/work/cases \
    --sim Part1_Models/bert_tiny/work/sim/real --out Part1_Models/bert_tiny/results/replay_ag_news.json
$PY Part1_Models/bert_tiny/scripts/mac_accounting.py
$PY Part1_Models/bert_tiny/scripts/dataset_cycles.py --task sst2 --jobs 24 --model_sentences 872
$PY Part1_Models/bert_tiny/scripts/dataset_cycles.py --task ag_news --jobs 24 --model_sentences 760
$PY Part1_Models/bert_tiny/scripts/hw_report.py
$PY Part1_Models/bert_tiny/scripts/make_figures.py
```

Checkpoints, op cases and simulation output go to `Part1_Models/bert_tiny/work/`, which Git
ignores; `Part1_Models/bert_tiny/results/` holds the small evidence files. The ablation and
learning-rate sweep runs that appear as extra rows in
[results/accuracy_tables.md](results/accuracy_tables.md) were made with
command-line overrides of these configurations; their settings are recorded
under `extra_runs` in `results/accuracy_summary.json`. `collect_results.py
--check` also compares with the earlier summaries `sst2_final.json` and
`ag_news_final.json` and needs those extra runs as well.

## 6. Files

| Path | Content |
|---|---|
| [nlpmap/primitive.py](nlpmap/primitive.py) | Specification of the hardware primitive, tiling, bias taps, case files |
| [nlpmap/quant.py](nlpmap/quant.py), [nlpmap/model.py](nlpmap/model.py), [nlpmap/train_lib.py](nlpmap/train_lib.py), [nlpmap/data.py](nlpmap/data.py) | Quantizers, the quantized BERT-tiny with its two forward paths, training, data |
| [nlpmap/export.py](nlpmap/export.py) | Real sentences as op cases, closed-loop replay |
| [nlpmap/schedule.py](nlpmap/schedule.py), [nlpmap/hwio.py](nlpmap/hwio.py) | Control-program generator, legality checker, cycle counter, word formats |
| [nlpmap/coremodel.py](nlpmap/coremodel.py) | Functional model of the core |
| [nlpmap/rtlsim.py](nlpmap/rtlsim.py), [tb/nlp_matmul_tb.v](tb/nlp_matmul_tb.v) | RTL simulation of a case, the program player |
| [nlpmap/part5.py](nlpmap/part5.py) | Archived team-baseline Fmax/power and their measurement boundary |
| [scripts/](scripts/) | Command-line entry points, all used in Section 5 |
| [tests/](tests/) | Unit tests of every layer of the flow |
| [results/](results/) | Evidence: accuracy, export, RTL run, replay, cycles, MAC accounting |

References: Turc et al., "Well-Read Students Learn Better", 2019 (BERT-tiny);
Esser et al., "Learned Step Size Quantization", ICLR 2020; Kim et al.,
"I-BERT: Integer-only BERT Quantization", ICML 2021.
