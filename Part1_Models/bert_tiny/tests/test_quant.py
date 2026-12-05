"""Checks of the quantizers and of the batched integer matmul."""

import math
import sys
import unittest
from pathlib import Path

import numpy as np
import torch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from nlpmap import primitive as P  # noqa: E402
from nlpmap import quant as Q  # noqa: E402


class CodeRanges(unittest.TestCase):
    def setUp(self):
        torch.manual_seed(0)
        self.x = torch.randn(4000) * 3.0

    def test_signed_activation(self):
        q = Q.ActQuant(True, init_step=0.25)
        codes = q.int_codes(self.x)
        self.assertEqual(int(codes.min()), -8)
        self.assertEqual(int(codes.max()), 7)
        hw = q.hw_codes(self.x)
        self.assertEqual(q.zero_point, P.SIGNED_ZERO_POINT)
        self.assertEqual(int(hw.min()), 0)
        self.assertEqual(int(hw.max()), P.ACT_MAX)
        self.assertTrue(torch.equal(hw, codes + 8))

    def test_unsigned_activation(self):
        q = Q.ActQuant(False, init_step=0.1)
        codes = q.int_codes(self.x)
        self.assertEqual(int(codes.min()), 0)
        self.assertEqual(int(codes.max()), 15)
        self.assertEqual(q.zero_point, 0)
        self.assertTrue(torch.equal(q.hw_codes(self.x), codes))

    def test_weight_codes_never_reach_minus_eight(self):
        for cls in (Q.WeightQuant, Q.DynWeightQuant):
            q = cls(init_step=0.2)
            codes = q.int_codes(self.x)
            self.assertEqual(int(codes.min()), -7)
            self.assertEqual(int(codes.max()), 7)

    def test_other_bit_widths(self):
        self.assertEqual((Q.ActQuant(True, 8).qn, Q.ActQuant(True, 8).qp), (-128, 127))
        self.assertEqual((Q.ActQuant(False, 2).qn, Q.ActQuant(False, 2).qp), (0, 3))
        self.assertEqual((Q.WeightQuant(3).qn, Q.WeightQuant(3).qp), (-3, 3))

    def test_fake_value_is_step_times_code(self):
        for q in (Q.ActQuant(True, init_step=0.3), Q.ActQuant(False, init_step=0.3),
                  Q.WeightQuant(init_step=0.3)):
            codes = q.int_codes(self.x)
            self.assertTrue(torch.equal(q(self.x), codes * q.step))
            self.assertTrue(torch.equal(codes, torch.round(codes)))

    def test_step_is_positive_and_settable(self):
        q = Q.ActQuant(True)
        self.assertFalse(bool(q.initialized))
        q.set_step(0.125)
        self.assertTrue(bool(q.initialized))
        self.assertAlmostEqual(q.step_value(), 0.125, places=7)
        with self.assertRaises(ValueError):
            q.set_step(0.0)


class Gradients(unittest.TestCase):
    def test_straight_through_to_the_input(self):
        q = Q.ActQuant(True, init_step=0.5)
        x = torch.tensor([-10.0, -3.9, -0.3, 0.2, 1.7, 3.4, 9.0], requires_grad=True)
        q(x).sum().backward()
        # codes -8 .. 7 cover [-4.0, 3.5]: gradient 1 inside, 0 where the clamp is active
        self.assertTrue(torch.equal(x.grad, torch.tensor([0.0, 1.0, 1.0, 1.0, 1.0, 1.0, 0.0])))

    def test_lsq_gradient_of_the_step(self):
        step = 0.5
        q = Q.ActQuant(True, init_step=step)
        x = torch.tensor([-10.0, -3.9, -0.3, 0.2, 1.7, 3.4, 9.0])
        q(x).sum().backward()
        ratio = x / step
        inside = (ratio >= -8) & (ratio <= 7)
        per_item = torch.where(inside, torch.round(ratio) - ratio,
                               torch.clamp(ratio, -8, 7))
        scale = 1.0 / math.sqrt(x.numel() * 7)
        # the parameter is log(step): d/dlog(s) = s * d/ds
        expected = float(per_item.sum()) * scale * step
        self.assertAlmostEqual(float(q.log_step.grad), expected, places=5)

    def test_weight_quantizer_gradients(self):
        q = Q.WeightQuant(init_step=0.1)
        w = torch.tensor([[-2.0, -0.33, 0.04], [0.26, 0.69, 5.0]], requires_grad=True)
        q(w).sum().backward()
        self.assertTrue(torch.equal(w.grad, torch.tensor([[0.0, 1.0, 1.0], [1.0, 1.0, 0.0]])))
        self.assertTrue(math.isfinite(float(q.log_step.grad)))
        self.assertNotEqual(float(q.log_step.grad), 0.0)

    def test_bias_on_the_product_grid(self):
        grid = torch.tensor(0.01, requires_grad=True)
        bias = torch.tensor([0.1234, -0.0449, 0.0051], requires_grad=True)
        b_int = Q.bias_int(bias, grid)
        self.assertTrue(torch.equal(b_int, torch.tensor([12.0, -4.0, 1.0])))
        fake = Q.bias_fake(bias, grid)
        self.assertTrue(torch.equal(fake, b_int * grid))
        fake.sum().backward()
        self.assertTrue(torch.equal(bias.grad, torch.ones(3)))       # straight-through
        self.assertIsNone(grid.grad)                                 # the grid is not trained by it


