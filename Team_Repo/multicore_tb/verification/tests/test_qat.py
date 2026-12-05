"""Numerical and architectural checks for four-bit VGG16 layer verification."""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import numpy as np
import torch
from torch import nn

from software.export.export_layer import _capture, export_layer, main as export_main
from software.models.vgg import VGG16, build_model
from software.quantization import LearnedStepQuantizer, QuantConv2d, QuantLinear
from verification.golden.integer_conv2d import (
    accumulation_bound, integer_conv2d, kernel_partial_sums, required_signed_width,
)


class IntegerReferenceTests(unittest.TestCase):
    def test_hand_computed_padding_and_stride(self):
        inputs = np.arange(1, 13, dtype=np.int64).reshape(1, 1, 3, 4)
        weights = np.array([[[[1, 0], [-1, 2]]], [[[-1, 1], [0, -2]]]], dtype=np.int64)
        expected = np.array([[[[2, 4, -4], [18, 18, -4]], [[-2, -6, 0], [-13, -21, -8]]]], dtype=np.int64)
        actual = integer_conv2d(inputs, weights, stride=2, padding=1)
        np.testing.assert_array_equal(actual, expected)
        partials = kernel_partial_sums(inputs, weights, stride=2, padding=1)
        self.assertEqual(partials.shape, (2, 2, 1, 2, 2, 3))
        np.testing.assert_array_equal(partials.sum(axis=(0, 1)), expected)

    def test_hand_computed_channel_reduction(self):
        inputs = np.arange(1, 9, dtype=np.int64).reshape(1, 2, 2, 2)
        weights = np.array([[[[2]], [[-1]]], [[[-1]], [[3]]]], dtype=np.int64)
        expected = np.array([[[[-3, -2], [-1, 0]], [[14, 16], [18, 20]]]], dtype=np.int64)
        np.testing.assert_array_equal(integer_conv2d(inputs, weights), expected)

    def test_hand_computed_dilated_kernel(self):
        inputs = np.arange(1, 26, dtype=np.int64).reshape(1, 1, 5, 5)
        weights = np.array([[[[1, -1], [2, 0]]]], dtype=np.int64)
        expected = np.array([[[[20, 24], [40, 44]]]], dtype=np.int64)
        np.testing.assert_array_equal(integer_conv2d(inputs, weights, stride=2, dilation=2), expected)

    def test_accumulator_width_and_overflow_rejection(self):
        inputs = np.full((1, 8, 3, 3), 15, dtype=np.int64)
        weights = np.full((8, 8, 3, 3), -7, dtype=np.int64)
        self.assertEqual(accumulation_bound(inputs, weights), 15 * 7 * 8 * 9)
        self.assertEqual(required_signed_width(accumulation_bound(inputs, weights)), 14)
        self.assertLess(accumulation_bound(inputs, weights), np.iinfo(np.int32).max)
        huge = np.full((1, 1, 1, 1), np.iinfo(np.int64).max, dtype=np.int64)
        with self.assertRaises(OverflowError):
            integer_conv2d(huge, np.full((1, 1, 1, 1), 2, dtype=np.int64))
        with self.assertRaises(TypeError):
            integer_conv2d(inputs.astype(np.float64), weights)


