from collections import Counter
import unittest

if __package__:
    from . import history
else:
    import history


class HistoryTests(unittest.TestCase):
    def test_same_requests_different_order(self):
        traces = history.streams(284)
        for values in traces.values():
            self.assertEqual(Counter(values), Counter(traces["repeated"]))
            self.assertEqual(len(values), 1920)
        self.assertNotEqual(traces["moving_phase"], traces["shuffled"])

    def test_completed_observations_match_literal_gaps(self):
        count = 5860
        for p in history.PERIODS:
            for o in (0, p - 1):
                gaps = [3 if i >= count - count % p else 3 * p if i % p == o else 0
                        for i in range(count)]
                self.assertEqual(history.observed(count, p, o),
                                 (sum(gaps), count, max(gaps), gaps.index(max(gaps))))

    def test_same_past_means_same_decision(self):
        layer = history.LAYERS[0]
        table = {("conv", 104): False}
        for offset in (7, 103):
            with self.subTest(offset=offset):
                totals = history.evaluate(layer, [(104, 7), (104, offset)], table)
                self.assertEqual(totals["previous_phase"][0], 1)
                self.assertEqual(totals["previous_phase"][1], int(offset == 103))
                self.assertEqual(totals["previous_period"][0], 0)
                self.assertEqual(totals["oracle"][1], 0)


if __name__ == "__main__":
    unittest.main()
