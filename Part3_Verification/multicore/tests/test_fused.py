"""Reject plausible-looking but inconsistent fused-schedule benchmark evidence."""

import copy
import unittest

from Part3_Verification.multicore import run_fused as fused


# Measured seed-7 counters, kept as text so parser validation needs neither a
# simulator nor a previous local work directory.
FUSED = """FUSED_PERF_RESULT cores=4 tiles=4 waves=1 cycles=945 host_transactions=508 alloc_commands=4 write_commands=432 input_writes=144 weight_writes=288 start_commands=4 read_commands=64 release_commands=4 idle_cycles=437 host_backpressure_cycles=8 host_gap_cycles=0 wait_done_cycles=428 responses=64 raw_lanes=512 relu_lanes=512 local_commands=1712 execute_commands=576 busy_core_cycles=1712 array_busy_core_cycles=924 allocated_core_cycles=2998 any_local_issue_cycles=761 multi_local_issue_cycles=539 all_local_issue_cycles=95 peak_local_issue=4 host_gap=0 protocol_checks=0 overlapping_host_read_with_local_pmem_reads=0 early_read_commands=0 host_policy=0 positions_per_tap=16 issue_cycles_per_tile=428 xmem_reads=864 l0_pushes=864 weight_loads=288 ofifo_pops=576 pmem_writes=704 pmem_reads=640 sfu_adds=576 sfu_clears=64 sfu_relus=64
FUSED_PERF_CORE core=0 busy_cycles=428 array_busy_cycles=231 allocated_cycles=889 local_commands=428 execute_commands=144 phase_other=0 phase_weight=0 phase_activation=0 phase_execute=218 phase_store=16 phase_sfu=194
FUSED_PERF_CORE core=1 busy_cycles=428 array_busy_cycles=231 allocated_cycles=796 local_commands=428 execute_commands=144 phase_other=0 phase_weight=0 phase_activation=0 phase_execute=218 phase_store=16 phase_sfu=194
FUSED_PERF_CORE core=2 busy_cycles=428 array_busy_cycles=231 allocated_cycles=703 local_commands=428 execute_commands=144 phase_other=0 phase_weight=0 phase_activation=0 phase_execute=218 phase_store=16 phase_sfu=194
FUSED_PERF_CORE core=3 busy_cycles=428 array_busy_cycles=231 allocated_cycles=610 local_commands=428 execute_commands=144 phase_other=0 phase_weight=0 phase_activation=0 phase_execute=218 phase_store=16 phase_sfu=194
PASS fused_perf_tb
"""

# Same RTL, eight tiles, host collects and refills without a wave barrier.
STREAM = """FUSED_PERF_RESULT cores=4 tiles=8 waves=2 cycles=1506 host_transactions=1016 alloc_commands=8 write_commands=864 input_writes=288 weight_writes=576 start_commands=8 read_commands=128 release_commands=8 idle_cycles=490 host_backpressure_cycles=20 host_gap_cycles=0 wait_done_cycles=469 responses=128 raw_lanes=1024 relu_lanes=1024 local_commands=3424 execute_commands=1152 busy_core_cycles=3424 array_busy_core_cycles=1848 allocated_core_cycles=4562 any_local_issue_cycles=1376 multi_local_issue_cycles=1135 all_local_issue_cycles=133 peak_local_issue=4 host_gap=0 protocol_checks=0 overlapping_host_read_with_local_pmem_reads=98 early_read_commands=112 host_policy=1 positions_per_tap=16 issue_cycles_per_tile=428 xmem_reads=1728 l0_pushes=1728 weight_loads=576 ofifo_pops=1152 pmem_writes=1408 pmem_reads=1280 sfu_adds=1152 sfu_clears=128 sfu_relus=128
FUSED_PERF_CORE core=0 busy_cycles=856 array_busy_cycles=462 allocated_cycles=1112 local_commands=856 execute_commands=288 phase_other=0 phase_weight=0 phase_activation=0 phase_execute=436 phase_store=32 phase_sfu=388
FUSED_PERF_CORE core=1 busy_cycles=856 array_busy_cycles=462 allocated_cycles=1131 local_commands=856 execute_commands=288 phase_other=0 phase_weight=0 phase_activation=0 phase_execute=436 phase_store=32 phase_sfu=388
FUSED_PERF_CORE core=2 busy_cycles=856 array_busy_cycles=462 allocated_cycles=1150 local_commands=856 execute_commands=288 phase_other=0 phase_weight=0 phase_activation=0 phase_execute=436 phase_store=32 phase_sfu=388
FUSED_PERF_CORE core=3 busy_cycles=856 array_busy_cycles=462 allocated_cycles=1169 local_commands=856 execute_commands=288 phase_other=0 phase_weight=0 phase_activation=0 phase_execute=436 phase_store=32 phase_sfu=388
PASS fused_perf_tb
"""

