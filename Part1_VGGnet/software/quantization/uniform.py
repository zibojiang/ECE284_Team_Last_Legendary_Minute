"""Learned-step uniform fake quantization with exact integer export."""

from __future__ import annotations

import math

import torch
from torch import Tensor, nn
from torch.nn import functional as F

#STE直通估计器、梯度直通器 Straight-through estimator
class _RoundSTE(torch.autograd.Function):
    """Round in the forward pass and pass gradients through unchanged."""

    @staticmethod
    def forward(ctx, value: Tensor) -> Tensor:
        return torch.round(value)

    @staticmethod
    def backward(ctx, gradient: Tensor) -> Tensor: # 反向传播时，梯度直接返回上一层
        return gradient


class _ScaleGradient(torch.autograd.Function):
    """Keep the forward value exact while scaling its gradient."""

    @staticmethod
    def forward(ctx, value: Tensor, factor: float) -> Tensor:
        ctx.factor = factor
        return value

    @staticmethod
    def backward(ctx, gradient: Tensor) -> tuple[Tensor, None]:
        return gradient * ctx.factor, None


class LearnedStepQuantizer(nn.Module):
    """Per-tensor quantizer with a positive learned step and LSQ-style gradients.

    Signed symmetric weights use [-7, 7] at four bits. Signed activations use
    [-8, 7], while unsigned ReLU activations use [0, 15]. Zero point is zero.
    Observation is explicitly enabled for calibration and disabled by default.
    """

    def __init__(
        self,
        bits: int = 4,
        *,
        signed: bool = False,
        symmetric: bool = False,
        kind: str = "activation",
        initial_scale: float | None = None,
        observer_momentum: float = 0.9,
    ) -> None:
        super().__init__()
        if not 2 <= bits <= 16:
            raise ValueError("Quantizer bit width must be between 2 and 16.")
        if symmetric and not signed:
            raise ValueError("Symmetric quantization requires signed codes.")
        if kind not in {"activation", "weight"}:
            raise ValueError("Quantizer kind must be 'activation' or 'weight'.")
        if not 0.0 <= observer_momentum < 1.0:
            raise ValueError("Observer momentum must be in [0, 1).")
        self.bits = int(bits)
        self.signed = bool(signed)
        self.symmetric = bool(symmetric)
        self.kind = kind
        self.qmax = 2 ** (bits - 1) - 1 if signed else 2**bits - 1
        self.qmin = (-self.qmax if symmetric else -(2 ** (bits - 1))) if signed else 0
        self.zero_point = 0
        self.enabled = True
        self.observer_enabled = False
        self.observer_momentum = float(observer_momentum)
        self.eps = 1e-8
        default_scale = 0.5 if signed else 6.0 / self.qmax
        initial_scale = default_scale if initial_scale is None else float(initial_scale)
        if not math.isfinite(initial_scale) or initial_scale <= self.eps:
            raise ValueError("Initial scale must be finite and greater than 1e-8.")
        self.raw_scale = nn.Parameter(torch.tensor(0.0)) #量化scale
        self.register_buffer("initialized", torch.tensor(False))
        self._set_scale(torch.tensor(initial_scale))

    @property
    def scale(self) -> Tensor:
        """Return the strictly positive per-tensor dequantization step."""
        return F.softplus(self.raw_scale) + self.eps

    @torch.no_grad()
    def _set_scale(self, value: Tensor) -> None:
        value = value.detach().to(device=self.raw_scale.device, dtype=self.raw_scale.dtype)
        positive = (value - self.eps).clamp_min(self.eps)
        inverse_softplus = positive + torch.log(-torch.expm1(-positive))
        self.raw_scale.copy_(inverse_softplus)

    @torch.no_grad()
    def _estimated_scale(self, value: Tensor) -> Tensor:
        value = value.detach()
        if value.numel() == 0 or not torch.isfinite(value).all():
            raise ValueError("Quantizer initialization requires finite, nonempty data.")
        if self.kind == "weight":
            estimate = 2.0 * value.abs().mean() / math.sqrt(self.qmax)
        elif self.signed:
            estimate = torch.maximum(
                value.amax().clamp_min(0) / self.qmax,
                (-value.amin()).clamp_min(0) / abs(self.qmin),
            )
        else:
            estimate = value.amax().clamp_min(0) / self.qmax
        return torch.where(estimate > self.eps, estimate, torch.ones_like(estimate))

    @torch.no_grad()
    def initialize_from(self, value: Tensor) -> None:
        """Initialize the step from data without mutating the supplied tensor."""
        self._set_scale(self._estimated_scale(value))
        self.initialized.fill_(True)

    def set_observer(self, enabled: bool) -> None:
        """Enable or disable explicit activation calibration."""
        self.observer_enabled = bool(enabled)

    @torch.no_grad()
    def _observe(self, value: Tensor) -> None:
        estimate = self._estimated_scale(value)
        if bool(self.initialized.item()):
            estimate = self.scale.detach() * self.observer_momentum + estimate * (
                1.0 - self.observer_momentum
            )
        self._set_scale(estimate)
        self.initialized.fill_(True)

    @torch.no_grad()
    def integer(self, value: Tensor) -> Tensor:
        """Return exact rounded and saturated integer codes for export."""
        step = self.scale.detach().to(device=value.device)
        return torch.round(value.detach() / step).clamp(self.qmin, self.qmax).to(torch.int64)

    def forward(self, value: Tensor) -> Tensor:
        if self.observer_enabled:
            self._observe(value)
        if not self.enabled:
            return value
        factor = 1.0 / math.sqrt(max(value.numel() * self.qmax, 1))
        step = _ScaleGradient.apply(self.scale, factor)
        normalized = (value / step).clamp(self.qmin, self.qmax)
        return _RoundSTE.apply(normalized) * step

