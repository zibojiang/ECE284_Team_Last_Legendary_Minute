"""Quantizers of the W4A4 BERT-tiny and the batched integer matmul.

All quantizers are LSQ-style uniform quantizers with one learnable, strictly
positive step per tensor:

    q        = clamp(round(x / s), Qn, Qp)      integer code
    x_hat    = s * q                            dequantised value

    ActQuant(signed=True)    Qn, Qp = -8, 7     hardware code = q + 8
    ActQuant(signed=False)   Qn, Qp =  0, 15    hardware code = q
    WeightQuant              Qn, Qp = -7, 7     hardware code = q (never -8)
    DynWeightQuant           Qn, Qp = -7, 7     an activation in the weight role

The step is stored as log(s), which keeps it positive and makes an Adam update
a relative change of the step. The forward values of the fake-quantised path
are produced with custom autograd functions (exact round, exact identity), so
that s * q of the fake path and the integer code q of the integer path are
bit-identical views of the same number.

The integer path of the model computes every matrix product with int_matmul,
which is arithmetically identical to nlpmap.primitive.matmul_ref.
"""

from __future__ import annotations

import math
from typing import Optional

import torch
from torch import nn


class _RoundSTE(torch.autograd.Function):
    """round() in the forward pass, identity gradient (straight-through)."""

    @staticmethod
    def forward(ctx, x):
        return torch.round(x)

    @staticmethod
    def backward(ctx, grad):
        return grad


class _GradScale(torch.autograd.Function):
    """Identity in the forward pass, gradient multiplied by a constant."""

    @staticmethod
    def forward(ctx, x, scale):
        ctx.scale = scale
        return x.view_as(x)

    @staticmethod
    def backward(ctx, grad):
        return grad * ctx.scale, None


def round_ste(x: torch.Tensor) -> torch.Tensor:
    return _RoundSTE.apply(x)


def grad_scale(x: torch.Tensor, scale: float) -> torch.Tensor:
    return _GradScale.apply(x, scale)


def mse_step(x: torch.Tensor, qn: int, qp: int, n_grid: int = 100) -> float:
    """Step that minimises the mean squared quantization error of x."""
    x = x.detach().reshape(-1).double()
    if x.numel() == 0:
        return 1.0
    peak = float(x.abs().max())
    if peak == 0.0:
        return 1.0
    if qn == 0:
        peak = max(float(x.max()), 1e-12)
    levels = float(max(abs(qn), qp))
    best_step, best_err = peak / levels, None
    for k in range(1, n_grid + 1):
        step = peak * k / (n_grid * levels)
        err = float(((torch.clamp(torch.round(x / step), qn, qp) * step - x) ** 2).mean())
        if best_err is None or err < best_err:
            best_step, best_err = step, err
    return best_step