# The archived staged sequencer measured through the generalized harness.
STAGED = """FUSED_PERF_RESULT cores=4 tiles=4 waves=1 cycles=2667 host_transactions=508 alloc_commands=4 write_commands=432 input_writes=144 weight_writes=288 start_commands=4 read_commands=64 release_commands=4 idle_cycles=2159 host_backpressure_cycles=8 host_gap_cycles=0 wait_done_cycles=2150 responses=64 raw_lanes=512 relu_lanes=512 local_commands=7520 execute_commands=1296 busy_core_cycles=8600 array_busy_core_cycles=2664 allocated_core_cycles=9886 any_local_issue_cycles=2465 multi_local_issue_cycles=2231 all_local_issue_cycles=926 peak_local_issue=4 host_gap=0 protocol_checks=0 overlapping_host_read_with_local_pmem_reads=0 early_read_commands=0 host_policy=0 positions_per_tap=36 issue_cycles_per_tile=1880 xmem_reads=1584 l0_pushes=1584 weight_loads=288 ofifo_pops=1296 pmem_writes=1424 pmem_reads=640 sfu_adds=576 sfu_clears=64 sfu_relus=64
FUSED_PERF_CORE core=0 busy_cycles=2150 array_busy_cycles=666 allocated_cycles=2611 local_commands=1880 execute_commands=324 phase_other=0 phase_weight=351 phase_activation=648 phase_execute=459 phase_store=324 phase_sfu=368
FUSED_PERF_CORE core=1 busy_cycles=2150 array_busy_cycles=666 allocated_cycles=2518 local_commands=1880 execute_commands=324 phase_other=0 phase_weight=351 phase_activation=648 phase_execute=459 phase_store=324 phase_sfu=368
FUSED_PERF_CORE core=2 busy_cycles=2150 array_busy_cycles=666 allocated_cycles=2425 local_commands=1880 execute_commands=324 phase_other=0 phase_weight=351 phase_activation=648 phase_execute=459 phase_store=324 phase_sfu=368
FUSED_PERF_CORE core=3 busy_cycles=2150 array_busy_cycles=666 allocated_cycles=2332 local_commands=1880 execute_commands=324 phase_other=0 phase_weight=351 phase_activation=648 phase_execute=459 phase_store=324 phase_sfu=368
PASS fused_perf_tb
"""


