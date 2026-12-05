"""Checks of the control-program generator, without a Verilog simulator."""

import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from nlpmap import coremodel as C  # noqa: E402
from nlpmap import hwio  # noqa: E402
from nlpmap import primitive as P  # noqa: E402
from nlpmap import schedule as S  # noqa: E402


def random_call(rng, t, d_in, d_out, const=900):
    x = rng.integers(0, 16, size=(t, d_in))
    w = rng.integers(-8, 8, size=(d_out, d_in))
    c = rng.integers(-const, const + 1, size=d_out) if const else None
    return x, w, c


class ProgramsComputeThePrimitive(unittest.TestCase):
    def check(self, t, d_in, d_out, relu=False, mem_words=S.MEM_WORDS, const=900, seed=0):
        x, w, c = random_call(np.random.default_rng(seed), t, d_in, d_out, const)
        y = C.run_call(x, w, c, relu, mem_words=mem_words)
        self.assertTrue(np.array_equal(y, P.matmul_ref(x, w, c, relu)))

    def test_small_shapes(self):
        for i, (t, d_in, d_out, relu) in enumerate([
                (1, 8, 8, False), (5, 13, 3, True), (7, 24, 20, False),
                (2, 1, 1, False), (64, 8, 8, True), (3, 9, 17, False)]):
            self.check(t, d_in, d_out, relu, seed=i)

    def test_no_constant_and_many_bias_taps(self):
        self.check(4, 16, 8, const=0)
        self.check(4, 16, 12, const=5000)            # up to 7 bias taps per tile

    def test_segmented_and_grouped_paths(self):
        self.check(3, 56, 24, mem_words=31, const=3000)      # segments [5, 2], groups of 4
        self.check(9, 24, 16, relu=True, mem_words=43)       # one segment, groups [2, 1]
        self.check(3, 56, 24, relu=True, mem_words=31, const=3000, seed=3)   # segmented + ReLU
        plan = S.make_plan(3, 56, 24, mem_words=31)
        self.assertTrue(plan.segmented)
        self.assertEqual([len(s) for s in plan.segments], [5, 2])
        self.assertEqual(plan.group, 4)
        plan = S.make_plan(9, 24, 16, mem_words=43)
        self.assertFalse(plan.segmented)
        self.assertEqual(plan.group, 2)

    def test_bert_tiny_shapes(self):
        t = 5
        for i, (pos, d_in, d_out, relu) in enumerate([
                (t, 128, 128, False),     # q, k, v, o projections
                (t, 64, t, False),        # attention scores of one head
                (t, t, 64, False),        # attention context of one head
                (t, 128, 512, True),      # FFN 1 with the SFU ReLU
                (t, 512, 128, False),     # FFN 2
                (1, 128, 128, False),     # pooler
                (1, 128, 2, False)]):     # classifier
            self.check(pos, d_in, d_out, relu, seed=10 + i)


class Plans(unittest.TestCase):
    def test_full_size_plans(self):
        ffn1 = S.make_plan(64, 128, 512)
        self.assertFalse(ffn1.segmented)
        self.assertEqual(len(ffn1.segments), 1)
        self.assertGreaterEqual(ffn1.group, 16 + 1)          # all taps in one SFU pass
        ffn2 = S.make_plan(64, 512, 128)
        self.assertTrue(ffn2.segmented)
        self.assertEqual([len(s) for s in ffn2.segments], [31, 31, 2])
        self.assertEqual(ffn2.run_base, S.MEM_WORDS - 16 * 64)

    def test_calls_that_do_not_fit(self):
        with self.assertRaises(S.ScheduleError):
            S.make_plan(65, 8, 8)
        with self.assertRaises(S.ScheduleError):
            S.make_plan(64, 512, 512)       # neither the inputs nor the running sums fit


