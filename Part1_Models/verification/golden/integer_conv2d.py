"""Independent integer convolution reference for exported hardware vectors."""

from __future__ import annotations

from typing import Sequence

import numpy as np


def _pair(value: int | Sequence[int], name: str, *, allow_zero: bool = False) -> tuple[int, int]:
    if isinstance(value, (int, np.integer)):
        result = (int(value), int(value))
    else:
        if len(value) != 2 or any(not isinstance(item, (int, np.integer)) for item in value):
            raise ValueError(f"{name} must have two integer entries.")
        result = (int(value[0]), int(value[1]))
    lower_bound = 0 if allow_zero else 1
    if any(item < lower_bound for item in result):
        raise ValueError(f"{name} entries must be at least {lower_bound}.")
    return result


def _integer_tensor(value: np.ndarray, name: str) -> np.ndarray:
    array = np.asarray(value)
    if array.ndim != 4 or any(size <= 0 for size in array.shape):
        raise ValueError(f"{name} must be a nonempty four-dimensional tensor.")
    if not np.issubdtype(array.dtype, np.integer):
        raise TypeError(f"{name} must contain integers, not {array.dtype}.")
    if int(array.min()) < np.iinfo(np.int64).min or int(array.max()) > np.iinfo(np.int64).max:
        raise OverflowError(f"{name} cannot be represented with signed int64.")
    return array.astype(np.int64, copy=False)


def accumulation_bound(inputs: np.ndarray, weights: np.ndarray) -> int:
    """Return a conservative absolute dot-product bound using actual code ranges."""
    activation = _integer_tensor(inputs, "inputs")
    kernel = _integer_tensor(weights, "weights")
    if activation.shape[1] != kernel.shape[1]:
        raise ValueError("Input and weight channel counts do not match.")
    max_input = max(abs(int(activation.min())), abs(int(activation.max())))
    max_weight = max(abs(int(kernel.min())), abs(int(kernel.max())))
    terms = int(np.prod(kernel.shape[1:]))
    return max_input * max_weight * terms


def required_signed_width(absolute_bound: int) -> int:
    """Return a width that represents both signs of the conservative bound."""
    if absolute_bound < 0:
        raise ValueError("The absolute accumulation bound cannot be negative.")
    return int(absolute_bound).bit_length() + 1


def kernel_partial_sums(
    inputs: np.ndarray,
    weights: np.ndarray,
    *,
    stride: int | Sequence[int] = 1,
    padding: int | Sequence[int] = 0,
    dilation: int | Sequence[int] = 1,
) -> np.ndarray:
    """Return int64 sums with shape (KH, KW, N, O, OH, OW).

    Each spatial kernel position first reduces all input channels. Summing the
    first two axes models accumulation across kernel positions. This reference
    uses NumPy integer arithmetic independently of the PyTorch convolution.
    """
    activation = _integer_tensor(inputs, "inputs")
    kernel = _integer_tensor(weights, "weights")
    if activation.shape[1] != kernel.shape[1]:
        raise ValueError("Input and weight channel counts do not match.")
    if accumulation_bound(activation, kernel) > np.iinfo(np.int64).max:
        raise OverflowError("The conservative accumulation bound exceeds signed int64.")
    stride_h, stride_w = _pair(stride, "stride")
    pad_h, pad_w = _pair(padding, "padding", allow_zero=True)
    dilation_h, dilation_w = _pair(dilation, "dilation")
    batch, _, height, width = activation.shape
    out_channels, _, kernel_h, kernel_w = kernel.shape
    out_h = (height + 2 * pad_h - dilation_h * (kernel_h - 1) - 1) // stride_h + 1
    out_w = (width + 2 * pad_w - dilation_w * (kernel_w - 1) - 1) // stride_w + 1
    if out_h <= 0 or out_w <= 0:
        raise ValueError("Convolution parameters produce an empty output.")
    padded = np.pad(activation, ((0, 0), (0, 0), (pad_h, pad_h), (pad_w, pad_w)))
    partials = np.empty((kernel_h, kernel_w, batch, out_channels, out_h, out_w), dtype=np.int64)
    for ky in range(kernel_h):
        for kx in range(kernel_w):
            start_h = ky * dilation_h
            start_w = kx * dilation_w
            window = padded[
                :, :,
                start_h:start_h + out_h * stride_h:stride_h,
                start_w:start_w + out_w * stride_w:stride_w,
            ]
            partials[ky, kx] = np.einsum(
                "nchw,oc->nohw", window, kernel[:, :, ky, kx],
                dtype=np.int64, casting="safe", optimize=False,
            )
    return partials


def integer_conv2d(
    inputs: np.ndarray,
    weights: np.ndarray,
    *,
    stride: int | Sequence[int] = 1,
    padding: int | Sequence[int] = 0,
    dilation: int | Sequence[int] = 1,
) -> np.ndarray:
    """Compute a bias-free, ungrouped NCHW/OIHW convolution exactly in int64."""
    return kernel_partial_sums(inputs, weights, stride=stride, padding=padding, dilation=dilation).sum(
        axis=(0, 1), dtype=np.int64,
    )