class LsqQuantizer(nn.Module):
    """Uniform quantizer with a learnable step (see the module docstring)."""

    MAX_SAMPLES_PER_CALL = 50000

    def __init__(self, qn: int, qp: int, zero_point: int = 0,
                 init_step: Optional[float] = None):
        super().__init__()
        self.qn = int(qn)
        self.qp = int(qp)
        self.zero_point = int(zero_point)
        start = 1.0 if init_step is None else float(init_step)
        self.log_step = nn.Parameter(torch.tensor(math.log(start)))
        # False until the step has been set by calibration (or by init_step).
        self.register_buffer("initialized", torch.tensor(init_step is not None))
        # A quantizer built with an explicit step keeps it during calibration.
        self.fixed_init = init_step is not None
        self.observing = False
        self._samples = []
        self._generator = None

    # -- step -----------------------------------------------------------
    @property
    def step(self) -> torch.Tensor:
        """The positive step size (0-dim tensor, differentiable)."""
        return self.log_step.exp()

    def step_value(self) -> float:
        return float(self.log_step.detach().exp())

    @torch.no_grad()
    def set_step(self, value: float) -> None:
        if not value > 0.0:
            raise ValueError("step must be positive")
        self.log_step.fill_(math.log(float(value)))
        self.initialized.fill_(True)

    # -- codes ----------------------------------------------------------
    def int_codes(self, x: torch.Tensor) -> torch.Tensor:
        """Integer codes q in [Qn, Qp] (integer-valued tensor of x.dtype)."""
        return torch.clamp(torch.round(x / self.step), self.qn, self.qp)

    def hw_codes(self, x: torch.Tensor) -> torch.Tensor:
        """Codes as the hardware stores them: q + zero_point."""
        return self.int_codes(x) + self.zero_point

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        """Fake quantization: s * q with LSQ gradients."""
        scale = 1.0 / math.sqrt(max(x.numel(), 1) * self.qp)
        step = grad_scale(self.step, scale)
        return round_ste(torch.clamp(x / step, self.qn, self.qp)) * step

    # -- calibration ----------------------------------------------------
    def start_observing(self, seed: int = 0) -> None:
        self.observing = True
        self._samples = []
        self._generator = torch.Generator().manual_seed(seed)

    @torch.no_grad()
    def observe(self, x: torch.Tensor, mask: Optional[torch.Tensor] = None) -> None:
        """Keep a random subsample of x (only the entries selected by mask)."""
        if not self.observing:
            return
        if mask is not None:
            x = x[mask.expand_as(x)]
        flat = x.detach().reshape(-1)
        if flat.numel() > self.MAX_SAMPLES_PER_CALL:
            index = torch.randint(0, flat.numel(), (self.MAX_SAMPLES_PER_CALL,),
                                  generator=self._generator)
            flat = flat[index.to(flat.device)]
        self._samples.append(flat.float().cpu())

    @torch.no_grad()
    def finish_observing(self) -> float:
        """Set the step from the observed samples; return it."""
        self.observing = False
        if not self._samples:
            raise RuntimeError("quantizer observed no data")
        samples = torch.cat(self._samples)
        self._samples = []
        step = mse_step(samples, self.qn, self.qp)
        self.set_step(step)
        return step

    def extra_repr(self) -> str:
        return "codes=[%d, %d], zero_point=%d" % (self.qn, self.qp, self.zero_point)


class ActQuant(LsqQuantizer):
    """Activation quantizer: signed [-2^(b-1), 2^(b-1)-1] or unsigned [0, 2^b-1]."""

    def __init__(self, signed: bool, bits: int = 4, init_step: Optional[float] = None):
        half = 1 << (bits - 1)
        if signed:
            super().__init__(-half, half - 1, zero_point=half, init_step=init_step)
        else:
            super().__init__(0, (1 << bits) - 1, zero_point=0, init_step=init_step)
        self.signed = bool(signed)
        self.bits = int(bits)


class WeightQuant(LsqQuantizer):
    """Per-tensor symmetric weight quantizer: codes in [-(2^(b-1)-1), 2^(b-1)-1]."""

    def __init__(self, bits: int = 4, init_step: Optional[float] = None):
        top = (1 << (bits - 1)) - 1
        super().__init__(-top, top, zero_point=0, init_step=init_step)
        self.bits = int(bits)

    @torch.no_grad()
    def init_from(self, weight: torch.Tensor) -> float:
        step = mse_step(weight, self.qn, self.qp)
        self.set_step(step)
        return step


class DynWeightQuant(WeightQuant):
    """WeightQuant applied to an activation that takes the weight role (K, V)."""


def bias_fake(bias: torch.Tensor, step_product: torch.Tensor) -> torch.Tensor:
    """Bias on the product grid s_x * s_w: dequantised value, STE to the bias.

    The grid itself receives no gradient from the bias rounding.
    """
    grid = step_product.detach()
    return round_ste(bias / grid) * grid


def bias_int(bias: torch.Tensor, step_product: torch.Tensor) -> torch.Tensor:
    """Integer bias b_int = round(b / (s_x * s_w)) (integer-valued tensor)."""
    return torch.round(bias / step_product.detach())


def int_matmul(x_codes: torch.Tensor, w_codes: torch.Tensor,
               const: Optional[torch.Tensor] = None, relu: bool = False) -> torch.Tensor:
    """Batched form of nlpmap.primitive.matmul_ref.

    x_codes [..., T, d_in], w_codes [..., d_out, d_in], const [..., d_out];
    all integer-valued. Returns the integer-valued float64 tensor
    y[..., t, o] = f(sum_i w[..., o, i] * x[..., t, i] + const[..., o]).
    float64 holds every intermediate value exactly: the magnitudes stay below
    15 * 8 * d_in plus the constant, far below 2**53.
    """
    y = torch.matmul(x_codes.double(), w_codes.double().transpose(-1, -2))
    if const is not None:
        y = y + const.double().unsqueeze(-2)
    if relu:
        y = torch.clamp(y, min=0.0)
    return y
