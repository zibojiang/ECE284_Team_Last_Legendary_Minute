"""Recheck the archived cache comparison of the two-DMA system without a board."""
from pathlib import Path
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "dual_dma/scripts"))
import cache_board as cache

EVIDENCE = cache.BASE / "evidence/cache-v1"


class CacheEvidenceTests(unittest.TestCase):
    def test_archived_runs(self):
        summary = cache.verify(EVIDENCE)
        self.assertEqual((summary["test"]["mismatches_per_run"], summary["fault"]["mismatches_per_run"]), (0, 8))

    def test_changed_records_are_rejected(self):
        values = struct.unpack(f"<{cache.WORDS}I", (EVIDENCE / "record_test.bin").read_bytes())

        def first(strategy, name):          # word index in the first run of a strategy
            run = cache.STRATEGIES.index(strategy) * 2 * cache.RUNS
            return len(cache.HEAD) + len(cache.MICROS) * cache.SAMPLES + run * len(cache.RUN) + cache.RUN.index(name)

        changes = {"a stale word": (first("overlap", "stale"), 1),
                   "one mismatch": (first("overlap", "mismatches"), 1),
                   "a wrong sum in the timed read": (first("bsp", "sum"), values[first("bsp", "sum")] ^ 1),
                   "no stale data without maintenance": (first("none", "stale"), 0),
                   "a DMA error": (first("uncached", "s2mm1_status"), 0x1012),
                   "a failed verdict": (cache.HEAD.index("state"), 3)}
        with tempfile.TemporaryDirectory() as folder:
            record = Path(folder) / "record.bin"
            for what, (index, value) in changes.items():
                record.write_bytes(struct.pack(f"<{cache.WORDS}I", *values[:index], value, *values[index + 1:]))
                with self.subTest(what=what), self.assertRaises(ValueError):
                    cache.evaluate(record, corrupt=False)
            record.write_bytes(struct.pack(f"<{cache.WORDS}I", *values))
            with self.assertRaises(ValueError):         # a clean record is no proof of a detected fault
                cache.evaluate(record, corrupt=True)


if __name__ == "__main__":
    unittest.main()