class Calibration(unittest.TestCase):
    def test_mse_step_beats_the_full_range_step(self):
        torch.manual_seed(1)
        x = torch.randn(20000)
        step = Q.mse_step(x, -8, 7)
        full = float(x.abs().max()) / 8

        def error(s):
            return float(((torch.clamp(torch.round(x / s), -8, 7) * s - x) ** 2).mean())

        self.assertLessEqual(error(step), error(full))
        self.assertGreater(step, 0.0)

    def test_observer_sets_the_step(self):
        torch.manual_seed(2)
        q = Q.ActQuant(False)
        q.start_observing(seed=0)
        data = torch.rand(8, 16, 4)
        mask = torch.zeros(8, 16, 1, dtype=torch.bool)
        mask[:, :10] = True
        q.observe(data, mask)
        step = q.finish_observing()
        self.assertTrue(bool(q.initialized))
        self.assertAlmostEqual(step, Q.mse_step(data[:, :10], 0, 15), places=7)
        with self.assertRaises(RuntimeError):
            empty = Q.ActQuant(True)
            empty.start_observing()
            empty.finish_observing()


class IntegerMatmul(unittest.TestCase):
    def test_against_the_primitive(self):
        rng = np.random.default_rng(5)
        for t, d_in, d_out, relu in [(1, 128, 2, False), (9, 128, 512, True),
                                     (64, 512, 128, False), (17, 64, 17, False),
                                     (17, 17, 64, False), (3, 5, 7, True)]:
            x = rng.integers(0, 16, size=(t, d_in))
            w = rng.integers(-8, 8, size=(d_out, d_in))
            c = rng.integers(-4000, 4000, size=d_out)
            got = Q.int_matmul(torch.from_numpy(x).float(), torch.from_numpy(w).float(),
                               torch.from_numpy(c).float(), relu)
            self.assertEqual(got.dtype, torch.float64)
            self.assertTrue(np.array_equal(got.numpy().astype(np.int64),
                                           P.matmul_ref(x, w, c, relu)))

    def test_extreme_codes(self):
        x = np.full((4, 512), 15)
        for value in (-8, 7):
            w = np.full((8, 512), value)
            c = np.full(8, -123456 if value > 0 else 123456)
            got = Q.int_matmul(torch.from_numpy(x).float(), torch.from_numpy(w).float(),
                               torch.from_numpy(c).double())
            self.assertTrue(np.array_equal(got.numpy().astype(np.int64), P.matmul_ref(x, w, c)))

    def test_batched_operands(self):
        rng = np.random.default_rng(6)
        x = rng.integers(0, 16, size=(3, 2, 11, 64))          # [B, H, T, d_in]
        w = rng.integers(-7, 8, size=(3, 2, 11, 64))          # [B, H, d_out, d_in]
        c = rng.integers(-900, 900, size=(3, 2, 11))
        got = Q.int_matmul(torch.from_numpy(x).float(), torch.from_numpy(w).float(),
                           torch.from_numpy(c).float()).numpy().astype(np.int64)
        for b in range(3):
            for h in range(2):
                self.assertTrue(np.array_equal(got[b, h], P.matmul_ref(x[b, h], w[b, h], c[b, h])))

    def test_no_constant(self):
        x = torch.tensor([[1.0, 2.0, 3.0]])
        w = torch.tensor([[1.0, -1.0, 2.0], [0.0, 0.0, -3.0]])
        self.assertTrue(torch.equal(Q.int_matmul(x, w), torch.tensor([[5.0, -9.0]],
                                                                    dtype=torch.float64)))
        self.assertTrue(torch.equal(Q.int_matmul(x, w, relu=True),
                                    torch.tensor([[5.0, 0.0]], dtype=torch.float64)))


if __name__ == "__main__":
    unittest.main()
