"""Exercise resident input accounting and paired cycle comparisons without Icarus."""

from pathlib import Path
import unittest
from unittest.mock import patch

from Part3_Verification.multicore import run_local_accum as bench

bc = bench.bc

# Measured Cout=32, seed=7, two cores, two waves. Only the counter and PASS
# records are needed. The archived stream control reloads inputs on every tile.
LOCAL = """LOCAL_ACCUM_RESULT updates=576 concurrent_reads=18
BCAST_PERF_RESULT cores=2 tiles=4 waves=2 cycles=787 host_transactions=400 alloc_commands=4 write_commands=288 input_writes=36 weight_writes=288 start_commands=4 read_commands=64 release_commands=4 idle_cycles=387 host_backpressure_cycles=9 host_gap_cycles=0 wait_done_cycles=377 responses=64 raw_lanes=512 relu_lanes=512 local_commands=936 execute_commands=576 busy_core_cycles=936 array_busy_core_cycles=924 allocated_core_cycles=1471 any_local_issue_cycles=635 multi_local_issue_cycles=301 all_local_issue_cycles=301 peak_local_issue=2 host_gap=0 protocol_checks=0 overlapping_host_read_with_local_pmem_reads=0 early_read_commands=48 host_policy=1 positions_per_tap=16 issue_cycles_per_tile=234 xmem_reads=864 l0_pushes=864 weight_loads=288 ofifo_pops=576 pmem_writes=0 pmem_reads=0 sfu_adds=0 sfu_clears=0 sfu_relus=0 input_mode=2 write_all_commands=36 input_words_delivered=72 weight_words_delivered=288 broadcast_targets=72 peak_broadcast_targets=2
BCAST_PERF_CORE core=0 busy_cycles=468 array_busy_cycles=462 allocated_cycles=689 local_commands=468 execute_commands=288 phase_other=0 phase_weight=0 phase_activation=0 phase_execute=436 phase_store=32 phase_sfu=0
BCAST_PERF_CORE core=1 busy_cycles=468 array_busy_cycles=462 allocated_cycles=782 local_commands=468 execute_commands=288 phase_other=0 phase_weight=0 phase_activation=0 phase_execute=436 phase_store=32 phase_sfu=0
PASS broadcast_perf_tb
"""
FUSED = """BCAST_PERF_RESULT cores=2 tiles=4 waves=2 cycles=1175 host_transactions=400 alloc_commands=4 write_commands=288 input_writes=36 weight_writes=288 start_commands=4 read_commands=64 release_commands=4 idle_cycles=775 host_backpressure_cycles=9 host_gap_cycles=0 wait_done_cycles=765 responses=64 raw_lanes=512 relu_lanes=512 local_commands=1712 execute_commands=576 busy_core_cycles=1712 array_busy_core_cycles=924 allocated_core_cycles=2247 any_local_issue_cycles=1023 multi_local_issue_cycles=689 all_local_issue_cycles=689 peak_local_issue=2 host_gap=0 protocol_checks=0 overlapping_host_read_with_local_pmem_reads=28 early_read_commands=48 host_policy=1 positions_per_tap=16 issue_cycles_per_tile=428 xmem_reads=864 l0_pushes=864 weight_loads=288 ofifo_pops=576 pmem_writes=704 pmem_reads=640 sfu_adds=576 sfu_clears=64 sfu_relus=64 input_mode=2 write_all_commands=36 input_words_delivered=72 weight_words_delivered=288 broadcast_targets=72 peak_broadcast_targets=2
BCAST_PERF_CORE core=0 busy_cycles=856 array_busy_cycles=462 allocated_cycles=1077 local_commands=856 execute_commands=288 phase_other=0 phase_weight=0 phase_activation=0 phase_execute=436 phase_store=32 phase_sfu=388
BCAST_PERF_CORE core=1 busy_cycles=856 array_busy_cycles=462 allocated_cycles=1170 local_commands=856 execute_commands=288 phase_other=0 phase_weight=0 phase_activation=0 phase_execute=436 phase_store=32 phase_sfu=388
PASS broadcast_perf_tb
"""
STREAM = """FUSED_PERF_RESULT cores=2 tiles=4 waves=2 cycles=1246 host_transactions=508 alloc_commands=4 write_commands=432 input_writes=144 weight_writes=288 start_commands=4 read_commands=64 release_commands=4 idle_cycles=738 host_backpressure_cycles=10 host_gap_cycles=0 wait_done_cycles=727 responses=64 raw_lanes=512 relu_lanes=512 local_commands=1712 execute_commands=576 busy_core_cycles=1712 array_busy_core_cycles=924 allocated_core_cycles=2243 any_local_issue_cycles=1097 multi_local_issue_cycles=615 all_local_issue_cycles=615 peak_local_issue=2 host_gap=0 protocol_checks=0 overlapping_host_read_with_local_pmem_reads=28 early_read_commands=48 host_policy=1 positions_per_tap=16 issue_cycles_per_tile=428 xmem_reads=864 l0_pushes=864 weight_loads=288 ofifo_pops=576 pmem_writes=704 pmem_reads=640 sfu_adds=576 sfu_clears=64 sfu_relus=64
FUSED_PERF_CORE core=0 busy_cycles=856 array_busy_cycles=462 allocated_cycles=1112 local_commands=856 execute_commands=288 phase_other=0 phase_weight=0 phase_activation=0 phase_execute=436 phase_store=32 phase_sfu=388
FUSED_PERF_CORE core=1 busy_cycles=856 array_busy_cycles=462 allocated_cycles=1131 local_commands=856 execute_commands=288 phase_other=0 phase_weight=0 phase_activation=0 phase_execute=436 phase_store=32 phase_sfu=388
PASS fused_perf_tb
"""


