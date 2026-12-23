"""Check the expected cycles and the archived two-DMA simulation without a simulator."""
import copy
import json
import unittest

from Part3_Verification.multicore import run_dual_dma as bench

FOLDER = bench.HERE / "results/dual-dma-v1"


class DualDmaTests(unittest.TestCase):
    def setUp(self):
        self.summary = json.loads((FOLDER / "summary.json").read_text(encoding="utf-8"))
        self.table = bench.cases()

    def log(self, name):
        return (FOLDER / f"{name}.log").read_text(encoding="utf-8")

    def test_expected_cycles(self):
        # Last RELEASE and last output beat, first load and resident weights.
        wanted = {(64, 2): [(442, 569), (349, 533)], (64, 1): [(594, 854), (425, 793)],
                  (512, 2): [(2549, 2613), (2153, 2325)], (512, 1): [(3842, 4438), (2245, 4377)]}
        for (channels, ports), values in wanted.items():
            with self.subTest(channels=channels, ports=ports):
                self.assertEqual([bench.expected_cycles(channels, ports, w)[:2] for w in (0, 1)], values)

    def test_archived_result(self):
        bench.check_summary(self.summary, FOLDER)
        kinds = [c["kind"] for c in self.table.values()]
        self.assertEqual({k: kinds.count(k) for k in ("weight", "reference", "tlast")}, {"weight": 2, "reference": 2, "tlast": 4})

    def test_changed_numbers_are_rejected(self):
        for name, key in (("ideal_p2_512", "release"), ("ideal_p2_512", "output"), ("ideal_p1_64", "output"), ("sequence_64", "warm")):
            changed = copy.deepcopy(self.summary)
            changed["cases"][name]["runs"][0][key] += 1
            with self.subTest(name=name, key=key), self.assertRaises(ValueError):
                bench.check_summary(changed, FOLDER)
        changed = copy.deepcopy(self.summary)
        del changed["cases"]["fault_weight_512"]
        with self.assertRaises(ValueError):
            bench.check_summary(changed, FOLDER)
        changed = copy.deepcopy(self.summary)
        changed["rtl"]["cluster_stream.v"] = "0" * 64
        with self.assertRaises(ValueError):
            bench.check_summary(changed, FOLDER)

    def test_changed_logs_are_rejected(self):
        name = "ideal_p2_64"
        log = self.log(name)
        bench.evaluate(name, self.table[name], log)
        for old, new in (("PASS dual_dma_tb", "FAIL dual_dma_tb"), ("mismatches=0", "mismatches=1"), ("beats=256", "beats=255"),
                         ("tlast=0", "tlast=1"), ("unstable=0", "unstable=1"), ("status=2", "status=66"), ("passed=1", "passed=0"),
                         ("EXIT_CODE: 0", "EXIT_CODE: 1"), ("RUN run=1", "NOTE run=1"), ("output=574", "output=600")):
            with self.subTest(new=new):
                self.assertIn(old, log)
                with self.assertRaises(ValueError):
                    bench.evaluate(name, self.table[name], log.replace(old, new, 1))

    def test_an_unnoticed_fault_is_rejected(self):
        clean = self.log("ideal_p2_64")
        for name in ("fault_weight_64", "fault_reference_64", "fault_tlast_early_64", "fault_tlast_missing_64", "fault_no_weights_64"):
            with self.subTest(name=name):
                bench.evaluate(name, self.table[name], self.log(name))
                with self.assertRaises(ValueError):
                    bench.evaluate(name, self.table[name], clean)


if __name__ == "__main__":
    unittest.main()
