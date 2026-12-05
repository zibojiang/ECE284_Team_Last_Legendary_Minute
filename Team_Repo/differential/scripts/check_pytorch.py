"""Check the active Python environment and exercise PyTorch on CPU and MPS."""

import argparse
import json
import platform
import sys
from pathlib import Path

import numpy as np
import torch
import torchvision
from torch import nn


def train_step_check(device):
    torch.manual_seed(284)
    model = nn.Sequential(
        nn.Conv2d(3, 8, kernel_size=3, padding=1),
        nn.ReLU(),
        nn.AdaptiveAvgPool2d(1),
        nn.Flatten(),
        nn.Linear(8, 2),
    ).to(device)
    inputs = torch.randn(8, 3, 16, 16, device=device)
    targets = torch.zeros(8, 2, device=device)
    optimizer = torch.optim.Adam(model.parameters(), lr=0.01)
    original_weight = model[0].weight.detach().clone()
    losses = []
    for _ in range(20):
        optimizer.zero_grad(set_to_none=True)
        loss = nn.functional.mse_loss(model(inputs), targets)
        assert torch.isfinite(loss).item(), f"{device}: non-finite loss"
        loss.backward()
        for parameter in model.parameters():
            assert parameter.grad is not None, f"{device}: missing gradient"
            assert torch.isfinite(parameter.grad).all().item(), f"{device}: invalid gradient"
        optimizer.step()
        losses.append(loss.item())
    assert not torch.equal(original_weight, model[0].weight), f"{device}: weights unchanged"
    assert losses[-1] < losses[0], f"{device}: loss did not decrease"
    if device == "mps":
        torch.mps.synchronize()
    result = {"first_loss": losses[0], "last_loss": losses[-1], "steps": len(losses)}
    print(f"PASS {device}: CNN forward, backward, optimizer; loss {losses[0]:.6f} -> {losses[-1]:.6f}")
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, help="Save the actual check results as JSON")
    args = parser.parse_args()
    report = {
        "python": sys.version,
        "executable": sys.executable,
        "architecture": platform.machine(),
        "macos": platform.mac_ver()[0],
        "torch": torch.__version__,
        "torchvision": torchvision.__version__,
        "numpy": np.__version__,
        "mps_built": torch.backends.mps.is_built(),
        "mps_available": torch.backends.mps.is_available(),
        "cuda_available": torch.cuda.is_available(),
    }
    print(json.dumps(report, indent=2))
    assert report["architecture"] == "arm64", "Expected native Apple Silicon Python"
    # Verify NumPy interoperability and torchvision's compiled CPU operators.
    np.testing.assert_allclose(torch.from_numpy(np.ones(3, dtype=np.float32)).numpy(), 1)
    boxes = torch.tensor([[0., 0., 10., 10.], [1., 1., 9., 9.]])
    keep = torchvision.ops.nms(boxes, torch.tensor([0.9, 0.8]), 0.5)
    assert keep.tolist() == [0], "torchvision NMS failed"
    print("PASS NumPy interoperability and torchvision CPU NMS")
    report["cpu_training"] = train_step_check("cpu")
    assert report["mps_built"], "This PyTorch build does not include MPS"
    assert report["mps_available"], "MPS is unavailable in this process"
    torch.manual_seed(284)
    matrix = torch.randn(32, 32)
    expected = matrix @ matrix.T
    actual = (matrix.to("mps") @ matrix.T.to("mps")).cpu()
    torch.testing.assert_close(actual, expected, rtol=1e-4, atol=1e-4)
    print("PASS MPS matrix multiplication agrees with CPU")
    report["mps_training"] = train_step_check("mps")
    report["status"] = "PASS"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, indent=2) + "\n")
    print("ALL CHECKS PASSED")


if __name__ == "__main__":
    main()
