"""Check the timing rules and the archived multi-port comparison without a simulator."""
import copy
import json
import unittest

from Part3_Verification.multicore import run_multiport as bench

FOLDER = bench.HERE / "results/multiport-v1"


class MultiportTests(unittest.TestCase):
    def setUp(self):
        self.summary = json.loads((FOLDER / "summary.json").read_text(encoding="utf-8"))

    def test_archived_result(self):
        bench.check_summary(self.summary, FOLDER)
        self.assertEqual({(r["channels"], r["ports"]) for r in self.summary["runs"]},
                         {(c, p) for c in (64, 512) for p in (1, 2, 4, 8)})

    def test_changed_numbers_are_rejected(self):
        for key in ("cold", "warm", "comparisons"):
            changed = copy.deepcopy(self.summary)
            changed["runs"][3][key] += 1
            with self.subTest(key=key), self.assertRaises(ValueError):
                bench.check_summary(changed, FOLDER)

    def test_changed_logs_are_rejected(self):
        log = (FOLDER / "p2_cout64.log").read_text(encoding="utf-8")
        for old, new in (("PASS multiport_tb", "FAIL multiport_tb"), ("raw=1024", "raw=1016"), ("TOTAL job=1", "TOTAL job=0"),
                         ("stalls=5", "stalls=6"), ("PORT_CHECKS port=1", "NOTE port=1")):
            with self.subTest(new=new):
                self.assertIn(old, log)
                with self.assertRaises(ValueError):
                    bench.parse(log.replace(old, new, 1), 2, 8)


if __name__ == "__main__":
    unittest.main()
