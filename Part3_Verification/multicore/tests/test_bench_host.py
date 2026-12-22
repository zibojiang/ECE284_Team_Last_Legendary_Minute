"""Host benchmark checks. CUDA and archived timing results are not required."""

import argparse
import importlib.util
import unittest
from unittest.mock import Mock, patch

from Part3_Verification.multicore import bench_host as bench


class HostTimingTests(unittest.TestCase):
    def test_thread_sweep_is_positive_ordered_and_unique(self):
        self.assertEqual(bench.thread_list("1,2,4,8,20,4"), [1, 2, 4, 8, 20])
        for bad in ("", "1,,4", "0", "-1", "1.5"):
            with self.subTest(bad=bad), self.assertRaises(argparse.ArgumentTypeError):
                bench.thread_list(bad)

    def test_p95_nearest_rank_and_invalid_durations(self):
        self.assertEqual(bench.stats(list(range(20, 0, -1))), {"median_us": 10.5, "p95_us": 19, "n": 20})
        for bad in ([], [0], [-1], [float("nan")], [float("inf")]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                bench.stats(bad)

    def test_sync_wall_time_includes_each_completion(self):
        calls = []
        with patch.object(bench, "perf_counter_ns", side_effect=[0, 1500, 2000, 5500]):
            result = bench.wall(lambda: calls.append("forward"), 2, lambda: calls.append("sync"))
        self.assertEqual(calls, ["forward", "sync"] * 2)
        self.assertEqual(result, [1.5, 3.5])

    def test_event_groups_are_normalized_per_forward(self):
        torch = Mock()
        torch.cuda.Event.return_value.elapsed_time.return_value = 0.64  # milliseconds per 64 calls
        single = Mock()
        with patch.dict("sys.modules", {"torch": torch}):
            times = bench.events(bench.grouped(single, 64), 3, 64)
        self.assertEqual(single.call_count, 192)
        self.assertEqual(times, [10.0] * 3)


@unittest.skipUnless(importlib.util.find_spec("torch"), "PyTorch required for the CPU fixture check")
class HostFixtureTests(unittest.TestCase):
    def test_packed_fixture_matches_cpu_without_rounding(self):
        import torch
        x, weights, gold, files = bench.load_fixture()
        self.assertEqual(set(files), {"input.hex", "weight.hex", "raw.hex", "relu.hex"})
        self.assertEqual(tuple(x.shape), (1, 8, 4, 4))
        self.assertEqual(tuple(weights.shape), (512, 8, 3, 3))
        self.assertEqual([t.numel() for t in gold], [8192, 8192])
        raw = torch.nn.functional.conv2d(x, weights, padding=1)
        bench.check((raw, raw.relu()), gold)
        for index in (0, 1):
            outputs = [raw.clone(), raw.relu()]
            outputs[index][0, 0, 0, 0] += 0.125
            with self.subTest(index=index), self.assertRaises(ValueError):
                bench.check(outputs, gold)

    def test_fixture_digest_mismatch_is_rejected(self):
        with patch.object(bench, "digest", return_value="wrong"), self.assertRaisesRegex(ValueError, "input.hex"):
            bench.load_fixture()


if __name__ == "__main__":
    unittest.main()
