"""Independent numerical checks and corrupted-evidence rejection tests."""

import json
from pathlib import Path
import tempfile
import unittest

from Part3_Verification.model.course_integer import direct_conv2d, pack_lanes
from Part3_Verification.multicore import run_perf as perf


class PerformanceEvidenceTests(unittest.TestCase):
    def test_analytic_padding_and_negative_extrema(self):
        activation = [[[15] * 4 for _ in range(4)] for _ in range(8)]
        weights = [[[[-7] * 3 for _ in range(3)] for _ in range(8)]]
        expected = [[-3360, -5040, -5040, -3360],
                    [-5040, -7560, -7560, -5040],
                    [-5040, -7560, -7560, -5040],
                    [-3360, -5040, -5040, -3360]]
        self.assertEqual(perf.direct_convolution(activation, weights), [expected])

    def test_generated_outputs_match_existing_independent_oracle(self):
        with tempfile.TemporaryDirectory() as temporary:
            for channels, seed in ((32, 7), (64, 23)):
                directory = Path(temporary) / str(channels)
                fixture = perf.generate_fixture(directory, channels, seed)
                tensors = json.loads((directory / "tensors.json").read_text())
                expected = direct_conv2d(tensors["activation_nchw_without_batch"],
                                         tensors["weight_oihw"], padding=1)
                self.assertEqual(tensors["raw_chw"], expected)
                for stage in ("raw", "relu"):
                    words = []
                    for first in range(0, channels, 8):
                        for y in range(4):
                            for x in range(4):
                                lanes = [expected[c][y][x] for c in range(first, first + 8)]
                                if stage == "relu":
                                    lanes = [max(0, value) for value in lanes]
                                words.append(pack_lanes(lanes, 32))
                    actual = [int(line, 16) for line in (directory / f"{stage}.hex").read_text().splitlines()]
                    self.assertEqual(actual, words)
                self.assertEqual(fixture["dense_convolution_macs"], channels * 16 * 72)

    def test_fixture_identity_and_changed_input_detection(self):
        with tempfile.TemporaryDirectory() as temporary:
            a, b = Path(temporary) / "a", Path(temporary) / "b"
            first = perf.generate_fixture(a, 32, 284)
            second = perf.generate_fixture(b, 32, 284)
            self.assertEqual(first["fixture_sha256"], second["fixture_sha256"])
            perf.verify_fixture(a, first)
            words = (a / "input.hex").read_text().splitlines()
            words[7] = f"{int(words[7], 16) ^ 1:08x}"
            (a / "input.hex").write_text("\n".join(words) + "\n", encoding="ascii")
            with self.assertRaisesRegex(ValueError, "Fixture changed"):
                perf.verify_fixture(a, first)

    def test_tag_reordering_and_bad_readbacks(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary) / "fixture"
            perf.generate_fixture(directory, 32, 7)
            golden = directory / "raw.hex"
            words = golden.read_text().splitlines()
            rows = [f"{i // 16 + 1} {i % 16} {word}" for i, word in enumerate(words)]
            readback = Path(temporary) / "readback.txt"

            def save(lines):
                readback.write_text("\n".join(lines) + "\n", encoding="ascii")

            save(list(reversed(rows)))
            result = perf.check_readback(readback, golden, 4)
            self.assertEqual(result["lanes"], 512)
            self.assertTrue(result["byte_identical_after_tag_reordering"])
            wrong = rows.copy()
            wrong[0] = f"1 0 {int(words[0], 16) ^ 1:064x}"
            unknown = rows.copy()
            unknown[0] = "1 0 " + "x" * 64
            bad_tag = rows.copy()
            bad_tag[0] = "0 0 " + words[0]
            for label, bad in (("missing", rows[:-1]), ("duplicate", rows + rows[:1]),
                               ("numeric", wrong), ("unknown", unknown), ("tag", bad_tag)):
                with self.subTest(label=label):
                    save(bad)
                    with self.assertRaises(ValueError):
                        perf.check_readback(readback, golden, 4)


if __name__ == "__main__":
    unittest.main()
