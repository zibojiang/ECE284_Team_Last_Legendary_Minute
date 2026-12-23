"""Recheck the archived two-DMA builds and board runs without Vivado or a board."""
from pathlib import Path
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "dual_dma/scripts"))
import board
import build

EVIDENCE = build.BASE / "evidence"


class DualDmaEvidenceTests(unittest.TestCase):
    def test_archived_builds(self):
        for name, kind in (("ooc-v1", "ooc"), ("system-v1", "system")):
            with self.subTest(name=name):
                summary = build.verify(EVIDENCE / name)
                self.assertEqual(summary["kind"], kind)
                self.assertGreaterEqual(min(summary["timing"]["wns"], summary["timing"]["whs"]), 0)

    def test_archived_board_runs(self):
        summary = board.verify(EVIDENCE / "board-v1")
        self.assertEqual((summary["test"]["failed_runs"], summary["test"]["mismatches_per_run"]), (0, 0))
        self.assertEqual((summary["fault"]["failed_runs"], summary["fault"]["mismatches_per_run"]), (200, 8))

    def test_changed_board_records_are_rejected(self):
        head, width = len(board.HEAD), len(board.RUN)
        values = struct.unpack(f"<{board.WORDS}I", (EVIDENCE / "board-v1/record_test.bin").read_bytes())
        changes = {"one mismatch": (head + 57 * width + board.RUN.index("mismatches"), 1),
                   "a missing result": (head + 157 * width + board.RUN.index("received1"), board.RESULT_BYTES - 8),
                   "a DMA error": (head + 3 * width + board.RUN.index("s2mm0_status"), 0x1012),
                   "a cluster error": (head + 3 * width + board.RUN.index("status"), 0x1202),
                   "a failed verdict": (board.HEAD.index("state"), 3)}
        with tempfile.TemporaryDirectory() as folder:
            record = Path(folder) / "record.bin"
            for what, (index, value) in changes.items():
                record.write_bytes(struct.pack(f"<{board.WORDS}I", *values[:index], value, *values[index + 1:]))
                with self.subTest(what=what), self.assertRaises(ValueError):
                    board.evaluate(record, corrupt=False)
            record.write_bytes(struct.pack(f"<{board.WORDS}I", *values))
            with self.assertRaises(ValueError):         # a clean record is no proof of a detected fault
                board.evaluate(record, corrupt=True)


if __name__ == "__main__":
    unittest.main()