class FusedEvidenceTests(unittest.TestCase):
    def test_measured_fused_wave_is_accepted(self):
        result = fused.parse_metrics(FUSED, 4, 4, "fused")
        totals = result["totals"]
        self.assertEqual(totals["cycles"], 945)
        self.assertEqual(totals["cycles"], 129 * 4 + 429 * 1)
        self.assertEqual(totals["execute_commands"], 4 * 144)
        self.assertEqual([row["busy_cycles"] for row in result["per_core"]], [428] * 4)

    def test_each_record_is_accepted_only_as_what_it_is(self):
        self.assertEqual(fused.parse_metrics(STREAM, 4, 8, "fused", "stream")["totals"]["cycles"], 1506)
        self.assertEqual(fused.parse_metrics(STAGED, 4, 4, "staged")["totals"]["cycles"], 2667)
        wrong = {
            "stream_reported_as_barrier": (STREAM, 4, 8, "fused", "barrier"),
            "barrier_reported_as_stream": (FUSED, 4, 4, "fused", "stream"),
            "staged_reported_as_fused": (STAGED, 4, 4, "fused", "barrier"),
            "fused_reported_as_staged": (FUSED, 4, 4, "staged", "barrier"),
            "wrong_core_count": (FUSED, 2, 4, "fused", "barrier"),
            "wrong_tile_count": (FUSED, 4, 8, "fused", "barrier"),
            "unexercised_host_gap": (FUSED, 4, 4, "fused", "barrier", 2),
            "unexercised_protocol_probes": (FUSED, 4, 4, "fused", "barrier", 0, True),
        }
        for name, arguments in wrong.items():
            with self.subTest(name=name):
                with self.assertRaises(ValueError):
                    fused.parse_metrics(*arguments)

    def test_corrupt_counters_and_false_success_are_rejected(self):
        mutations = {
            "lost_input": FUSED.replace("input_writes=144", "input_writes=143"),
            "shortened_timer": FUSED.replace("cycles=945", "cycles=944"),
            "missing_output": FUSED.replace("relu_lanes=512", "relu_lanes=504"),
            "phantom_fifth_core": FUSED.replace("peak_local_issue=4", "peak_local_issue=5"),
            "unbalanced_work": FUSED.replace("execute_commands=144", "execute_commands=143", 1),
            "skipped_vector": FUSED.replace("ofifo_pops=576", "ofifo_pops=575"),
            "skipped_tap_sum": FUSED.replace("sfu_adds=576", "sfu_adds=575"),
            "missing_writeback": FUSED.replace("pmem_writes=704", "pmem_writes=703"),
            "slower_core": FUSED.replace("busy_cycles=428", "busy_cycles=429", 1),
            "relabelled_phase": FUSED.replace("phase_store=16 phase_sfu=194", "phase_store=17 phase_sfu=193", 1),
            "unrequested_probe": FUSED.replace("protocol_checks=0", "protocol_checks=1"),
            "read_before_barrier": FUSED.replace("early_read_commands=0", "early_read_commands=16"),
            "missing_counter": FUSED.replace(" sfu_relus=64", ""),
            "invented_counter": FUSED.replace(" sfu_relus=64", " sfu_relus=64 bonus=1"),
            "duplicate_core": FUSED.replace("core=3 ", "core=2 "),
            "negative_counter": FUSED.replace("host_gap_cycles=0", "host_gap_cycles=-1"),
            "failure_and_pass": "FAIL fused_perf_tb: bad output\n" + FUSED,
            "substring_pass": FUSED.replace("PASS fused_perf_tb", "NOTPASS fused_perf_tb"),
            "duplicate_pass": FUSED + "PASS fused_perf_tb\n",
            "other_testbench_pass": FUSED.replace("PASS fused_perf_tb", "PASS autonomous_perf_tb"),
        }
        for name, text in mutations.items():
            with self.subTest(name=name):
                self.assertNotEqual(text, FUSED)
                with self.assertRaises(ValueError):
                    fused.parse_metrics(text, 4, 4, "fused")

    def test_pinned_schedules_follow_from_the_fixed_workload(self):
        staged, new = fused.SEQUENCERS["staged"], fused.SEQUENCERS["fused"]
        for spec in (staged, new):
            self.assertEqual(sum(spec["phase_cycles_per_tile"].values()), spec["busy_cycles_per_tile"])
        old_work = fused.workload_per_tile(staged["positions_per_tap"])
        new_work = fused.workload_per_tile(new["positions_per_tap"])
        # Staged: one micro-operation per clock (a store is one pop+write clock)
        # and 23 SFU clocks per output pixel.
        self.assertEqual(old_work["xmem_reads"] + old_work["l0_pushes"] + old_work["weight_loads"] +
                         old_work["execute_commands"] + old_work["ofifo_pops"] + 16 * 23,
                         staged["issue_cycles_per_tile"])
        # Fused: one XMEM read per clock, two clocks of read->push->pop latency,
        # the sixteen clocks the last vectors need to leave the array, then one
        # PMEM access per clock in the SFU pass plus the last ReLU and its store.
        sfu_accesses = new_work["pmem_reads"] + 32
        self.assertEqual(new_work["xmem_reads"] + 2 + 16 + sfu_accesses + 2, new["busy_cycles_per_tile"])
        self.assertEqual(new["phase_cycles_per_tile"]["phase_sfu"], sfu_accesses + 2)
        # Only never-read array results disappear; the SFU and output work do not.
        self.assertEqual(old_work["execute_commands"] - new_work["execute_commands"], 9 * 20)
        for name in ("weight_loads", "pmem_reads", "sfu_adds", "sfu_clears", "sfu_relus"):
            self.assertEqual(old_work[name], new_work[name])

    def test_harness_equivalence_requires_every_archived_item(self):
        metrics = fused.parse_metrics(STAGED, 4, 4, "staged")
        hashes = {stage: {"readback_sha256": stage + "1", "expected_sha256": stage + "2",
                          "reordered_sha256": stage + "2"} for stage in ("raw", "relu")}
        added = set(fused.TOTAL_FIELDS) - {"cycles", "cores", "tiles", "waves", "host_transactions"}
        archived = {"directory": "archived/run", "correctness": copy.deepcopy(hashes),
                    "metrics": {"totals": {k: v for k, v in metrics["totals"].items() if k not in added},
                                "per_core": [{k: v for k, v in row.items() if not k.startswith("phase_")}
                                             for row in metrics["per_core"]]}}
        report = fused.harness_equivalence(metrics, hashes, archived)
        self.assertTrue(report["identical"])
        self.assertEqual(report["items_compared"], 5 + 4 * 6 + 6)
        changed_cycle = copy.deepcopy(archived)
        changed_cycle["metrics"]["totals"]["cycles"] += 1
        changed_core = copy.deepcopy(archived)
        changed_core["metrics"]["per_core"][2]["allocated_cycles"] -= 1
        changed_bytes = copy.deepcopy(archived)
        changed_bytes["correctness"]["relu"]["readback_sha256"] = "different"
        missing_core = copy.deepcopy(archived)
        missing_core["metrics"]["per_core"].pop()
        for name, other in (("cycle", changed_cycle), ("core", changed_core),
                            ("bytes", changed_bytes), ("core_count", missing_core)):
            with self.subTest(name=name):
                with self.assertRaises(ValueError):
                    fused.harness_equivalence(metrics, hashes, other)


