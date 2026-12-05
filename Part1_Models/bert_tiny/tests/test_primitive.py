"""Checks of the executable specification of the hardware primitive."""

import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from nlpmap import primitive as P  # noqa: E402


class PrimitiveReference(unittest.TestCase):
    def test_matches_scalar_loops(self):
        rng = np.random.default_rng(1)
        for t, d_in, d_out, relu in [(1, 8, 8, False), (5, 13, 3, True), (7, 64, 20, False)]:
            x = rng.integers(0, 16, size=(t, d_in))
            w = rng.integers(-8, 8, size=(d_out, d_in))
            c = rng.integers(-5000, 5000, size=d_out)
            y = P.matmul_ref(x, w, c, relu)
            for ti in range(t):
                for o in range(d_out):
                    acc = int(c[o])
                    for i in range(d_in):
                        acc += int(w[o, i]) * int(x[ti, i])
                    if relu and acc < 0:
                        acc = 0
                    self.assertEqual(int(y[ti, o]), acc)

    def test_signed_input_through_zero_point(self):
        rng = np.random.default_rng(2)
        signed = rng.integers(-8, 8, size=(6, 24))
        w = rng.integers(-7, 8, size=(10, 24))
        bias = rng.integers(-300, 300, size=10)
        const = bias - P.SIGNED_ZERO_POINT * w.sum(axis=1)
        y = P.matmul_ref(signed + P.SIGNED_ZERO_POINT, w, const)
        self.assertTrue(np.array_equal(y, signed @ w.T + bias))

    def test_tap_psums_add_up(self):
        rng = np.random.default_rng(3)
        x = rng.integers(0, 16, size=(9, 21))
        w = rng.integers(-8, 8, size=(11, 21))
        taps = P.tap_psums(x, w)                     # [M, K, T, 8]
        k, m = P.tile_counts(21, 11)
        self.assertEqual(taps.shape, (m, k, 9, 8))
        total = taps.sum(axis=1).transpose(1, 0, 2).reshape(9, m * 8)[:, :11]
        self.assertTrue(np.array_equal(total, P.matmul_ref(x, w)))

    def test_range_checks(self):
        with self.assertRaises(ValueError):
            P.matmul_ref([[16]], [[1]])
        with self.assertRaises(ValueError):
            P.matmul_ref([[1]], [[8]])
        with self.assertRaises(ValueError):
            P.matmul_ref([[1, 2]], [[1]])
        with self.assertRaises(ValueError):
            P.matmul_ref([[1]], [[1]], [1 << 31])

    def test_extreme_values_fit(self):
        x = np.full((2, 512), 15)
        y = P.matmul_ref(x, np.full((8, 512), -8))
        self.assertEqual(int(y.min()), -15 * 8 * 512)


class BiasTaps(unittest.TestCase):
    def test_every_constant_is_realised_exactly(self):
        values = np.arange(-3200, 3200)
        act = np.asarray(P.BIAS_TAP_ACT)
        for start in range(0, len(values), 8):
            chunk = values[start:start + 8]
            tiles = P.decompose_const(chunk)
            self.assertTrue(np.all(np.abs(tiles) <= P.BIAS_TAP_WEIGHT_MAX))
            got = (tiles * act[None, None, :]).sum(axis=(0, 2))
            self.assertTrue(np.array_equal(got, chunk))
            self.assertTrue(np.array_equal(P.bias_tap_value(tiles), chunk))
            peak = int(np.abs(chunk).max())
            self.assertEqual(tiles.shape[0], -(-peak // P.BIAS_TAP_LIMIT))

    def test_limits(self):
        self.assertEqual(P.BIAS_TAP_LIMIT, 742)
        self.assertEqual(P.decompose_const([0] * 8).shape[0], 0)
        self.assertEqual(P.decompose_const([742, -742, 0, 1, -1, 15, -15, 7]).shape[0], 1)
        self.assertEqual(P.decompose_const([743, 0, 0, 0, 0, 0, 0, 0]).shape[0], 2)


class CaseFiles(unittest.TestCase):
    def test_round_trip(self):
        rng = np.random.default_rng(4)
        x = rng.integers(0, 16, size=(4, 19))
        w = rng.integers(-7, 8, size=(5, 19))
        c = rng.integers(-900, 900, size=5)
        case = P.make_case("unit.roundtrip", x, w, c, relu=True, meta={"note": "test"})
        with tempfile.TemporaryDirectory() as tmp:
            P.write_case(Path(tmp) / "op", case)
            back = P.read_case(Path(tmp) / "op")
            self.assertEqual(P.list_cases(tmp), [Path(tmp) / "op"])
        for name in ("x", "w", "c", "y"):
            self.assertTrue(np.array_equal(getattr(case, name), getattr(back, name)))
        self.assertTrue(back.relu)
        self.assertEqual(back.meta, {"note": "test"})

    def test_wrong_expected_result_is_rejected(self):
        x = np.ones((1, 8), dtype=int)
        w = np.ones((8, 8), dtype=int)
        bad = P.matmul_ref(x, w) + 1
        with self.assertRaises(ValueError):
            P.make_case("unit.bad", x, w, y=bad)


if __name__ == "__main__":
    unittest.main()
