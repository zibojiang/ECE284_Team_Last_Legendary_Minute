"""Independent numerical references for hardware verification."""

from .integer_conv2d import accumulation_bound, integer_conv2d, kernel_partial_sums, required_signed_width

__all__ = ["accumulation_bound", "integer_conv2d", "kernel_partial_sums", "required_signed_width"]
