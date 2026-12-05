"""CIFAR VGG16 with a hardware-friendly 8-input, 8-output convolution."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import torch
from torch import Tensor, nn

from software.quantization import LearnedStepQuantizer, QuantConv2d, QuantLinear


_VGG16_CHANNELS = [
    64, 64, "M", 128, 128, "M", 256, 256, 256, "M",
    512, 512, 512, "M", 512, 512, 512, "M",
]


class VGG16(nn.Module):
    """Four-bit CIFAR-10 VGG16 with a fixed 8-to-8 target at features.27.

    The preceding convolution produces eight channels. Replacing the target's
    BatchNorm with Identity preserves the course model's Sequential indices.
    """

    qat = True
    squeezed = True
    target_layer = "features.27"
    next_layer_name = "features.30"

    def __init__(self, *, num_classes: int = 10) -> None:
        super().__init__()
        if num_classes != 10:
            raise ValueError("This project uses the ten CIFAR-10 classes.")
        self.num_classes = num_classes
        self.features = self._make_features()
        self.classifier = QuantLinear(512, num_classes, bits=4)

    def _make_features(self) -> nn.Sequential:
        layers: list[nn.Module] = []
        input_channels = 3
        for channels in _VGG16_CHANNELS:
            if channels == "M":
                layers.append(nn.MaxPool2d(kernel_size=2, stride=2))
                continue
            index = len(layers)
            output_channels = int(channels)
            if index in {24, 27}:
                output_channels = 8
            conv = QuantConv2d(
                input_channels, output_channels, kernel_size=3, padding=1,
                bias=False, bits=4, signed_input=index == 0,
            )
            batchnorm: nn.Module = nn.BatchNorm2d(output_channels)
            if index == 27:
                batchnorm = nn.Identity()
            layers.extend([conv, batchnorm, nn.ReLU(inplace=False)])
            input_channels = output_channels
        layers.append(nn.AvgPool2d(kernel_size=1, stride=1))
        return nn.Sequential(*layers)

    @property
    def target_conv(self) -> QuantConv2d:
        """Return the selected convolution without registering a duplicate module."""
        return self.features[27]

    def architecture_config(self) -> dict[str, Any]:
        """Return a JSON-serializable configuration accepted by build_model."""
        return {
            "name": "vgg16",
            "num_classes": self.num_classes,
        }

    def set_observers(self, enabled: bool) -> None:
        """Control activation observers for an explicit calibration pass."""
        for module in self.modules():
            if isinstance(module, LearnedStepQuantizer) and module.kind == "activation":
                module.set_observer(enabled)

    def forward(self, value: Tensor) -> Tensor:
        value = self.features(value)
        return self.classifier(torch.flatten(value, 1))


def build_model(model_config: Mapping[str, Any]) -> VGG16:
    """Build VGG16 from its serializable architecture configuration."""
    options = dict(model_config)
    name = options.pop("name", "vgg16")
    if str(name).lower() != "vgg16":
        raise ValueError("Only the CIFAR VGG16 architecture is supported.")
    unknown = set(options) - {"num_classes"}
    if unknown:
        raise ValueError(f"Unknown model configuration fields: {sorted(unknown)}")
    return VGG16(**options)
