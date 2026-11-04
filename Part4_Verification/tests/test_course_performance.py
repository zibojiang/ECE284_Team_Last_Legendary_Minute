"""Counter acceptance tests with a hand-calculable 1x1 protocol fixture.

The fixture is not simulator output and does not certify RTL. It exercises the
independent accounting parser; the runner separately checks real event traces.
"""

import csv
from pathlib import Path
import tempfile
import unittest

from Part4_Verification.model.course_integer import read_hex_words, unpack_lanes
from Part4_Verification.model.course_performance import analyze_performance, write_synthetic_case


FIELDS = "cycle,state,operation,cmd_valid,cmd_ready,l1_en,l1_we,l1_addr,psum_en,psum_we,psum_addr,array_start,array_busy,exec_cycle,array_out_valid,fifo_push,fifo_pop,fifo_count,active_macs".split(",")


def write_one_pixel_fixture(directory, *, optimized=False):
    """One output pixel: nine launches, or just the nonpadding center launch."""
    rows, trace = [], []
    cycle, previous_op, fifo_count = 5, 0, 0

    def event(state=0, operation=None, **values):
        nonlocal cycle, fifo_count
        row = dict.fromkeys(FIELDS, 0)
        row.update(cycle=cycle, state=state,
                   operation=previous_op if operation is None else operation,
                   cmd_ready=int(state == 0), fifo_count=fifo_count)
        row.update(values)
        rows.append(row)
        fifo_count += row["fifo_push"] - row["fifo_pop"]
        cycle += 1

    def issue(op, address=0, aux=0, phase=0):
        nonlocal previous_op
        first = cycle
        event(cmd_valid=1)
        event(1, op)
        phases = {1: [2], 3: [5, 6], 4: [7] * 8, 5: [8, 9],
                  6: [10] + [11] * 17, 7: [12],
                  8: [13, 14, 15, 16, 17], 9: [13, 14, 17],
                  10: [18, 19], 11: [20]}
        for index, state in enumerate(phases[op]):
            values = dict(l1_addr=address, psum_addr=address)
            if state in (2, 5, 8):
                values.update(l1_en=1, l1_we=int(state == 2))
            if state in (12, 13, 15, 17, 18, 20):
                values.update(psum_en=1, psum_we=int(state in (12, 17, 20)))
                if state == 15 or (state == 17 and op == 8):
                    values["psum_addr"] = aux
            if op == 6:
                if index == 0:
                    values["array_start"] = 1
                elif index <= 16:
                    step = index - 1
                    values.update(array_busy=1, exec_cycle=step,
                                  active_macs=max(0, min(step + 1, 15 - step, 8)))
                else:
                    values.update(array_out_valid=1, fifo_push=1, exec_cycle=16)
            if state == 12:
                values["fifo_pop"] = 1
            event(state, op, **values)
        trace.append([len(trace) + 1, op, address, aux, phase, first, cycle - 1])
        previous_op = op
        event()

    event()
    for address in range(72):
        issue(1, address, phase=1)
    issue(1, 72, phase=1)
    issue(1, 254, phase=1)
    issue(11)
    for kernel in range(9):
        for lane in range(8):
            issue(3, 8 * kernel + lane, phase=2)
        issue(4, phase=3)
        if optimized and kernel != 4:
            continue
        issue(5, 72 if kernel == 4 else 254, phase=4)
        issue(6, phase=5)
        issue(7, 255, phase=6)
        issue(8, 255, 0, phase=7)
    issue(10, phase=9)
    issue(9, phase=8)
    issue(10, phase=9)
    trace_path, event_path = Path(directory) / "commands.txt", Path(directory) / "events.csv"
    trace_path.write_text("".join(" ".join(map(str, row)) + "\n" for row in trace), encoding="ascii")
    with event_path.open("w", newline="", encoding="ascii") as stream:
        writer = csv.DictWriter(stream, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    return trace_path, event_path, rows


def replace_events(path, rows):
    with Path(path).open("w", newline="", encoding="ascii") as stream:
        writer = csv.DictWriter(stream, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)


class CoursePerformanceTests(unittest.TestCase):
    def test_one_pixel_baseline_hand_calculation(self):
        with tempfile.TemporaryDirectory() as directory:
            trace, events, _ = write_one_pixel_fixture(directory)
            result = analyze_performance(trace, events, 1, 1)
        # 195 commands; 922 occupied cycles and one idle gap between commands.
        self.assertEqual(result["commands"], 195)
        self.assertEqual(result["total_cycles"], 1116)
        self.assertEqual(result["command_occupancy_cycles"], 922)
        self.assertEqual(result["intercommand_gap_cycles"], 194)
        self.assertEqual(result["compute_window"]["cycles"], 815)
        self.assertEqual(sum(result["state_cycles"].values()), 1116)
        self.assertEqual(result["array"]["launches"], 9)
        self.assertEqual(result["array"]["busy_cycles"], 144)
        self.assertEqual(result["array"]["injection_segment_cycles"], 72)
        self.assertEqual(result["array"]["drain_segment_cycles"], 72)
        self.assertEqual(result["macs"]["observed_pe_mac_enables"], 576)
        self.assertEqual(result["macs"]["nonpadding_geometric"], 64)
        self.assertEqual(result["fifo"]["maximum_observed_occupancy"], 1)
        memory = result["memory"]
        self.assertEqual((memory["l1_read_words"], memory["l1_write_words"]), (81, 74))
        self.assertEqual((memory["psum_read_words"], memory["psum_write_words"]), (21, 20))
        self.assertEqual((memory["l1_read_bytes"], memory["psum_write_bytes"]), (324, 640))
        self.assertIsNone(result["frequency_hz"])
        self.assertIsNone(result["power_watts"])

    def test_one_pixel_padding_skip_same_dense_work_different_execution(self):
        with tempfile.TemporaryDirectory() as directory:
            trace, events, _ = write_one_pixel_fixture(directory, optimized=True)
            result = analyze_performance(trace, events, 1, 1, variant="optimized_candidate")
            with self.assertRaisesRegex(ValueError, "command counts"):
                analyze_performance(trace, events, 1, 1)
        self.assertEqual(result["commands"], 163)
        self.assertEqual(result["total_cycles"], 812)
        self.assertEqual(result["command_occupancy_cycles"], 650)
        self.assertEqual(result["intercommand_gap_cycles"], 162)
        self.assertEqual(result["array"]["launches"], 1)
        self.assertEqual(result["array"]["busy_cycles"], 16)
        self.assertEqual(result["macs"]["nominal_dense_including_padding"], 576)
        self.assertEqual(result["macs"]["observed_pe_mac_enables"], 64)
        self.assertEqual(result["macs"]["nonpadding_geometric"], 64)
        memory = result["memory"]
        self.assertEqual((memory["l1_read_words"], memory["l1_write_words"]), (73, 74))
        self.assertEqual((memory["psum_read_words"], memory["psum_write_words"]), (5, 4))

    def test_missing_and_duplicated_event_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            trace, events, rows = write_one_pixel_fixture(directory)
            for corrupted in (rows[:20] + rows[21:], rows[:20] + rows[19:]):
                with self.subTest(length=len(corrupted)):
                    replace_events(events, corrupted)
                    with self.assertRaisesRegex(ValueError, "event cycle"):
                        analyze_performance(trace, events, 1, 1)

    def test_truncated_window_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            trace, events, rows = write_one_pixel_fixture(directory)
            replace_events(events, rows[:-2])  # omit final read completion
            with self.assertRaisesRegex(ValueError, "cover full window"):
                analyze_performance(trace, events, 1, 1)

    def test_nonbinary_control_and_unknown_mac_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            trace, events, rows = write_one_pixel_fixture(directory)
            rows[3]["l1_en"] = 2
            replace_events(events, rows)
            with self.assertRaisesRegex(ValueError, "nonbinary"):
                analyze_performance(trace, events, 1, 1)
            rows[3]["l1_en"] = 1
            rows[3]["active_macs"] = "x"
            replace_events(events, rows)
            with self.assertRaisesRegex(ValueError, "unknown event"):
                analyze_performance(trace, events, 1, 1)

    def test_mac_counter_corruption_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            trace, events, rows = write_one_pixel_fixture(directory)
            next(row for row in rows if row["active_macs"])["active_macs"] = 0
            replace_events(events, rows)
            with self.assertRaisesRegex(ValueError, "MAC"):
                analyze_performance(trace, events, 1, 1)

    def test_reserved_l1_address_cannot_masquerade_as_activation(self):
        with tempfile.TemporaryDirectory() as directory:
            trace, events, rows = write_one_pixel_fixture(directory)
            next(row for row in rows if row["l1_en"] and not row["l1_we"]
                 and row["l1_addr"] == 72)["l1_addr"] = 255
            replace_events(events, rows)
            with self.assertRaises(ValueError):
                analyze_performance(trace, events, 1, 1)

    def test_bus_event_cannot_use_wrong_command_operation(self):
        with tempfile.TemporaryDirectory() as directory:
            trace, events, rows = write_one_pixel_fixture(directory)
            # State 5 is a weight read in the middle of an opcode 3 command.
            # Only changing the label preserves every aggregate memory count.
            next(row for row in rows if row["state"] == 5)["operation"] = 5
            replace_events(events, rows)
            with self.assertRaises(ValueError):
                analyze_performance(trace, events, 1, 1)

    def test_accumulator_address_must_match_command(self):
        with tempfile.TemporaryDirectory() as directory:
            trace, events, rows = write_one_pixel_fixture(directory)
            next(row for row in rows if row["state"] == 15)["psum_addr"] = 181
            replace_events(events, rows)
            with self.assertRaises(ValueError):
                analyze_performance(trace, events, 1, 1)

    def test_sram_read_must_belong_to_correct_state(self):
        with tempfile.TemporaryDirectory() as directory:
            trace, events, rows = write_one_pixel_fixture(directory)
            next(row for row in rows if row["state"] == 5)["state"] = 8
            replace_events(events, rows)
            with self.assertRaises(ValueError):
                analyze_performance(trace, events, 1, 1)

    def test_fifo_occupancy_corruption_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            trace, events, rows = write_one_pixel_fixture(directory)
            next(row for row in rows if row["fifo_count"] == 1)["fifo_count"] = 2
            replace_events(events, rows)
            with self.assertRaisesRegex(ValueError, "FIFO"):
                analyze_performance(trace, events, 1, 1)

    def test_overlapping_command_trace_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            trace, events, _ = write_one_pixel_fixture(directory)
            lines = trace.read_text().splitlines()
            fields = lines[1].split()
            fields[5] = lines[0].split()[6]
            lines[1] = " ".join(fields)
            trace.write_text("\n".join(lines) + "\n", encoding="ascii")
            with self.assertRaisesRegex(ValueError, "overlapping"):
                analyze_performance(trace, events, 1, 1)

    def test_tiny_vectors_have_manual_numeric_answer(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "tiny"
            sample = write_synthetic_case(output, 1, 1)
            self.assertEqual(sample["input_shape"], [1, 8, 1, 1])
            self.assertIn("synthetic", sample["source"])
            raw = read_hex_words(output / "raw_psum.txt", word_bits=256, count=1)
            relu = read_hex_words(output / "psum.txt", word_bits=256, count=1)
            self.assertEqual(unpack_lanes(raw[0], 32, signed=True), [-144, -108, -72, -36, 0, 36, 72, 108])
            self.assertEqual(unpack_lanes(relu[0], 32, signed=True), [0, 0, 0, 0, 0, 36, 72, 108])


if __name__ == "__main__":
    unittest.main()

