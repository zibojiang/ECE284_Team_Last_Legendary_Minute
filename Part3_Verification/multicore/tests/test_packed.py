"""Unit tests for workload parity, cold/warm accounting, and platform ratios."""
import copy
import json
import math
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from Part3_Verification.multicore import run_packed as bench
from Part3_Verification.multicore import compare_platforms as platforms


LOG = """PACKED_RESULT job=0 tiles=8 cycles=797 transactions=476 stalls=17 waits=304 inputs=36 packets=288 reads=128 executes=1152 updates=1152 loads=576 xreads=1728 busy=1872 raw_output=0
PACKED_RESULT job=1 tiles=8 cycles=617 transactions=188 stalls=17 waits=412 inputs=36 packets=0 reads=128 executes=1152 updates=1152 loads=576 xreads=1728 busy=1872 raw_output=0
PASS packed_perf_tb rejected=10
"""


class WeightTests(unittest.TestCase):
    def test_pair(self):
        cold, warm = bench.metrics(LOG, 8, False)
        self.assertEqual(cold["transactions"] - warm["transactions"], 8 * 36)
        self.assertEqual(cold["executes"], warm["executes"])

    def test_partial_or_hidden_work(self):
        for before, after in [("packets=0", "packets=1"), ("inputs=36", "inputs=0"),
                              ("waits=412", "waits=411"), ("cycles=797", "cycles=796"),
                              ("updates=1152", "updates=1151"), ("loads=576", "loads=575"),
                              ("busy=1872", "busy=1872 extra=1"), ("rejected=10", "rejected=0"),
                              ("job=1", "job=0"), ("job=1", "job=1 job=1")]:
            with self.subTest(field=before), self.assertRaises(ValueError):
                bench.metrics(LOG.replace(before, after), 8, False)
        for bad in (LOG + LOG, LOG + "FAIL wrong response", LOG + "ERROR: read failed"):
            with self.assertRaises(ValueError):
                bench.metrics(bad, 8, False)
        with self.assertRaises(ValueError):
            bench.metrics(LOG, 8, True)

    def test_fresh_activation_and_fixed_weights(self):
        with TemporaryDirectory() as d:
            path = Path(d) / "pair"
            sha = bench.vectors(path, 32, 23)
            self.assertEqual(sha["0/weight.hex"], sha["1/weight.hex"])
            self.assertNotEqual(sha["0/input.hex"], sha["1/input.hex"])
            self.assertNotEqual(sha["0/raw.hex"], sha["1/raw.hex"])
            for job in ("0", "1"):
                info = json.loads((path / job / "fixture.json").read_text())
                bench.base.verify_fixture(path / job, info)
                self.assertEqual(info["issued_array_macs"], 4 * 9216)
            (path / "1/weight.hex").write_text("00000000")
            with self.assertRaises(ValueError):
                bench.fixture_hashes(path)


class PlatformTests(unittest.TestCase):
    def test_mhz_and_transfer_cost(self):
        self.assertAlmostEqual(platforms.latency(4201, 100, 5), 47.01)
        for mhz, cost in [(0, 1), (100, -1), (math.inf, 0), (20, math.nan)]:
            with self.assertRaises(ValueError):
                platforms.latency(4201, mhz, cost)

    def test_events_are_not_latency(self):
        data = dict(hardware=[dict(design="c4", cores=4, mode="warm", cycles=4000)],
                    timing={"c4": dict(period=10, wns=0.1, whs=0.1)},
                    host={"cuda_resident_wall": dict(median_us=50), "cuda_resident_event": dict(median_us=5)})
        rows = platforms.compare(data, 100, 0)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["baseline_div_projected"], 1.25)
        self.assertTrue(rows[0]["ooc_target_met"])
        self.assertAlmostEqual(platforms.compare(data, 100, 10)[0]["baseline_div_projected"], 1)
        data["timing"]["c4"]["wns"] = -0.1
        self.assertFalse(platforms.compare(data, 100, 0)[0]["ooc_target_met"])

    def test_pick_fastest_valid_median_per_category(self):
        rows = []
        for variant in ("resident_wall", "resident_event", "io_wall", "full_transfer_wall"):
            rows.append(dict(device="cuda", metric=variant, calls_per_sample=64 if variant.endswith("event") else 1,
                             n=3, samples_us=[2, 3, 1], median_us=2, p95_us=3, raw_lanes=8192, relu_lanes=8192,
                             mismatches=0))
        rows.append(dict(rows[0], device="cpu"))
        rows.append(dict(rows[0], device="cpu", median_us=1, samples_us=[1, 3, 1]))
        fixture = dict(args=dict(event_group=64, samples=3, repeats=1), runs=rows)
        self.assertEqual(platforms.select(fixture)["cpu_resident_wall"]["median_us"], 1)
        for field in ("median_us", "p95_us", "n", "calls_per_sample", "raw_lanes", "mismatches"):
            data = copy.deepcopy(fixture)
            data["runs"][1][field] += 1
            with self.subTest(field=field), self.assertRaises(ValueError):
                platforms.select(data)


if __name__ == "__main__":
    unittest.main()