class QuantizationTests(unittest.TestCase):
    def setUp(self):
        torch.manual_seed(284)

    def test_squeezed_architecture_has_no_target_batchnorm(self):
        model = VGG16()
        self.assertEqual((model.target_conv.in_channels, model.target_conv.out_channels), (8, 8))
        self.assertIsInstance(model.features[28], nn.Identity)
        self.assertIsInstance(model.features[29], nn.ReLU)
        self.assertFalse(model.features[29].inplace)
        self.assertEqual(model.features[24].out_channels, 8)
        self.assertEqual(model.features[30].in_channels, 8)
        self.assertEqual(model.target_layer, "features.27")
        self.assertEqual(model.next_layer_name, "features.30")
        convolutions = [module for module in model.modules() if isinstance(module, nn.Conv2d)]
        self.assertEqual(len(convolutions), 13)
        self.assertTrue(all(isinstance(module, QuantConv2d) for module in convolutions))
        self.assertIsInstance(model.classifier, QuantLinear)
        quantizers = [module for module in model.modules() if isinstance(module, LearnedStepQuantizer)]
        self.assertEqual(len(quantizers), 28)
        self.assertTrue(all(module.bits == 4 and module.enabled for module in quantizers))

    def test_model_config_rejects_removed_training_modes(self):
        model = build_model({"name": "vgg16", "num_classes": 10})
        self.assertEqual(model.architecture_config(), {"name": "vgg16", "num_classes": 10})
        for option in ({"qat": False}, {"squeezed": False}, {"target_layer": "features.37"}):
            with self.subTest(option=option), self.assertRaises(ValueError):
                build_model(option)

    def test_signed_rgb_and_symmetric_weight_grids(self):
        conv = QuantConv2d(3, 8, 3, padding=1, signed_input=True).double()
        values = torch.tensor([-3.0, -0.4, 0.0, 0.9, 3.0], dtype=torch.float64)
        conv.input_quant.initialize_from(values)
        codes = conv.input_quant.integer(values)
        self.assertEqual((conv.input_quant.qmin, conv.input_quant.qmax), (-8, 7))
        self.assertLess(int(codes.min()), 0)
        self.assertGreater(int(codes.max()), 0)
        torch.testing.assert_close(conv.input_quant(values), codes * conv.input_quant.scale, rtol=0, atol=0)
        self.assertEqual((conv.weight_quant.qmin, conv.weight_quant.qmax), (-7, 7))
        weight_codes = conv.weight_quant.integer(conv.weight)
        self.assertGreaterEqual(int(weight_codes.min()), -7)
        self.assertLessEqual(int(weight_codes.max()), 7)
        self.assertLess(int(weight_codes.min()), 0)
        self.assertGreater(int(weight_codes.max()), 0)

    def test_ste_gradients_and_parameter_identity_survive_repeated_forward(self):
        conv = QuantConv2d(3, 8, 3, padding=1, signed_input=True).double()
        values = torch.randn((2, 3, 5, 5), dtype=torch.float64) * 0.4
        conv.input_quant.initialize_from(values)
        parameter_ids = {name: id(parameter) for name, parameter in conv.named_parameters()}
        first = conv(values)
        second = conv(values)
        loss = first.square().mean() + second.mean()
        loss.backward()
        self.assertEqual(parameter_ids, {name: id(parameter) for name, parameter in conv.named_parameters()})
        for parameter in (conv.weight, conv.input_quant.raw_scale, conv.weight_quant.raw_scale):
            self.assertIsNotNone(parameter.grad)
            self.assertTrue(bool(torch.isfinite(parameter.grad).all()))
            self.assertGreater(float(parameter.grad.abs().sum()), 0)

    def test_nonzero_integer_recovery_matches_real_next_prehook(self):
        class HookFixture(nn.Module):
            target_layer = "target"
            next_layer_name = "next"

            def __init__(self):
                super().__init__()
                self.target = QuantConv2d(8, 8, 3, padding=1).double()
                self.relu = nn.ReLU(inplace=False)
                self.next = QuantConv2d(8, 8, 1).double()

            @property
            def target_conv(self):
                return self.target

            def forward(self, values):
                return self.next(self.relu(self.target(values)))

        model = HookFixture()
        values = torch.linspace(0.0, 3.0, 8 * 4 * 4, dtype=torch.float64).reshape(1, 8, 4, 4)
        model.target.input_quant.initialize_from(values)
        result = _capture(model, values)
        self.assertGreater(np.count_nonzero(result["relu_psum"]), 0)
        self.assertLess(np.min(result["raw_psum"]), 0)
        self.assertLess(result["maximum_absolute_error"], 1e-12)
        np.testing.assert_array_equal(result["relu_psum"], np.maximum(result["raw_psum"], 0))

    def test_native_checkpoint_export_and_vector_replay(self):
        model = VGG16()
        with tempfile.TemporaryDirectory(prefix="ece284-export-test-") as directory:
            root = Path(directory)
            checkpoint_path = root / "model.pt"
            torch.save({
                "model_config": model.architecture_config(),
                "state_dict": model.state_dict(),
                "config": {"seed": 284, "data": {"root": str(root / "data"), "split_seed": 284, "validation_size": 5000}},
                "epoch": 0,
            }, checkpoint_path)
            output = root / "vectors"
            manifest = export_layer(checkpoint_path, output, synthetic=True)
            self.assertTrue(manifest["verification"]["passed"])
            self.assertEqual(manifest["verification"]["model_dtype"], "float32")
            self.assertTrue(manifest["verification"]["fp32_numerical_gate_passed"])
            self.assertEqual(manifest["verification"]["mode"], "float32_numerical_verification")
            self.assertIn("passed_tolerance", manifest["verification"]["float32_replay"])
            self.assertEqual(manifest["convolution"]["input_shape"][1], 8)
            self.assertEqual(manifest["convolution"]["weight_shape"][:2], [8, 8])
            self.assertTrue(manifest["accumulator"]["int32_bound_verified"])
            self.assertEqual(manifest["checkpoint"]["sha256"], hashlib.sha256(checkpoint_path.read_bytes()).hexdigest())
            self.assertEqual(manifest["sample"]["split"], "validation")
            serialized = json.loads((output / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(serialized, manifest)
            for filename, metadata in manifest["files"].items():
                self.assertEqual(metadata["sha256"], hashlib.sha256((output / filename).read_bytes()).hexdigest())
            inputs = np.loadtxt(output / "input.txt", dtype=np.int64).reshape(manifest["convolution"]["input_shape"])
            weights = np.loadtxt(output / "weight.txt", dtype=np.int64).reshape(manifest["convolution"]["weight_shape"])
            shape = manifest["convolution"]["output_shape"]
            raw = np.loadtxt(output / "psum_raw.txt", dtype=np.int64).reshape(shape)
            final = np.loadtxt(output / "psum.txt", dtype=np.int64).reshape(shape)
            np.testing.assert_array_equal(integer_conv2d(inputs, weights, padding=manifest["convolution"]["padding"]), raw)
            np.testing.assert_array_equal(np.maximum(raw, 0), final)
            recovered = np.load(output / "psum_recovered.npy", allow_pickle=False)
            hooked = np.load(output / "next_input.npy", allow_pickle=False)
            self.assertLess(float(np.max(np.abs(recovered - hooked))), 1e-5)
            self.assertFalse((root / "data").exists())


    def test_float64_diagnostic_cannot_hide_float32_failure_or_different_codes(self):
        model = VGG16()
        with tempfile.TemporaryDirectory(prefix="ece284-diagnostic-test-") as directory:
            root = Path(directory)
            checkpoint_path = root / "model.pt"
            torch.save({
                "model_config": model.architecture_config(),
                "state_dict": model.state_dict(),
                "config": {"seed": 284}, "epoch": 0,
            }, checkpoint_path)
            # Fault injection simulates precision-dependent codes or a failed
            # FP32 hook check while preserving a genuinely passing FP64 run.
            for fault in ("activation_codes", "weight_codes", "maximum_absolute_error"):
                with self.subTest(fault=fault):
                    def capture_with_fp32_fault(current_model, image):
                        result = _capture(current_model, image)
                        if image.dtype == torch.float32:
                            if fault == "maximum_absolute_error":
                                result[fault] = 1e-3
                            else:
                                result[fault] = result[fault].copy()
                                value = int(result[fault].flat[0])
                                result[fault].flat[0] = value - 1 if value > 0 else value + 1
                        return result

                    output = root / fault
                    stdout = io.StringIO()
                    with mock.patch("software.export.export_layer._capture", side_effect=capture_with_fp32_fault):
                        with contextlib.redirect_stdout(stdout):
                            status = export_main([
                                "--checkpoint", str(checkpoint_path), "--output-dir", str(output),
                                "--synthetic", "--dtype", "float64",
                            ])
                    self.assertEqual(status, 2)
                    self.assertIn("DIAGNOSTIC ONLY", stdout.getvalue())
                    report = json.loads((output / "manifest.json").read_text(encoding="utf-8"))["verification"]
                    self.assertTrue(report["passed"])
                    self.assertFalse(report["fp32_numerical_gate_passed"])
                    self.assertEqual(report["mode"], "float64_diagnostic")


if __name__ == "__main__":
    unittest.main()
