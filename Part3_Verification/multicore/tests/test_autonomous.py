"""Reject plausible-looking but inconsistent autonomous benchmark evidence."""

import unittest

from Part3_Verification.multicore import run_autonomous as auton


# Measured four-core smoke counters, kept small so parser validation does not
# require a simulator or a previous local work directory.
MEASURED = """AUTON_PERF_RESULT cores=4 tiles=4 waves=1 cycles=2667 host_transactions=508 alloc_commands=4 write_commands=432 input_writes=144 weight_writes=288 start_commands=4 read_commands=64 release_commands=4 idle_cycles=2159 host_backpressure_cycles=8 host_gap_cycles=0 wait_done_cycles=2150 responses=64 raw_lanes=512 relu_lanes=512 local_commands=7520 execute_commands=1296 busy_core_cycles=8600 array_busy_core_cycles=2664 allocated_core_cycles=9886 any_local_issue_cycles=2465 multi_local_issue_cycles=2231 all_local_issue_cycles=926 peak_local_issue=4 host_gap=0 protocol_checks=0
AUTON_PERF_CORE core=0 busy_cycles=2150 array_busy_cycles=666 allocated_cycles=2611 local_commands=1880 execute_commands=324
AUTON_PERF_CORE core=1 busy_cycles=2150 array_busy_cycles=666 allocated_cycles=2518 local_commands=1880 execute_commands=324
AUTON_PERF_CORE core=2 busy_cycles=2150 array_busy_cycles=666 allocated_cycles=2425 local_commands=1880 execute_commands=324
AUTON_PERF_CORE core=3 busy_cycles=2150 array_busy_cycles=666 allocated_cycles=2332 local_commands=1880 execute_commands=324
PASS autonomous_perf_tb
"""


class AutonomousEvidenceTests(unittest.TestCase):
    def test_valid_measured_concurrency(self):
        result = auton.parse_metrics(MEASURED, 4, 4)
        self.assertEqual(result["totals"]["host_transactions"], 508)
        self.assertEqual(result["totals"]["peak_local_issue"], 4)
        self.assertGreater(result["totals"]["local_commands"], result["totals"]["cycles"])

    def test_corrupt_counters_and_false_success_are_rejected(self):
        mutations = {
            "lost_input": MEASURED.replace("input_writes=144", "input_writes=143"),
            "shortened_timer": MEASURED.replace("cycles=2667", "cycles=2666"),
            "missing_output": MEASURED.replace("relu_lanes=512", "relu_lanes=504"),
            "phantom_fifth_core": MEASURED.replace("peak_local_issue=4", "peak_local_issue=5"),
            "unbalanced_work": MEASURED.replace("execute_commands=324", "execute_commands=323", 1),
            "duplicate_core": MEASURED.replace("core=3 ", "core=2 "),
            "negative_counter": MEASURED.replace("host_gap_cycles=0", "host_gap_cycles=-1"),
            "failure_and_pass": "FAIL autonomous_perf_tb: bad output\n" + MEASURED,
            "substring_pass": MEASURED.replace("PASS autonomous_perf_tb", "NOTPASS autonomous_perf_tb"),
            "duplicate_pass": MEASURED + "PASS autonomous_perf_tb\n",
        }
        for name, text in mutations.items():
            with self.subTest(name=name):
                with self.assertRaises(ValueError):
                    auton.parse_metrics(text, 4, 4)


if __name__ == "__main__":
    unittest.main()
