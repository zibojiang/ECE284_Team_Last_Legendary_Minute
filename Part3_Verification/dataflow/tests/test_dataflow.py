"""Hand-computable layout checks and rejection of corrupted comparison evidence."""

import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from Part3_Verification.dataflow import run_compare, vectors
from Part3_Verification.model.course_integer import direct_conv2d


def word32(lanes):
    """Encode signed output lanes without using the fixture packer."""
    return int.from_bytes(b"".join(value.to_bytes(4, "little", signed=True)
                                   for value in lanes), "little")


def empty_tensors(channels=8):
    activation = [[[0 for _ in range(4)] for _ in range(4)] for _ in range(8)]
    weights = [[[[0 for _ in range(3)] for _ in range(3)]
                for _ in range(8)] for _ in range(channels)]
    return activation, weights


def center_case():
    activation, weights = empty_tensors()
    activation[5] = [list(range(start, start + 4)) for start in range(0, 16, 4)]
    coefficients = [-8, -7, -1, 0, 1, 2, 6, 7]
    for channel, coefficient in enumerate(coefficients):
        weights[channel][5][1][1] = coefficient
    raw = [word32([pixel * coefficient for coefficient in coefficients])
           for pixel in range(16)]
    return activation, weights, raw


# Frozen from work/dataflow-smoke/smoke-a/runs/cout8_seed7_<variant>/simulation.log.
# These are real RTL counters, independent of the parser's expected_counts().
SMOKE_LOGS = {
    "ws": """DATAFLOW_RESULT variant=ws tiles=1 cycles=1229 xmem_writes=108 xmem_reads=216 input_writes=36 weight_writes=72 pmem_reads=176 pmem_writes=176 l0_pushes=216 ififo_pushes=0 weight_loads=72 executes=144 shifts=0 ofifo_pops=144 acc_commands=144 relu_commands=16 raw_lanes=128 relu_lanes=128 array_busy_cycles=486 idle_cycles=1
DATAFLOW_PHASE name=input_load cycles=36
DATAFLOW_PHASE name=weight_load cycles=72
DATAFLOW_PHASE name=weight_prepare cycles=153
DATAFLOW_PHASE name=activation_prepare cycles=153
DATAFLOW_PHASE name=execute cycles=144
DATAFLOW_PHASE name=drain cycles=270
DATAFLOW_PHASE name=partial_writeback cycles=144
DATAFLOW_PHASE name=sfu cycles=192
DATAFLOW_PHASE name=relu cycles=48
DATAFLOW_PHASE name=output_readback cycles=16
DATAFLOW_PHASE name=lifecycle cycles=1
PASS dataflow_perf_tb
""",
    "os_inplace": """DATAFLOW_RESULT variant=os_inplace tiles=1 cycles=811 xmem_writes=216 xmem_reads=288 input_writes=144 weight_writes=72 pmem_reads=32 pmem_writes=32 l0_pushes=144 ififo_pushes=144 weight_loads=0 executes=144 shifts=16 ofifo_pops=16 acc_commands=0 relu_commands=16 raw_lanes=128 relu_lanes=128 array_busy_cycles=414 idle_cycles=1
DATAFLOW_PHASE name=input_load cycles=144
DATAFLOW_PHASE name=weight_load cycles=72
DATAFLOW_PHASE name=weight_prepare cycles=162
DATAFLOW_PHASE name=activation_prepare cycles=162
DATAFLOW_PHASE name=execute cycles=144
DATAFLOW_PHASE name=drain cycles=46
DATAFLOW_PHASE name=partial_writeback cycles=16
DATAFLOW_PHASE name=sfu cycles=0
DATAFLOW_PHASE name=relu cycles=48
DATAFLOW_PHASE name=output_readback cycles=16
DATAFLOW_PHASE name=lifecycle cycles=1
PASS dataflow_perf_tb
""",
    "os_tapwise": """DATAFLOW_RESULT variant=os_tapwise tiles=1 cycles=1499 xmem_writes=216 xmem_reads=288 input_writes=144 weight_writes=72 pmem_reads=176 pmem_writes=176 l0_pushes=144 ififo_pushes=144 weight_loads=0 executes=144 shifts=144 ofifo_pops=144 acc_commands=144 relu_commands=16 raw_lanes=128 relu_lanes=128 array_busy_cycles=414 idle_cycles=1
DATAFLOW_PHASE name=input_load cycles=144
DATAFLOW_PHASE name=weight_load cycles=72
DATAFLOW_PHASE name=weight_prepare cycles=162
DATAFLOW_PHASE name=activation_prepare cycles=162
DATAFLOW_PHASE name=execute cycles=144
DATAFLOW_PHASE name=drain cycles=414
DATAFLOW_PHASE name=partial_writeback cycles=144
DATAFLOW_PHASE name=sfu cycles=192
DATAFLOW_PHASE name=relu cycles=48
DATAFLOW_PHASE name=output_readback cycles=16
DATAFLOW_PHASE name=lifecycle cycles=1
PASS dataflow_perf_tb
""",
}