class SynthesisReportTests(unittest.TestCase):
    def test_netlist_size_and_loop_findings_are_read_from_the_reports(self):
        from Part3_Verification.multicore import run_fused_synthesis as synthesis

        table = ("| Slice LUTs*             | 3284 |     0 |     53200 |  6.17 |\n"
                 "|   LUT as Logic          | 3284 |     0 |     53200 |  6.17 |\n"
                 "|   LUT as Memory         |    0 |     0 |     17400 |  0.00 |\n"
                 "| Slice Registers         | 2777 |     0 |    106400 |  2.61 |\n"
                 "|   Register as Flip Flop | 2777 |     0 |    106400 |  2.61 |\n"
                 "|   Register as Latch     |    0 |     0 |    106400 |  0.00 |\n"
                 "| Block RAM Tile |   17 |     0 |       140 | 12.14 |\n"
                 "| DSPs           |    0 |     0 |       220 |  0.00 |\n")
        totals = synthesis.parse_totals(table)
        self.assertEqual((totals["slice_luts"], totals["slice_registers"], totals["block_ram_tiles"],
                          totals["register_as_latch"]), (3284, 2777, 17, 0))
        for name, text in (("missing_total", table.replace("| DSPs ", "| Other")),
                           ("duplicate_total", table + "| DSPs           |    1 |     0 |       220 |  0.00 |\n")):
            with self.subTest(name=name):
                with self.assertRaises(ValueError):
                    synthesis.parse_totals(text)
        alert = "41 LUT cells form a combinatorial loop. One net in the loop is core_inst[32]."
        report = ("2. REPORT DETAILS\n-----------------\nLUTLP-1#1 Critical Warning\n"
                  "Combinatorial Loop Alert  \n" + alert + "\nRelated violations: <none>\n")
        self.assertEqual(synthesis.loop_alerts(report), [alert])
        self.assertEqual(synthesis.loop_alerts("2. REPORT DETAILS\n-----------------\n"), [])


if __name__ == "__main__":
    unittest.main()