# 定义QAT量化卷积层
class QuantConv2d(nn.Conv2d):
    """Convolution with learned-step input and weight fake quantization."""

    def __init__(
        self,
        in_channels: int,
        out_channels: int,
        kernel_size: int | tuple[int, int],
        stride: int | tuple[int, int] = 1,
        padding: int | tuple[int, int] = 0,
        dilation: int | tuple[int, int] = 1,
        groups: int = 1,
        bias: bool = False,
        padding_mode: str = "zeros",
        *,
        bits: int = 4,
        signed_input: bool = False,
    ) -> None:
        super().__init__(
            in_channels, out_channels, kernel_size, stride, padding,
            dilation, groups, bias, padding_mode,
        )
        self.input_quant = LearnedStepQuantizer(bits, signed=signed_input) 
        self.weight_quant = LearnedStepQuantizer(
            bits, signed=True, symmetric=True, kind="weight" #weight采用signed symmetric 4bit，范围[-7,7]
        )
        self.weight_quant.initialize_from(self.weight) #根据当前卷积核的权重分布，初始化量化scale

    def forward(self, value: Tensor) -> Tensor:
        return self._conv_forward(
            self.input_quant(value),  # 对输入进行量化
            self.weight_quant(self.weight), # 对权重进行量化
            self.bias
        )


class QuantLinear(nn.Linear):
    """Linear layer with quantized input/weight and an unquantized bias."""

    def __init__(
        self,
        in_features: int,
        out_features: int,
        bias: bool = True,
        *,
        bits: int = 4,
        signed_input: bool = False,
    ) -> None:
        super().__init__(in_features, out_features, bias)
        self.input_quant = LearnedStepQuantizer(bits, signed=signed_input)
        self.weight_quant = LearnedStepQuantizer(
            bits, signed=True, symmetric=True, kind="weight"
        )
        self.weight_quant.initialize_from(self.weight)

    def forward(self, value: Tensor) -> Tensor:
        return F.linear(self.input_quant(value), self.weight_quant(self.weight), self.bias)