class Checker(unittest.TestCase):
    def setUp(self):
        x, w, c = random_call(np.random.default_rng(5), 6, 24, 16)
        self.program = S.build_program(x, w, c, relu=True)

    def test_accepts_generated_programs(self):
        peaks = S.check_program(self.program)
        self.assertLessEqual(peaks["peak_outstanding"], S.EXECUTE_TO_OFIFO + 1)
        self.assertEqual(peaks["peak_l0"], 1)

    def corrupt(self, cycle, set_bits=0, clear_bits=0):
        self.program.inst[cycle] = (int(self.program.inst[cycle]) | set_bits) & ~clear_bits

    def test_rejects_token_on_empty_l0(self):
        self.corrupt(0, set_bits=(1 << S.BIT_L0_POP) | (1 << S.BIT_EXECUTE))
        with self.assertRaises(AssertionError):
            S.check_program(self.program)

    def test_rejects_lost_output_vector(self):
        pop = int(np.flatnonzero((self.program.inst >> np.uint64(S.BIT_OFIFO_POP)) & np.uint64(1))[0])
        self.corrupt(pop, set_bits=(1 << S.BIT_PMEM_CEN) | (1 << S.BIT_PMEM_WEN),
                     clear_bits=1 << S.BIT_OFIFO_POP)
        with self.assertRaises(AssertionError):
            S.check_program(self.program)

    def test_rejects_accumulate_without_read(self):
        self.corrupt(0, set_bits=1 << S.BIT_ACC)
        with self.assertRaises(AssertionError):
            S.check_program(self.program)


class ProgramText(unittest.TestCase):
    def test_lines_round_trip_and_counts(self):
        x, w, c = random_call(np.random.default_rng(6), 4, 24, 12)
        program = S.build_program(x, w, c, relu=True)
        lines = program.lines()
        self.assertEqual(len(lines), program.cycles)
        self.assertTrue(all(len(line) == hwio.PROGRAM_HEX_DIGITS for line in lines))
        for cycle in (0, program.cycles // 2, program.cycles - 1):
            fields = hwio.parse_program_line(lines[cycle])
            self.assertEqual(fields["inst"], int(program.inst[cycle]))
            self.assertEqual(fields["d_xmem"], int(program.d_xmem[cycle]))
            self.assertEqual(fields["capture"], int(program.capture[cycle]))
        info = program.info
        taps = sum(info["bias_taps"])
        self.assertEqual(info["counts"]["exec"], 4 * 3 * 2 + taps)
        self.assertEqual(info["counts"]["opop"], info["counts"]["exec"])
        self.assertEqual(info["counts"]["load"], 8 * (3 * 2 + taps))
        self.assertEqual(info["counts"]["cap"], 4 * 2)
        self.assertEqual(info["array_macs"], 4 * 24 * 16)

    def test_dry_run_cycle_count_equals_program_length(self):
        rng = np.random.default_rng(8)
        for t, d_in, d_out, relu, mem_words, const in [
                (1, 8, 8, False, S.MEM_WORDS, 900), (5, 13, 3, True, S.MEM_WORDS, 0),
                (3, 56, 24, False, 31, 3000), (9, 24, 16, True, 43, 900),
                (7, 128, 128, False, S.MEM_WORDS, 700), (7, 64, 7, False, S.MEM_WORDS, 700),
                (64, 512, 128, False, S.MEM_WORDS, 60),      # FFN 2 at full length: 3 segments
                (32, 512, 128, False, S.MEM_WORDS, 60),      # FFN 2: 2 segments
                (64, 128, 512, True, S.MEM_WORDS, 600)]:     # FFN 1 with ReLU
            x, w, c = random_call(rng, t, d_in, d_out, const)
            program = S.build_program(x, w, c, relu, mem_words=mem_words)
            taps = hwio.bias_tap_counts(np.zeros(d_out) if c is None else c)
            self.assertEqual(S.count_cycles(t, d_in, d_out, taps, relu, mem_words),
                             program.cycles)


if __name__ == "__main__":
    unittest.main()
