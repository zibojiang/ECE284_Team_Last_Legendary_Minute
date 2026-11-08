"""Source identity boundaries and requirements-path resolution (no EDA/training)."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from Part2_RTL.run_checks import (
    PART, HW7_LF_SHA256, HW7_SOURCE_RECORD, VerificationFailure,
    resolve_requirements, verify_hw7_source, sha,
)


class SourceInputsTest(unittest.TestCase):
    def setUp(self):
        scratch = PART / "work/source-input-tests"
        scratch.mkdir(parents=True, exist_ok=True)
        self.tmp = tempfile.TemporaryDirectory(dir=scratch)
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.source = self.root / "sram.v"
        self.lf = (PART / "rtl/sram_32b_w2048.v").read_bytes().replace(b"\r\n", b"\n")

    def test_lf_and_crlf_accept_same_content_but_keep_distinct_raw_hashes(self):
        results = []
        for payload in (self.lf, self.lf.replace(b"\n", b"\r\n")):
            self.source.write_bytes(payload)
            r = verify_hw7_source(self.source)
            self.assertEqual(r["actual_canonical_lf_sha256"], HW7_LF_SHA256)
            self.assertEqual(r["actual_raw_sha256"], hashlib.sha256(payload).hexdigest())
            self.assertEqual(sha(self.source), r["actual_raw_sha256"])
            self.assertEqual(self.source.read_bytes(), payload)
            results.append(r)
        self.assertNotEqual(results[0]["actual_raw_sha256"], results[1]["actual_raw_sha256"])

    def test_mixed_lf_crlf_is_only_line_ending_change(self):
        self.source.write_bytes(self.lf.replace(b"\n", b"\r\n", 3))
        self.assertEqual(verify_hw7_source(self.source)["crlf_pairs"], 3)

    def test_real_logic_change_is_rejected(self):
        self.assertIn(b"memory[A] <= D;", self.lf)
        self.source.write_bytes(self.lf.replace(b"memory[A] <= D;", b"memory[A] <= 32'b0;"))
        with self.assertRaisesRegex(VerificationFailure, "verified 2026 WK7 content"):
            verify_hw7_source(self.source)

    def test_normalization_does_not_hide_other_byte_changes(self):
        for payload in (b"\xef\xbb\xbf" + self.lf, self.lf.replace(b"\n", b"\r"),
                        self.lf + b" ", self.lf.rstrip(b"\n"),
                        self.lf.replace(b"parameter num = 2048", b"parameter num = 1024")):
            with self.subTest(payload_sha=hashlib.sha256(payload).hexdigest()):
                self.source.write_bytes(payload)
                with self.assertRaises(VerificationFailure):
                    verify_hw7_source(self.source)

    def test_provenance_digest_cannot_replace_the_pinned_source(self):
        record = json.loads(HW7_SOURCE_RECORD.read_text())
        record["reference"]["canonical_lf_sha256"] = "0" * 64
        path = self.root / "record.json"
        path.write_text(json.dumps(record))
        self.source.write_bytes(self.lf)
        with self.assertRaisesRegex(VerificationFailure, "provenance record"):
            verify_hw7_source(self.source, path)

    def test_current_requirements_filename(self):
        path = self.root / "ECE 284 Final Project Requirements.docx"
        path.touch()
        self.assertEqual(resolve_requirements(self.root), path)

    def test_legacy_requirements_filename(self):
        path = self.root / "ECE 284 Final Project要求.docx"
        path.touch()
        self.assertEqual(resolve_requirements(self.root), path)

    def test_ambiguous_documents_require_explicit_selection(self):
        first = self.root / "ECE 284 Final Project Requirements.docx"
        first.touch()
        (self.root / "ECE 284 Final Project要求.docx").touch()
        with self.assertRaises(VerificationFailure):
            resolve_requirements(self.root)
        self.assertEqual(resolve_requirements(self.root, first), first.resolve())

    def test_missing_documents_fail_with_actionable_message(self):
        with self.assertRaisesRegex(VerificationFailure, "--requirements"):
            resolve_requirements(self.root)
        with self.assertRaisesRegex(VerificationFailure, "not found"):
            resolve_requirements(self.root, self.root / "absent.docx")


if __name__ == "__main__":
    unittest.main()
