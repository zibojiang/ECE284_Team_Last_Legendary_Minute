# Part 1: From-Scratch VGG16 W4A4 QAT

The implemented workflow is dataset preparation, randomly initialized quantization-aware training with CIFAR-10 class labels, and accuracy evaluation. The label-supervised objective is cross-entropy. Quantization is active from the first training update.

The [project requirements](../../project_requirement.md) require accuracy strictly greater than 90%, a convolution with 8 input and 8 output channels and no following BatchNorm, and integer-recovered partial sums including ReLU with maximum absolute error strictly below `1e-5` against the next layer's pre-hook input. Full CIFAR-10 training has not yet been performed, so no final accuracy is claimed. Synthetic execution checks do not establish these acceptance results.

## Model and Quantization

The model follows the course CIFAR VGG16 structure: 13 convolutions, the course pooling positions, and a 512-to-10 classifier. The hardware target is fixed at `features.27`, which operates on a 4x4 feature map for a 32x32 input:

- `features.24` produces 8 channels.
- `features.27` is a bias-free 8-to-8, 3x3 convolution with padding 1.
- `features.28` is `Identity`, replacing the target's BatchNorm while preserving module indices.
- `features.29` applies ReLU, and `features.30` accepts the resulting 8 channels.

All convolution and classifier inputs and weights use learned per-tensor 4-bit steps. Weight codes are signed symmetric `[-7, 7]`. The first convolution uses signed activation codes `[-8, 7]` because normalized RGB inputs contain negative values; subsequent inputs follow ReLU and use unsigned codes `[0, 15]`. All zero points are zero. The classifier bias remains floating point.

With positive step `s`, fake quantization computes `clamp(round(x / s), qmin, qmax) * s`. Rounding uses a straight-through gradient, with LSQ-style scaling for step gradients. Training executes floating-point operations on quantized values; it does not store packed 4-bit tensors or execute the full network on integer hardware.

Before the first optimizer update, 16 training batches initialize activation scales and BatchNorm running statistics. Calibration runs with quantization enabled, the model in training mode, and gradients disabled. Convolution/classifier weights and biases do not change during calibration. Activation observers are then disabled, and quantization steps learn through gradient updates. Resume does not repeat calibration.

## Dataset and Necessary Commands

Run commands from the project root in the existing environment:

```bash
conda activate ece284
```

Download and verify CIFAR-10:

```bash
python -m software.training.data --data-root data --download
```

The official training pool is split into 45,000 training and 5,000 validation examples using split seed 284. Validation indices are the first 5,000 entries of the seeded permutation and use a separate dataset instance without random augmentation. The official 10,000-image test set is reserved for final evaluation.

Normalization uses mean `(0.491, 0.482, 0.447)` and standard deviation `(0.247, 0.243, 0.262)`. Training applies random cropping to 32x32 with padding 4 and random horizontal flipping. Validation and test transforms only convert to tensors and normalize. Downloads require explicit `--download`; training otherwise uses the local dataset.

Start QAT from random initialization:

```bash
python -m software.training.train --config configs/qat_w4a4.json \
  --data-root data --device auto --run-dir artifacts/runs/qat_w4a4
```

The single configuration specifies 200 epochs, batch size 128, SGD with initial learning rate 0.04, momentum 0.9, and weight decay `1e-4`. Five warmup epochs precede cosine decay to `1e-5`. BatchNorm running statistics are frozen after 180 completed epochs. These settings are an initial experiment plan, with the resulting accuracy to be measured.

`--device auto` selects CUDA, MPS, or CPU in that order. For a fresh run, `--batch-size` can be reduced to fit available memory. Use a fresh output directory whenever starting a new experiment.

Measure final accuracy using the validation-selected checkpoint:

```bash
python -m software.training.evaluate \
  --checkpoint artifacts/runs/qat_w4a4/best.pt \
  --data-root data --split test --device auto --require-accuracy \
  --output artifacts/runs/qat_w4a4/final_test.json
```

The evaluator runs the QAT model in float32 and writes loss, accuracy, sample count, and acceptance status. `--require-accuracy` exits with status 2 unless the complete real 10,000-image test set produces accuracy strictly greater than 90% with the required W4A4 and 8-to-8 architecture. Synthetic or partial evaluations cannot pass this gate. The layer-recovery requirement is checked separately below.

## Checkpoints and Resume