def parse(log, local=True):
    return bc.parse_metrics(log, 2, 4, "stream", "resident", local_accum=local)


def pair():
    return {(variant, 32, 7, 2): {"metrics": parse(log, variant == "local"),
                                  "checks": {s: {"reordered_sha256": s} for s in ("raw", "relu")}}
            for variant, log in (("local", LOCAL), ("fused", FUSED))}


class ResidentTests(unittest.TestCase):
    def test_one_broadcast_per_job_across_refills(self):
        for policy in ("barrier", "stream"):
            for cores in (1, 2, 4):
                with self.subTest(policy=policy, cores=cores):
                    plan = bc.host_plan(cores, 8, policy, "resident")
                    self.assertEqual(plan["host_transactions"], 764)
                    self.assertEqual(plan["write_all_commands"], 36)
                    self.assertEqual(plan["input_words_delivered"], 36 * cores)
                    self.assertEqual(plan["weight_writes"], 576)
        self.assertEqual(bc.host_plan(4, 8, "barrier", "broadcast")["write_all_commands"], 72)
        self.assertEqual(bc.host_plan(4, 8, "stream", "broadcast")["write_all_commands"], 180)
        self.assertEqual(bc.host_plan(4, 8, "stream", "legacy")["host_transactions"], 1016)

    def test_local_updates_are_distinct_from_pmem_reads(self):
        totals = parse(LOCAL)["totals"]
        self.assertEqual(totals["local_updates"], 576)
        self.assertEqual(totals["overlapping_host_read_with_updates"], 18)
        self.assertEqual(totals["overlapping_host_read_with_local_pmem_reads"], 0)
        with self.assertRaises(ValueError):
            parse(LOCAL, local=False)
        with self.assertRaises(ValueError):
            parse(FUSED)
        with self.assertRaises(ValueError):
            bc.parse_metrics(LOCAL, 2, 4, "stream", "broadcast", local_accum=True)

    def test_incomplete_or_impossible_evidence_is_rejected(self):
        record = LOCAL.splitlines()[0]
        for old, new in ((record, ""), (record, record + "\n" + record),
                         ("updates=576", "updates=575"), ("concurrent_reads=18", "concurrent_reads=65"),
                         ("input_words_delivered=72", "input_words_delivered=144"),
                         (" write_all_commands=36", ""), (" pmem_reads=0 ", " pmem_reads=1 "),
                         ("local_pmem_reads=0", "local_pmem_reads=1"),
                         ("phase_store=32", "phase_store=31"), ("PASS broadcast_perf_tb", "")):
            with self.subTest(old=old, new=new), self.assertRaises(ValueError):
                parse(LOCAL.replace(old, new, 1))


class ComparisonTests(unittest.TestCase):
    def test_resident_and_archived_speedups_keep_distinct_numerators(self):
        cycles = {("direct", 1): 9112, ("direct", 2): 8568, ("fused_stream", 2): 1246}

        def lookup(controls, kind, fixture, channels, seed, cores):
            self.assertEqual((channels, seed), (32, 7))
            return cycles[kind, cores]

        with patch.object(bench, "control_cycles", side_effect=lookup):
            result, = bench.compare(pair(), {(32, 7): {}}, {"direct": (), "fused_stream": ()})
        self.assertEqual(result["issued_macs"], 36864)
        self.assertAlmostEqual(result["local_speedup"], 1175 / 787)
        self.assertAlmostEqual(result["vs_direct_1core"], 9112 / 787)
        self.assertAlmostEqual(result["vs_direct_same_cores"], 8568 / 787)
        self.assertAlmostEqual(result["vs_fused_stream"], 1246 / 787)

    def test_unequal_work_or_outputs_cannot_earn_a_speedup(self):
        for key in ("host_transactions", "input_words_delivered", "execute_commands", "ofifo_pops"):
            rows = pair()
            rows["local", 32, 7, 2]["metrics"]["totals"][key] -= 1
            with self.subTest(key=key), self.assertRaises(ValueError):
                bench.compare(rows, {}, {})
        for stage in ("raw", "relu"):
            rows = pair()
            rows["fused", 32, 7, 2]["checks"][stage]["reordered_sha256"] = "different"
            with self.subTest(stage=stage), self.assertRaises(ValueError):
                bench.compare(rows, {}, {})

    @patch.object(Path, "read_text", return_value=STREAM)
    def test_archived_control_must_match_fixture_log_and_outputs(self, read_text):
        fixture = {"fixture_sha256": "job", "files": {s + ".hex": {"sha256": s} for s in ("raw", "relu")}}
        row = {"ok": True, "fixture_sha256": "job", "directory": "example",
               "metrics": bc.fused.parse_metrics(STREAM, 2, 4, "fused", "stream"),
               "correctness": {s: {"reordered_sha256": s, "lanes": 512, "mismatches": 0}
                               for s in ("raw", "relu")}}
        controls = {"fused_stream": (None, None, {(32, 7, 2): row})}
        args = controls, "fused_stream", fixture, 32, 7, 2
        self.assertEqual(bench.control_cycles(*args), 1246)
        read_text.assert_called_once()
        for fields, change in ((row, {"fixture_sha256": "other"}),
                               (row["metrics"]["totals"], {"cycles": 1245}),
                               (row["correctness"]["raw"], {"lanes": 511}),
                               (row["correctness"]["relu"], {"reordered_sha256": "other"})):
            with self.subTest(change=change), patch.dict(fields, change), self.assertRaises(ValueError):
                bench.control_cycles(*args)


if __name__ == "__main__":
    unittest.main()
