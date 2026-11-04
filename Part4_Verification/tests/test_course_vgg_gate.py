"""Acceptance integrity: a valid RTL match cannot hide software recovery failure."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from Part4_Verification.scripts.verify_course_vgg import finish_verified_rtl, preflight


class CourseVGGGateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.manifest = {
            "schema": "course-vgg-vectors-v1", "software_strict_pass": True,
            "total_output_values": 24,
            "model_metadata": {"dataset": {"capture_indices": [0, 1, 2]}},
            "contract": {"hardware_core_parameter": {"ACT_UNSIGNED": 1},
                         "za": 0, "zw": 0, "bias": None, "padding_integer": 0},
            "samples": [],
        }
        for index in range(3):
            directory = self.root / f"sample-{index}"
            directory.mkdir()
            sample = {"index": index, "directory": directory.name,
                      "input_shape": [1, 8, 1, 1], "output_shape": [1, 8, 1, 1],
                      "weight_shape": [8, 8, 3, 3], "output_values": 8,
                      "software_error": {"shape_match": True, "shape": [1, 8, 1, 1],
                                         "max_absolute_error": 0.0, "mean_absolute_error": 0.0,
                                         "below_1e_5": True, "below_1e_3": True}, "files": {}}
            for name, records, bits in [("input.txt", 1, 32), ("weight.txt", 72, 32),
                                        ("raw_psum.txt", 1, 256), ("psum.txt", 1, 256)]:
                path = directory / name
                path.write_text(("0" * (bits//4) + "\n") * records, encoding="ascii")
                sample["files"][name] = {"records": records, "word_bits": bits,
                                         "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
            self.manifest["samples"].append(sample)

    def check(self):
        path = self.root / "manifest.json"
        path.write_text(json.dumps(self.manifest), encoding="utf-8")
        return preflight(path)

    def test_complete_numeric_success(self):
        accepted = self.check()
        summary = {}
        self.assertEqual(finish_verified_rtl(summary, accepted["software_strict_pass"]), 0)
        self.assertEqual((summary["rtl_status"], summary["status"]), ("PASS", "PASS"))

    def test_software_failure_preserves_rtl_diagnosis_but_fails_overall(self):
        # Exactly the threshold must fail the strictly-less-than acceptance.
        metrics = self.manifest["samples"][1]["software_error"]
        metrics.update(max_absolute_error=1e-5, mean_absolute_error=1e-6, below_1e_5=False)
        self.manifest["software_strict_pass"] = False
        accepted = self.check()
        summary = {}
        self.assertEqual(finish_verified_rtl(summary, accepted["software_strict_pass"]), 1)
        self.assertEqual((summary["rtl_status"], summary["status"]), ("PASS", "FAIL"))
        self.assertEqual(summary["failure"]["kind"], "software_numeric")

    def test_forged_top_level_pass_rejected(self):
        metrics = self.manifest["samples"][0]["software_error"]
        metrics.update(max_absolute_error=2e-5, below_1e_5=False)
        with self.assertRaisesRegex(ValueError, "overall software flag"):
            self.check()

    def test_per_sample_claims_cannot_override_maximum(self):
        metrics = self.manifest["samples"][0]["software_error"]
        for maximum in [2e-5, float("nan"), float("inf"), -1.0]:
            with self.subTest(maximum=maximum):
                metrics["max_absolute_error"] = maximum
                with self.assertRaises(ValueError):
                    self.check()

    def test_manifest_total_must_equal_all_samples(self):
        self.manifest["total_output_values"] = 16
        with self.assertRaisesRegex(ValueError, "total output count"):
            self.check()

    def test_selection_change_or_duplicate_rejected(self):
        for selection in [[0, 1, 3], [0, 1, 2, 2]]:
            with self.subTest(selection=selection):
                self.manifest["model_metadata"]["dataset"]["capture_indices"] = selection
                with self.assertRaisesRegex(ValueError, "capture selection"):
                    self.check()


if __name__ == "__main__":
    unittest.main()
