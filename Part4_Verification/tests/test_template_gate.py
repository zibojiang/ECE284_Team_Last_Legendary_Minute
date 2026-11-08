"""Current-interface acceptance gates: source integrity and simulator verdicts."""
import hashlib
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from Part4_Verification.scripts import run_template_tb as runner


class TemplateGateTests(unittest.TestCase):
    def setUp(self):
        scratch = runner.ROOT / "Part4_Verification/work/template-gate-tests"
        scratch.mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=scratch)
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def fixture(self):
        dest = self.root / "vectors"
        shutil.copytree(runner.DEFAULT_VECTORS, dest)
        return dest

    def test_current_three_sample_fixture_ties_back_to_part1(self):
        _, selected, audit = runner.preflight(runner.DEFAULT_VECTORS)
        self.assertEqual(len(selected), 3)
        self.assertEqual(len(audit["part1_crosscheck"]), 3)
        self.assertTrue(audit["complete_sample_selection"])

    def test_line_endings_only_are_accepted(self):
        path = self.root / "data.txt"
        lf = b"0101\n1110\n"
        for expected_bytes in (lf, lf.replace(b"\n", b"\r\n")):
            expected = hashlib.sha256(expected_bytes).hexdigest()
            for actual in (lf, lf.replace(b"\n", b"\r\n")):
                path.write_bytes(actual)
                self.assertEqual(runner.verify_digest(path, expected)["raw_sha256"], hashlib.sha256(actual).hexdigest())
            for actual in (b"1101\n1110\n", lf + b" ", b"\xef\xbb\xbf" + lf, lf.rstrip(b"\n")):
                path.write_bytes(actual)
                with self.assertRaisesRegex(ValueError, "SHA256"):
                    runner.verify_digest(path, expected)

    def test_incomplete_manifest_rejected(self):
        dest = self.fixture()
        path = dest / "manifest.json"
        manifest = json.loads(path.read_text())
        del manifest["samples"]["sample-00002"]
        path.write_text(json.dumps(manifest))
        with self.assertRaisesRegex(ValueError, "complete three-sample"):
            runner.preflight(dest)

    def test_duplicate_unknown_or_empty_selection_rejected(self):
        for selected in ([], ["sample-00000", "sample-00000"], ["sample-00003"]):
            with self.subTest(selected=selected), self.assertRaisesRegex(ValueError, "selection"):
                runner.preflight(runner.DEFAULT_VECTORS, selected)

    def test_changed_vector_rejected_even_if_manifest_digest_updated(self):
        dest = self.fixture()
        path = dest / "sample-00000/v2026/psum_acc.txt"
        raw = path.read_bytes()
        lines = raw.splitlines()
        lines[3] = lines[3][:-1] + (b"1" if lines[3][-1:] == b"0" else b"0")
        path.write_bytes(b"\n".join(lines) + b"\n")
        with self.assertRaisesRegex(ValueError, "SHA256"):
            runner.preflight(dest)
        manifest_path = dest / "manifest.json"
        manifest = json.loads(manifest_path.read_text())
        manifest["samples"]["sample-00000"]["files_sha256"]["v2026/psum_acc.txt"] = runner.sha256(path)
        manifest_path.write_text(json.dumps(manifest))
        with self.assertRaisesRegex(ValueError, "Part1-derived golden"):
            runner.preflight(dest)

    def test_additional_candidate_file_rejected(self):
        dest = self.fixture()
        shutil.copy2(dest / "sample-00000/v2026/input.txt", dest / "sample-00000/v2026/activation.txt")
        with self.assertRaisesRegex(ValueError, "Unexpected/missing"):
            runner.preflight(dest)

    def test_repeated_source_image_cannot_claim_another_sample(self):
        dest = self.fixture()
        manifest_path = dest / "manifest.json"
        manifest = json.loads(manifest_path.read_text())
        manifest["samples"]["sample-00001"] = dict(manifest["samples"]["sample-00000"], sample=1)
        manifest_path.write_text(json.dumps(manifest))
        for file in (dest / "sample-00000").rglob("*.txt"):
            shutil.copy2(file, dest / "sample-00001" / file.relative_to(dest / "sample-00000"))
        with self.assertRaisesRegex(ValueError, "sample identity"):
            runner.preflight(dest)

    def test_positive_requires_zero_exit_and_one_real_completion(self):
        good = "CORE_TB_PASS errors=0 checks=420\n"
        self.assertEqual(runner.classify(good, 0)["status"], "PASS")
        for text, code in ((good, 1), (good + good, 0), ("CORE_TB_PASS errors=0 checks=0\n", 0),
                           ("print CORE_TB_PASS errors=0 checks=420\n", 0), (good + "ERROR: tool failed\n", 0)):
            with self.subTest(text=text, code=code):
                self.assertEqual(runner.classify(text, code)["status"], "FAIL")

    def test_expected_negative_requires_functional_failure_not_tool_error(self):
        good = "CORE_TB_FAIL errors=3\n"
        self.assertTrue(runner.classify(good, 0)["expected_failure"])
        for text, code in ((good, 1), ("ERROR: cannot load snapshot\n", 0),
                           ("CORE_TB_FAIL errors=0\n", 0), ("CORE_TB_FAIL errors=1 reason=global_timeout\n", 0),
                           (good + "ERROR: simulator failed\n", 0), (good + "WATCHDOG\n", 0),
                           (good + "CORE_TB_PASS errors=0 checks=3\n", 0)):
            with self.subTest(text=text, code=code):
                self.assertFalse(runner.classify(text, code)["expected_failure"])

    def test_available_icarus_compile_failure_aborts(self):
        with patch.object(runner, "preflight", return_value=({}, ["sample-00000"], {})), \
                patch.object(runner, "rtl_sources", return_value=[]), \
                patch.object(runner, "tool", side_effect=lambda directory, name: name), \
                patch.object(runner.shutil, "which", side_effect=lambda name: name), \
                patch.object(runner, "run", side_effect=[(0, "version"), (0, ""), (0, ""), (1, "syntax error")]):
            with self.assertRaisesRegex(SystemExit, "iverilog rc=1"):
                runner.main(["--work-root", str(self.root / "work"), "--no-evidence"])


if __name__ == "__main__":
    unittest.main()
