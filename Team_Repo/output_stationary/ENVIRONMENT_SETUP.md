# Local PyTorch / conda Guide

This guide applies to this MacBook Air with an Apple M5 and 16 GB of memory. The environment is named `ece284` and is installed at `~/miniforge3/envs/ece284`.

The Mac measurements and installation history below are retained for provenance. For another machine, follow the server section first and record that machine's own results.

## Linux/CUDA Server Setup

The user confirmed that the existing server training environment is named
`my_torch_env`. Use `conda activate my_torch_env` or
`conda run -n my_torch_env python ...` for the completed checkpoint and its
Part 4 export. That environment successfully replayed the checkpoint on CPU
on 2026-11-01. The `ece284` name below remains the portable environment-file
default and the original Mac environment; it is not the existing server name.
RTL simulation and vector repacking use standard-library Python plus
`iverilog`/`vvp`, and do not require the training environment.

Start from the cloned project root with conda available. If the server already provides a suitable environment, activate it and validate the installed packages instead of recreating it. Otherwise use the portable dependency specification:

```bash
conda env create --file environment.yml
conda activate ece284
python -m pip check
```

`environment.yml` declares Python 3.11 and the project dependencies, but does not lock a specific CUDA build. Do not use `setup/environment-resolved.yml` as a Linux lock file: it is the measured macOS arm64 snapshot. On an NVIDIA server, inspect the assigned GPU and driver with `nvidia-smi`, and choose a compatible Linux/Pip/CUDA installation using the [official PyTorch installation selector](https://pytorch.org/get-started/locally/) if the installed build does not support the server GPU. Install matching `torch` and `torchvision` builds together. CUDA execution has not yet been validated for this project.

Verify Python, imports, and CUDA access in the server environment:

```bash
python - <<'PY'
import platform
import torch
import torchvision

print("Python:", platform.python_version())
print("PyTorch:", torch.__version__)
print("torchvision:", torchvision.__version__)
print("CUDA build:", torch.version.cuda)
print("CUDA available:", torch.cuda.is_available())
assert torch.cuda.is_available(), "Expected access to an NVIDIA GPU for this server run."
print("GPU:", torch.cuda.get_device_name(0))
x = torch.randn(32, 32, device="cuda", requires_grad=True)
x.square().mean().backward()
torch.cuda.synchronize()
assert torch.isfinite(x.grad).all().item()
print("CUDA tensor and backward check passed.")
PY
python -m unittest discover -s verification/tests -v
```

`scripts/check_pytorch.py` specifically asserts Apple Silicon and MPS support. Do not use it as the Linux/CUDA test or overwrite `setup/environment-check.json`, which records the Mac's historical results. The inline CUDA check above is for an NVIDIA GPU server; a CPU-only host can still run the unit tests and choose `--device cpu` for a small execution check.

Before committing GPU time to the full experiment, run one small synthetic QAT check in a fresh directory:

```bash
python -m software.training.train --config configs/qat_w4a4.json \
  --synthetic --epochs 1 --batch-size 2 \
  --max-train-batches 1 --max-eval-batches 1 \
  --device cuda --run-dir artifacts/runs/server_cuda_smoke
```

Then follow the real-data download, 200-epoch QAT, final evaluation, and export commands in the [README](README.md). For the full NVIDIA run, use `--device cuda` to fail clearly if GPU access is unavailable; `auto` otherwise falls back to CPU. Use the server's GPU allocation mechanism or persistent session for the long run, and resume from `last.pt` after an interruption. There is no distributed-training launcher in the current implementation.

Record the server OS, GPU/driver, Python/PyTorch/torchvision versions, executed commands, and observed results in the project log. Keep large checkpoints and datasets in server storage; `.gitignore` excludes them from normal commits.

## Installation and Measured Results (2026-10-27)

- Miniforge 26.9.4-1 / conda 26.9.4, running natively on `osx-arm64`.
- Python 3.11.18, PyTorch 2.14.1, torchvision 0.29.1, and NumPy 2.4.6.
- `python -m pip check` passed with no dependency conflicts.
- `mps_built=True` and `mps_available=True`; MPS matrix results agreed with CPU results within the verification tolerance.
- A small CNN completed 20 training steps on both CPU and MPS, with finite gradients, updated weights, and decreasing loss.
- CPU loss: `0.069148 -> 0.001934`; MPS loss: `0.068365 -> 0.002186`. Random number generation can differ between the devices, so these losses do not establish numerical agreement or compare speed across devices.
- `conda activate ece284` worked in a new zsh terminal, with the expected interpreter path.
- The Jupyter kernel `Python (ece284)` is registered and points to the same interpreter.

The original verification results are in `setup/environment-check.json`. MPS was not detected inside the agent's restricted sandbox; the GPU checks above were run outside the sandbox and passed. Run future checks in a regular local terminal.

## 1. Install conda

This installation used the macOS arm64 installer for Miniforge, which provides conda and uses conda-forge as its default package channel. Before installation, the installer's SHA-256 was verified against the digest returned by the official GitHub Release API.

The main commands used during installation are shown below. Installation is already complete and does not need to be repeated:

```bash
bash /private/tmp/ece284-conda-setup/Miniforge3-MacOSX-arm64.sh -b -p "$HOME/miniforge3"
"$HOME/miniforge3/bin/conda" init zsh
"$HOME/miniforge3/bin/conda" config --set auto_activate_base false
```

`conda init zsh` writes conda initialization settings to `~/.zshrc`. With automatic base activation disabled, new terminals do not enter base automatically. Activate the project environment when needed.

## 2. Create a Separate Environment

Run the following commands from the project directory to create an environment from the environment file. If `ece284` already exists, do not create it again:

```bash
conda env create --file environment.yml
conda activate ece284
```

The environment file specifies Python 3.11 and uses pip within that environment to install `torch`, `torchvision`, `numpy`, `matplotlib`, `tqdm`, `jupyterlab`, and `ipykernel`.

conda manages separate Python environments, while pip installs Python packages within the active environment. To install additional packages, activate the environment first and use `python -m pip install PACKAGE_NAME`, replacing `PACKAGE_NAME` with the desired package, to install into the current interpreter's environment.

## 3. Start Each Work Session

Open a new terminal and run the following commands from the project directory:

```bash
conda activate ece284
which python
python --version
```

The Python path should be `/Users/chandler/miniforge3/envs/ece284/bin/python`, with version `3.11.x`. If an older terminal session still cannot find conda, run:

```bash
source "$HOME/miniforge3/etc/profile.d/conda.sh"
conda activate ece284
```

To leave the environment:

```bash
conda deactivate
```

## 4. Check the Setup

With the environment activated, run these commands from the project directory:

```bash
python -m pip check
python scripts/check_pytorch.py --output setup/environment-check.json
```

`pip check` should print `No broken requirements found.`; the verification script should finish with `ALL CHECKS PASSED`.

The script checks native arm64 Python, torch/torchvision imports, NumPy interoperability, torchvision's CPU NMS operator, CNN training on CPU, and MPS matrix operations, CNN forward passes, gradients, and optimizer updates. The CNN uses small synthetic inputs and does not download datasets or pretrained weights.

MPS is the PyTorch backend for Apple GPUs; both `mps_built` and `mps_available` should be `true` in the check results. `cuda_available: false` is expected on this Mac.

Training code must place the model and each batch of data on the same device:

```python
import torch

device = torch.device("mps" if torch.backends.mps.is_available() else "cpu")
model = model.to(device)  # model is the network you have already created
inputs = inputs.to(device)
labels = labels.to(device)
outputs = model(inputs)
```

## 5. IDE and Jupyter

In VS Code / Cursor, open the command palette, run `Python: Select Interpreter`, and select `ece284`. If it is not detected automatically, enter the full path:

```text
/Users/chandler/miniforge3/envs/ece284/bin/python
```

When opening a Notebook, select the `Python (ece284)` kernel. To start JupyterLab from a terminal:

```bash
conda activate ece284
python -m jupyterlab
```

Run `import sys; print(sys.executable)` in a Notebook cell to verify that it uses the same environment's interpreter.

## 6. Save and Reproduce the Environment

`environment.yml` records the Python version and main dependencies in a form that is easy to read and maintain. The complete package versions installed during this setup are saved in `setup/environment-resolved.yml`. That snapshot targets this macOS arm64 machine and cannot be used directly as a lock file for a Linux / CUDA environment.

On another Apple Silicon Mac with conda installed, run:

```bash
conda env create --file setup/environment-resolved.yml
```

After changing dependencies, export the environment again:

```bash
conda env export --no-builds > setup/environment-resolved.yml
```

If the exported file ends with a `prefix:` entry, remove that line before sharing to omit the local absolute path.

## Relationship to the Course Project

The original checks only verified the basic PyTorch environment and small CNN training on CPU / MPS. The current project now implements VGG16 W4A4 QAT and integer export, with separate short execution and regression evidence in `docs/results/part1_validation.json`. Full CIFAR-10 accuracy and hardware acceptance remain unverified. Passing a basic environment check does not establish those project objectives.

For the first VGG16 trial run, start with a small batch size, such as 8, and adjust it based on the actual input size and memory usage.

## Official References

- [Miniforge installation instructions](https://github.com/conda-forge/miniforge)
- [PyTorch installation instructions for macOS](https://docs.pytorch.org/get-started/locally/)
- [PyTorch MPS backend](https://docs.pytorch.org/docs/stable/notes/mps.html)
