"""Regression checks for training-distribution QAT calibration."""

from __future__ import annotations

import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import torch
from torch import nn
from torch.utils.data import DataLoader, TensorDataset

from software.models.vgg import VGG16
from software.quantization import LearnedStepQuantizer
from software.training.common import read_checkpoint
from software.training.train import _calibrate, make_parser, run_training


class CalibrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.previous_threads = torch.get_num_threads()
        torch.set_num_threads(2)

    @classmethod
    def tearDownClass(cls):
        torch.set_num_threads(cls.previous_threads)

    def setUp(self):
        torch.manual_seed(284)

    def test_fresh_qat_uses_training_batchnorm_distribution(self):
        model = VGG16()
        model.eval()
        inputs = torch.randn(8, 3, 32, 32)
        loader = DataLoader(
            TensorDataset(inputs, torch.arange(8) % 10), batch_size=8,
        )
        batchnorms = [module for module in model.modules() if isinstance(module, nn.BatchNorm2d)]
        counters_before = [module.num_batches_tracked.clone() for module in batchnorms]
        weights_before = {
            name: parameter.detach().clone()
            for name, parameter in model.named_parameters() if not name.endswith("raw_scale")
        }
        forward_modes = []
        mode_hook = model.register_forward_pre_hook(
            lambda module, args: forward_modes.append((module.training, torch.is_grad_enabled()))
        )
        try:
            observed = _calibrate(model, loader, torch.device("cpu"), 1)
        finally:
            mode_hook.remove()

        self.assertEqual(observed, 1)
        self.assertEqual(forward_modes, [(True, False)])
        self.assertFalse(model.training)
        for module, before in zip(batchnorms, counters_before):
            self.assertEqual(int(module.num_batches_tracked - before), 1)
        for module in model.modules():
            if isinstance(module, LearnedStepQuantizer):
                self.assertFalse(module.observer_enabled)
                self.assertTrue(bool(module.initialized))
                self.assertTrue(bool(torch.isfinite(module.scale)))
                self.assertGreater(float(module.scale.detach()), 0)
        self.assertTrue(all(parameter.grad is None for parameter in model.parameters()))
        for name, parameter in model.named_parameters():
            if name in weights_before:
                torch.testing.assert_close(parameter, weights_before[name], rtol=0, atol=0)

        upper_saturation = []

        def measure_classifier_inputs(module, args):
            bound = module.input_quant.scale.detach() * module.input_quant.qmax
            upper_saturation.append(float((args[0].detach() > bound).float().mean()))

        distribution_hook = model.classifier.register_forward_pre_hook(measure_classifier_inputs)
        try:
            model.train()
            with torch.no_grad():
                model(inputs)
        finally:
            distribution_hook.remove()
        # Eval-mode calibration of uninitialized BN statistics saturated about
        # 98% of this fixed batch's classifier inputs when training resumed.
        self.assertLess(upper_saturation[0], 0.5)

    def test_calibration_failure_disables_observers_and_restores_mode(self):
        model = VGG16()
        model.eval()
        loader = DataLoader(
            TensorDataset(torch.randn(2, 3, 32, 32), torch.zeros(2, dtype=torch.long)),
            batch_size=2,
        )

        def fail_calibration(module, args):
            raise RuntimeError("Deliberate calibration failure")

        failure_hook = model.features[0].register_forward_pre_hook(fail_calibration)
        try:
            with self.assertRaisesRegex(RuntimeError, "Deliberate calibration failure"):
                _calibrate(model, loader, torch.device("cpu"), 1)
        finally:
            failure_hook.remove()
        self.assertFalse(model.training)
        self.assertTrue(all(
            not module.observer_enabled
            for module in model.modules() if isinstance(module, LearnedStepQuantizer)
        ))

    def test_resume_repairs_best_checkpoint_after_interrupted_save(self):
        validation_metrics = {
            "loss": 1.0, "accuracy": 25.0, "correct": 1,
            "samples": 4, "full_dataset": False,
        }
        with tempfile.TemporaryDirectory(prefix="ece284-resume-test-") as directory:
            run_dir = Path(directory) / "run"
            parser = make_parser()
            initial_args = parser.parse_args([
                "--config", "configs/qat_w4a4.json", "--run-dir", str(run_dir),
                "--device", "cpu", "--synthetic", "--epochs", "2",
                "--batch-size", "2", "--stop-after-epochs", "1",
                "--max-train-batches", "1", "--max-eval-batches", "1",
            ])
            # Hold validation accuracy fixed so the second epoch cannot replace
            # the first epoch's best weights and conceal a failed repair.
            with mock.patch("software.training.train.evaluate_loader", return_value=validation_metrics):
                with contextlib.redirect_stdout(io.StringIO()):
                    run_training(initial_args)
                    first_last = read_checkpoint(run_dir / "last.pt")
                    self.assertEqual(first_last["epoch"], first_last["best_epoch"])
                    (run_dir / "best.pt").unlink()
                    resume_args = parser.parse_args([
                        "--resume", str(run_dir / "last.pt"), "--device", "cpu",
                    ])
                    run_training(resume_args)

            repaired_best = read_checkpoint(run_dir / "best.pt")
            self.assertEqual(repaired_best["epoch"], 1)
            self.assertEqual(repaired_best["best_epoch"], 1)
            self.assertEqual(set(repaired_best["state_dict"]), set(first_last["state_dict"]))
            for name, value in first_last["state_dict"].items():
                torch.testing.assert_close(repaired_best["state_dict"][name], value, rtol=0, atol=0)
            self.assertEqual(read_checkpoint(run_dir / "last.pt")["epoch"], 2)
            records = [json.loads(line) for line in (run_dir / "metrics.jsonl").read_text().splitlines()]
            self.assertEqual([record["epoch"] for record in records], [1, 2])


if __name__ == "__main__":
    unittest.main()
