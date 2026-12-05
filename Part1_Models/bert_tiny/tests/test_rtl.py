"""Small cases on the real RTL (Icarus Verilog). Skipped when iverilog is missing.

The cases are tiny on purpose: the simulator needs several milliseconds per
clock on this design. The real sentences are simulated by scripts/run_rtl.py.
"""

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from nlpmap import coremodel as C  # noqa: E402
from nlpmap import hwio  # noqa: E402
from nlpmap import primitive as P  # noqa: E402
from nlpmap import rtlsim as R  # noqa: E402
from nlpmap import schedule as S  # noqa: E402

HAVE_SIMULATOR = shutil.which("iverilog") is not None and shutil.which("vvp") is not None

CASES = [  # name, T, d_in, d_out, relu, mem_words, constant range
    ("plain", 2, 16, 8, False, S.MEM_WORDS, 700),
    ("segmented", 3, 56, 24, False, 31, 3000),
    ("grouped_relu", 9, 24, 16, True, 43, 900),
    ("classifier", 1, 128, 2, False, S.MEM_WORDS, 500),
]


@unittest.skipUnless(HAVE_SIMULATOR, "iverilog and vvp are not on the PATH")
class RealRtl(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.tmp.name)
        cls.vvp = R.compile_testbench(cls.root / "build")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def make(self, index):
        name, t, d_in, d_out, relu, mem_words, const = CASES[index]
        rng = np.random.default_rng(100 + index)
        x = rng.integers(0, 16, size=(t, d_in))
        w = rng.integers(-8, 8, size=(d_out, d_in))
        c = rng.integers(-const, const + 1, size=d_out)
        case_dir = P.write_case(self.root / "cases" / name, P.make_case(name, x, w, c, relu))
        return name, case_dir, mem_words

    def test_rtl_matches_pinned_source(self):
        fingerprint = R.rtl_fingerprint()
        self.assertTrue(fingerprint["source_matches_provenance"],
                        str(fingerprint["provenance_mismatches"]))
        self.assertEqual(len(fingerprint["sha256"]), 11)
        self.assertEqual(fingerprint["source"]["commit"],
                         "4379cbc773dbb2e77a6c6953107ad4361f6263aa")

    def test_rtl_source_mismatch_is_reported(self):
        record = json.loads((R.DESIGN / "provenance.json").read_text(encoding="utf-8"))
        record["files"]["hardware/rtl/core.v"] = "0" * 40
        with patch.object(R.json, "loads", return_value=record):
            fingerprint = R.rtl_fingerprint()
        self.assertFalse(fingerprint["source_matches_provenance"])
        self.assertEqual(fingerprint["provenance_mismatches"], ["hardware/rtl/core.v"])

    def test_cases_are_bit_exact_and_match_the_model(self):
        for index in range(len(CASES)):
            name, case_dir, mem_words = self.make(index)
            out_dir = self.root / "run" / name
            result = R.run_case(self.vvp, case_dir, out_dir, mem_words=mem_words)
            self.assertTrue(result["pass"], "%s: %s" % (name, result["reasons"]))
            self.assertEqual(result["mismatches"], 0)
            case = P.read_case(case_dir)
            actual = hwio.read_int_lines(out_dir / "actual.txt").reshape(case.y.shape)
            self.assertTrue(np.array_equal(actual, case.y))
            program = S.build_program(case.x, case.w, case.c, case.relu, mem_words=mem_words)
            rtl_words, bad = hwio.read_capture_file(out_dir / "capture.hex")
            self.assertEqual(bad, [])
            self.assertTrue(np.array_equal(rtl_words, C.run_program(program)), name)

    def test_illegal_program_sets_the_error_flag(self):
        name, case_dir, mem_words = self.make(0)
        case = P.read_case(case_dir)
        program = S.build_program(case.x, case.w, case.c, case.relu)
        # An execute token in the very first clock finds the L0 FIFO empty.
        program.inst[0] = int(program.inst[0]) | (1 << S.BIT_L0_POP) | (1 << S.BIT_EXECUTE)
        with self.assertRaises(AssertionError):
            S.check_program(program)
        sim = R.run_program(self.vvp, program, self.root / "run" / "illegal")
        self.assertEqual(sim["tb"].get("error"), 1)
        self.assertEqual(sim["tb"].get("first_error_cycle"), 0)

    def test_corrupted_weight_is_detected(self):
        name, case_dir, mem_words = self.make(0)
        case = P.read_case(case_dir)
        program = S.build_program(case.x, case.w, case.c, case.relu)
        # Flip one bit of the first weight word that the program writes after the
        # bias-tap tiles: the hardware result must then differ from the reference.
        writes = np.flatnonzero(program.stage & S.STAGE_BIT["xmem_write"])
        target = int(writes[-8])                      # first word of the last weight tile
        program.d_xmem[target] ^= np.uint32(1)
        sim = R.run_program(self.vvp, program, self.root / "run" / "corrupt")
        self.assertEqual(sim["tb"].get("error"), 0)
        actual = program.unpack_captures(sim["words"])[:, :case.d_out]
        self.assertFalse(np.array_equal(actual, case.y))
        self.assertTrue(np.array_equal(sim["words"], C.run_program(program)))


if __name__ == "__main__":
    unittest.main()