Each run saves `config.json`, `run.json`, `metrics.jsonl`, `summary.json`, validation-selected `best.pt`, and latest `last.pt`. The checkpoints contain native model metadata, learned quantization steps, optimizer/scheduler states, random-number states, and metric history.

Continue an interrupted run with:

```bash
python -m software.training.train \
  --resume artifacts/runs/qat_w4a4/last.pt --device auto
```

Resume accepts the latest native `last.pt` in its original run directory. It preserves the planned epochs, batch size, training/validation coverage, and data-loader generator. Metric history is restored from the atomic checkpoint, repairing log entries that may have been written ahead of a checkpoint during a crash. If the latest checkpoint is also the best epoch, it repairs an incomplete best-checkpoint save. Numerical reproducibility across different devices is not assumed.

Use `--stop-after-epochs 2` when starting a run to stop after two epochs while preserving the configured 200-epoch schedule for a later resume. In contrast, `--epochs` changes the total plan for a fresh run.

For a small execution check without downloading data:

```bash
python -m unittest discover -s verification/tests -v
python -m software.training.train --config configs/qat_w4a4.json \
  --synthetic --epochs 1 --batch-size 2 \
  --max-train-batches 2 --max-eval-batches 1 \
  --device cpu --run-dir artifacts/runs/smoke_qat
```

Synthetic data uses a 64-image pool split into 48 training and 16 validation examples, plus 16 separate test examples. Its images and labels cannot support a CIFAR-10 accuracy claim. Keep these outputs separate from actual experiment runs.

## Integer Export and Hook Comparison

Export a validation case from the trained checkpoint:

```bash
python -m software.export.export_layer \
  --checkpoint artifacts/runs/qat_w4a4/best.pt \
  --data-root data --split validation --sample-index 0 \
  --output-dir artifacts/vectors/qat_w4a4_validation_0000
```

The exporter runs on CPU in float32 by default. It captures and clones the target convolution's input and the next convolution's pre-hook input. Because a convolution pre-hook runs before its internal activation quantizer, the exporter explicitly quantizes the target input to obtain integer codes. The next pre-hook captures the target's ReLU output before the next convolution requantizes it.

An independent NumPy int64 reference implements convolution with the recorded stride, padding, and dilation:

```text
psum_raw = integer_convolution(input_codes, weight_codes)
psum_relu = max(psum_raw, 0)
psum_recovered = psum_relu * activation_scale * weight_scale
maximum_absolute_error = max(abs(psum_recovered - next_layer_pre_hook_input))
```

The maximum absolute error must be strictly below `1e-5`. The manifest's `fp32_numerical_gate_passed` field also requires a passing CPU float32 replay with matching integer input and weight codes. A float64 diagnostic cannot replace this float32 check. The CLI exits with status 1 if the primary comparison fails, status 2 if only the diagnostic passes, and status 0 when the primary and float32 gates pass.

The case contains `input.txt`, `weight.txt`, post-ReLU `psum.txt`, raw and per-kernel partial sums, captured NumPy arrays, and `manifest.json`. Text files contain one signed decimal integer per line in C order. Input/output layout is NCHW and weight layout is OIHW. The manifest records shapes, quantization scales, code ranges, overflow bounds, checkpoint provenance, checksums, and comparison results.

Each target output reduces 72 products. The full code-range bound is `72 * 15 * 7 = 7560`, which fits signed 32-bit accumulation. The current vector format is the project's interchange convention; compatibility with the course HW7 template must be established when that template is available. Later RTL verification requires exact integer agreement across all seven stages, beyond this software recovery check.

## Sources and Experiment Records

Local sources include the [course QAT notebook](../../references/ece284fa26/software/hw/[HW_Code5]_VGG16_Quantization_aware_train.ipynb), [course VGG definition](../../references/ece284fa26/software/models/vgg.py), and [course quantization code](../../references/ece284fa26/software/models/quant_layer.py). The QAT notebook constructs a fresh quantized VGG16 and trains with dataset labels. This implementation retains that supervised workflow while adapting the target channels and learning positive quantization steps.

The course examples inform architecture and transforms, but some manual notebook cells contain exercise placeholders, omit convolution padding, or compare against unquantized inputs. The project therefore implements its own complete integer convolution and required next-pre-hook comparison. It also uses a validation holdout for checkpoint selection rather than the official test loader.

Preserve each experiment's configuration, seed, split, validation selection, final test JSON, and export manifest. Record changes and observed results in the root README and CHANGELOG. See [part1_validation.json](../results/part1_validation.json) for execution evidence; no synthetic result establishes the full-training accuracy target.