def edit_total(log, field, value=None):
    """Change or remove one total field while preserving the other evidence."""
    lines = log.splitlines()
    tokens = [token for token in lines[0].split() if not token.startswith(field + "=")]
    if value is not None:
        tokens.append(f"{field}={value}")
    lines[0] = " ".join(tokens)
    return "\n".join(lines) + "\n"


class OutputStationaryLayoutTests(unittest.TestCase):
    def test_center_tap_pixel_lanes_and_signed_weight_extrema(self):
        activation, weights, raw = center_case()
        inputs, packed_weights = vectors.os_layout(activation, weights)
        self.assertEqual(len(inputs), 144)
        self.assertEqual(inputs[37], 0x76543210)
        self.assertEqual(inputs[109], 0xFEDCBA98)
        expected_weights = [0] * 72
        expected_weights[37] = 0x76210F98
        self.assertEqual(packed_weights, expected_weights)
        vectors.check_os_layout(inputs, packed_weights, raw, 1)

    def test_opposite_corner_impulses_with_asymmetric_kernel(self):
        activation, weights = empty_tensors()
        activation[3][0][0] = 15
        activation[3][3][3] = 9
        for channel in range(8):
            weights[channel][3] = [[1, 2, 3], [4, 5, 6], [7, -8, -7]]
        inputs, packed_weights = vectors.os_layout(activation, weights)
        expected_inputs = [0] * 144
        # Only these eight pixel/tap combinations can see either impulse.
        for address, value in {3: 0x00F00000, 11: 0x000F0000,
                               27: 0x000000F0, 35: 0x0000000F,
                               107: 0x90000000, 115: 0x09000000,
                               131: 0x00009000, 139: 0x00000900}.items():
            expected_inputs[address] = value
        expected_weights = [0] * 72
        for address, value in {3: 0x11111111, 11: 0x22222222,
                               19: 0x33333333, 27: 0x44444444,
                               35: 0x55555555, 43: 0x66666666,
                               51: 0x77777777, 59: 0x88888888,
                               67: 0x99999999}.items():
            expected_weights[address] = value
        self.assertEqual(inputs, expected_inputs)
        self.assertEqual(packed_weights, expected_weights)
        expected_pixels = [75, 60, 0, 0, 30, 15, 0, 0,
                           0, 0, -63, -72, 0, 0, 54, 45]
        vectors.check_os_layout(inputs, packed_weights,
                                [word32([value] * 8) for value in expected_pixels], 1)

    def test_output_channel_tiles_are_distinct_and_ordered(self):
        activation, weights = empty_tensors(16)
        activation[0] = [[3] * 4 for _ in range(4)]
        for channel in range(16):
            weights[channel][0][1][1] = 1 if channel < 8 else -2
        inputs, packed_weights = vectors.os_layout(activation, weights)
        expected_weights = [0] * 144
        expected_weights[32] = 0x11111111
        expected_weights[104] = 0xEEEEEEEE
        self.assertEqual(packed_weights, expected_weights)
        raw = [word32([3] * 8)] * 16 + [word32([-6] * 8)] * 16
        vectors.check_os_layout(inputs, packed_weights, raw, 2)
        for bad_weights, bad_raw in (
                (packed_weights[72:] + packed_weights[:72], raw),
                (packed_weights, raw[16:] + raw[:16])):
            with self.subTest(kind="weight" if bad_weights != packed_weights else "raw"):
                with self.assertRaisesRegex(ValueError, "disagrees"):
                    vectors.check_os_layout(inputs, bad_weights, bad_raw, 2)

    def test_changed_input_weight_and_output_are_rejected(self):
        activation, weights, raw = center_case()
        inputs, packed_weights = vectors.os_layout(activation, weights)
        for kind in ("input", "weight", "raw", "pixel_tile_order", "weight_lane_order"):
            bad_inputs, bad_weights, bad_raw = inputs.copy(), packed_weights.copy(), raw.copy()
            if kind == "input":
                bad_inputs[37] ^= 1
            elif kind == "weight":
                bad_weights[37] ^= 1
            elif kind == "raw":
                bad_raw[0] ^= 1
            elif kind == "pixel_tile_order":
                bad_inputs = inputs[72:] + inputs[:72]
            else:
                bad_weights[37] = 0x89F01267
            with self.subTest(kind=kind):
                with self.assertRaisesRegex(ValueError, "disagrees"):
                    vectors.check_os_layout(bad_inputs, bad_weights, bad_raw, 1)

    def test_wrong_image_lengths_are_rejected(self):
        activation, weights, raw = center_case()
        inputs, packed_weights = vectors.os_layout(activation, weights)
        for kind, images in (
                ("input_short", (inputs[:-1], packed_weights, raw)),
                ("input_long", (inputs + [0], packed_weights, raw)),
                ("weight_short", (inputs, packed_weights[:-1], raw)),
                ("weight_long", (inputs, packed_weights + [0], raw)),
                ("output_short", (inputs, packed_weights, raw[:-1])),
                ("output_long", (inputs, packed_weights, raw + [0]))):
            with self.subTest(kind=kind):
                with self.assertRaisesRegex(ValueError, "dimensions"):
                    vectors.check_os_layout(*images, 1)

    def test_generated_fixture_matches_independent_convolution_and_file_hashes(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary) / "fixture"
            manifest = vectors.generate(directory, 16, 284)
            tensors = json.loads((directory / "tensors.json").read_text(encoding="utf-8"))
            expected = direct_conv2d(tensors["activation_nchw_without_batch"],
                                     tensors["weight_oihw"], padding=1)
            self.assertEqual(tensors["raw_chw"], expected)
            raw = [int(line, 16) for line in (directory / "raw.hex").read_text().splitlines()]
            expected_raw = [word32([expected[channel][y][x]
                                    for channel in range(first, first + 8)])
                            for first in (0, 8) for y in range(4) for x in range(4)]
            self.assertEqual(raw, expected_raw)
            self.assertEqual(manifest["input_words_per_tile"], {"ws": 36, "os": 144})
            self.assertEqual(manifest["weight_words_per_tile"], 72)
            self.assertEqual(manifest["dense_convolution_macs"], 18432)
            self.assertEqual(manifest["nonpadding_convolution_macs"], 12800)
            self.assertEqual(manifest["issued_array_macs"], 18432)
            self.assertTrue(manifest["os_layout_crosscheck"])
            for filename, entry in manifest["files"].items():
                with self.subTest(file=filename):
                    contents = (directory / filename).read_bytes()
                    self.assertEqual(entry["sha256"], hashlib.sha256(contents).hexdigest())
                    if "words" in entry:
                        self.assertEqual(entry["words"], len(contents.splitlines()))
            canonical = json.loads((directory / "fixture.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["canonical_fixture_sha256"], canonical["fixture_sha256"])


class DataflowMetricTests(unittest.TestCase):
    def test_real_smoke_counters_and_reordered_phases_are_accepted(self):
        for variant, cycles in (("ws", 1229), ("os_inplace", 811), ("os_tapwise", 1499)):
            with self.subTest(variant=variant):
                log = SMOKE_LOGS[variant]
                result = run_compare.parse_metrics(log, variant, 1)
                self.assertEqual(result["totals"]["cycles"], cycles)
                self.assertEqual(result["totals"]["executes"], 144)
                self.assertEqual(result["totals"]["raw_lanes"], 128)
                self.assertEqual(result["totals"]["relu_lanes"], 128)
                self.assertEqual(sum(phase["cycles"] for phase in result["phases"]), cycles)
                lines = log.splitlines()
                reordered = "\n".join([lines[0], *reversed(lines[1:-1]), lines[-1]])
                self.assertEqual(run_compare.parse_metrics(reordered, variant, 1), result)

    def test_every_missing_total_field_and_missing_phase_field_are_rejected(self):
        for variant, log in SMOKE_LOGS.items():
            for token in log.splitlines()[0].split()[1:]:
                field = token.split("=", 1)[0]
                with self.subTest(variant=variant, missing=field):
                    with self.assertRaises(ValueError):
                        run_compare.parse_metrics(edit_total(log, field), variant, 1)
            for bad_phase in ("DATAFLOW_PHASE cycles=1", "DATAFLOW_PHASE name=lifecycle"):
                with self.subTest(variant=variant, phase=bad_phase):
                    with self.assertRaises(ValueError):
                        run_compare.parse_metrics(log.replace(
                            "DATAFLOW_PHASE name=lifecycle cycles=1", bad_phase), variant, 1)

    def test_missing_duplicate_unknown_and_malformed_records_are_rejected(self):
        log = SMOKE_LOGS["ws"]
        total, phase = log.splitlines()[:2]
        cases = {
            "missing_total": log.replace(total + "\n", ""),
            "missing_phase": log.replace(phase + "\n", ""),
            "duplicate_total": log + total + "\n",
            "duplicate_phase": log + phase + "\n",
            "duplicate_total_field": log.replace(total, total + " executes=144"),
            "duplicate_phase_field": log.replace(phase, phase + " cycles=36"),
            "unknown_phase": log.replace("name=lifecycle", "name=unknown"),
            "extra_phase": log + "DATAFLOW_PHASE name=extra cycles=0\n",
            "extra_phase_field": log.replace(phase, phase + " unexpected=0"),
            "malformed_total": log.replace(total, total + " broken"),
            "malformed_phase": log.replace(phase, phase + " broken"),
            "nonnumeric_total": edit_total(log, "executes", "x"),
            "nonnumeric_phase": log.replace("name=lifecycle cycles=1", "name=lifecycle cycles=x"),
        }
        for label, corrupted in cases.items():
            with self.subTest(label=label):
                with self.assertRaises(ValueError):
                    run_compare.parse_metrics(corrupted, "ws", 1)

    def test_wrong_work_counters_and_tile_counts_are_rejected(self):
        for variant, log in SMOKE_LOGS.items():
            for token in log.splitlines()[0].split()[1:]:
                field, value = token.split("=", 1)
                if field in {"variant", "cycles", "array_busy_cycles", "idle_cycles"}:
                    continue
                with self.subTest(variant=variant, field=field):
                    with self.assertRaises(ValueError):
                        run_compare.parse_metrics(edit_total(log, field, int(value) + 1), variant, 1)
            with self.subTest(variant=variant, expected_tiles=2):
                with self.assertRaises(ValueError):
                    run_compare.parse_metrics(log, variant, 2)

    def test_phase_conservation_negative_and_excess_activity_are_rejected(self):
        log = SMOKE_LOGS["ws"]
        cases = {
            "total_cycles": edit_total(log, "cycles", 1228),
            "phase_cycles": log.replace("name=lifecycle cycles=1", "name=lifecycle cycles=2"),
            "negative_total": edit_total(log, "idle_cycles", -1),
            "negative_phase": log.replace("name=lifecycle cycles=1", "name=lifecycle cycles=-1"),
            "excess_busy": edit_total(log, "array_busy_cycles", 1230),
            "excess_idle": edit_total(log, "idle_cycles", 1230),
        }
        for label, corrupted in cases.items():
            with self.subTest(label=label):
                with self.assertRaises(ValueError):
                    run_compare.parse_metrics(corrupted, "ws", 1)

    def test_single_port_capacity_is_checked_after_cycle_conservation(self):
        log = edit_total(SMOKE_LOGS["ws"], "cycles", 100)
        log = edit_total(edit_total(log, "array_busy_cycles", 0), "idle_cycles", 0)
        lines = log.splitlines()
        for index, line in enumerate(lines):
            if line.startswith("DATAFLOW_PHASE "):
                lines[index] = line.rsplit("=", 1)[0] + ("=100" if "name=input_load " in line else "=0")
        with self.assertRaisesRegex(ValueError, "single-port capacity"):
            run_compare.parse_metrics("\n".join(lines), "ws", 1)

    def test_absent_duplicated_or_fake_pass_and_explicit_failure_are_rejected(self):
        log = SMOKE_LOGS["ws"]
        marker = "PASS dataflow_perf_tb"
        cases = {
            "absent": log.replace(marker, ""),
            "duplicate": log + marker + "\n",
            "wrong_testbench": log.replace(marker, "PASS another_tb"),
            "prefix": log.replace(marker, "NOT_" + marker),
            "suffix": log.replace(marker, marker + "_fake"),
            "pass_only": marker + "\n",
            "failure_also_present": log + "FAIL incorrect_readback\n",
        }
        for label, corrupted in cases.items():
            with self.subTest(label=label):
                with self.assertRaises(ValueError):
                    run_compare.parse_metrics(corrupted, "ws", 1)

    def test_unknown_or_mismatched_variant_and_invalid_tile_count_are_rejected(self):
        log = SMOKE_LOGS["ws"]
        for variant, tiles, evidence in (
                ("unknown", 1, log),
                ("unknown", 1, edit_total(log, "variant", "unknown")),
                ("os_inplace", 1, log),
                ("ws", 0, log),
                ("ws", -1, log)):
            with self.subTest(variant=variant, tiles=tiles):
                with self.assertRaises(ValueError):
                    run_compare.parse_metrics(evidence, variant, tiles)


if __name__ == "__main__":
    unittest.main()
