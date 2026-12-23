"""Check the tile conversion, the timing windows and the archived comparison without a simulator."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from Part3_Verification.multicore import run_speedup as bench

LOG = """WINDOW_PROBE first_write=14
WINDOW_PROBE vectors=324
CORE_TB_CYCLES total=1050 stages1to5=616 raw_check=0 stage6=225 stage7=80 readback=129
CORE_TB_PASS errors=0 checks=64 activation=input.txt weight=weight.txt expected=psum.txt expected_final=relu check_intermediate=0 schedule=pipelined skip=0
"""


class SpeedupTests(unittest.TestCase):
    def test_tiles_keep_every_word(self):
        with TemporaryDirectory() as folder:
            vectors = Path(folder) / "all"
            bench.base.generate_fixture(vectors, 32, 7)
            weights, outputs = [], []
            for tile in range(4):
                bench.write_tile(vectors, tile, Path(folder) / str(tile))
                read = lambda name: (Path(folder) / str(tile) / name).read_text().split()
                self.assertEqual([int(word, 2) for word in read("input.txt")], bench.words(vectors / "input.hex"))
                self.assertEqual({len(word) for word in read("psum.txt")}, {256})
                self.assertEqual(len(read("acc_address.txt")), 144)
                weights += [int(word, 2) for word in read("weight.txt")]
                outputs += [int(word, 2) for word in read("psum.txt")]
            self.assertEqual(weights, bench.words(vectors / "weight.hex"))
            self.assertEqual(outputs, bench.words(vectors / "relu.hex"))

    def test_windows(self):
        self.assertEqual(bench.parse(LOG), {"vectors": 324, "stages1to7": 921, "matched": 921 - 13 + 64})

    def test_unclean_logs_are_rejected(self):
        for old, new in (("errors=0", "errors=1"), ("checks=64", "checks=63"), ("readback=129", "readback=128"),
                         ("raw_check=0", "raw_check=1297"), ("WINDOW", "MISMATCH\nWINDOW"), ("vectors=", "count="), ("CORE_TB_PASS", "CORE_TB_FAIL")):
            with self.subTest(new=new), self.assertRaises((ValueError, TypeError)):
                bench.parse(LOG.replace(old, new, 1))
        with self.assertRaises(ValueError):
            bench.total("=== tile 0 ===\n" + LOG, 2)

    def test_archived_comparison(self):
        rows = {(row["workload"], row["design"], row["cores"]): row for row in bench.verify("speedup-32b")}
        for name, vectors, cycles in (("pipelined", 324, 7368), ("pipelined_skip1", 144, 5928), ("pipelined_skip2", 100, 5224)):
            row = rows["synthetic64", name, 1]
            self.assertEqual((row["vectors"], row["cycles"]), (8 * vectors, cycles))
        self.assertEqual(rows["synthetic64", "pipelined_skip2", 1]["speedup"], 1)
        for design, cores, cycles, *speedups in (("local accumulation", 4, 977, 5.35, 6.07, 7.54),
                                                 ("64-bit weight writes", 8, 594, 8.79, 9.98, 12.40)):
            row = rows["synthetic64", "multicore, " + design, cores]
            self.assertEqual((row["vectors"], row["cycles"]), (8 * 144, cycles))
            self.assertEqual([round(row[key], 2) for key in ("speedup", "speedup_vs_skip1", "speedup_vs_skip0")], speedups)


if __name__ == "__main__":
    unittest.main()
