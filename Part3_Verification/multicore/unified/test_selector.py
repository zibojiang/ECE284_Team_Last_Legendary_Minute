"""Selector invariants and independent, cycle-by-cycle grant checks."""
from collections import Counter
import unittest

if __package__:
    from . import run_selector as selector
else:
    import run_selector as selector


class SelectorTests(unittest.TestCase):
    def test_same_unseen_requests(self):
        self.assertFalse(set(selector.WIDTHS) & set(selector.calendar.WINDOWS))
        first, second, third = selector.streams()
        self.assertEqual(Counter(first), Counter(second))
        self.assertEqual(Counter(first), Counter(third))
        self.assertEqual(Counter(r[0] for r in first), {0: 64, 1: 64, 2: 64})
        for stream, length in [(first, 12), (second, 2)]:
            for i in range(0, len(stream), length):
                self.assertEqual(len({r[1] for r in stream[i:i+length]}), 1)
                if i:
                    self.assertNotEqual(stream[i][1], stream[i-1][1])

    def test_observation_from_samples(self):
        for width in (1, 2, 43, 91, 539, 1100):
            for phase in (0, width-1, width, width*4-1):
                second = width * 8 - phase
                for n in (1, width*3, second, second+1, 12*width):
                    prev = None
                    current = peak = rises = 0
                    for k in range(n):
                        opened = (phase+k) % (4*width) < width
                        rises += prev is False and opened
                        current = current + 1 if opened else 0
                        peak = max(peak, current)
                        prev = opened
                    want = min(peak, 1023) if rises >= 2 else 0
                    self.assertEqual(selector.observe(width, phase, n), want)

    def test_threshold_and_fallback(self):
        for mode, threshold in enumerate((91, 155, 539)):
            self.assertEqual(selector.decisions(mode, 0, 0), (4, 4))
            self.assertEqual(selector.decisions(mode, 0, threshold), (2, 4))
            self.assertEqual(selector.decisions(mode, threshold, threshold), (2, 2))
            self.assertEqual(selector.decisions(mode, threshold+1, threshold+1), (4, 4))
            self.assertEqual(selector.decisions(mode, 1, 2), (2, 4))

    def test_transcript_does_not_accept_false_pass(self):
        expected = ["DECISION 0 0 4 0 0 147"]
        good = expected[0] + "\nPASS selector jobs=1\nEXIT_CODE: 0\n"
        selector.check_log(good, expected)
        for text in (good.replace("147", "0"), "Fatal: unexpected\n"+good, good+good,
                     good.replace("EXIT_CODE: 0", "EXIT_CODE: 1")):
            with self.assertRaises(ValueError):
                selector.check_log(text, expected)
