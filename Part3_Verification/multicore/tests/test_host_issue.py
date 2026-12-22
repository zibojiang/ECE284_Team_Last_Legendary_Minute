"""Small protocol checks for the analytic host schedule, independent of VVP."""
import unittest

from Part3_Verification.multicore.host_issue_model import Timing, predict


class HostTimingTests(unittest.TestCase):
    def test_pinned_vgg16(self):
        self.assertEqual(predict(64, 4, 0, "local"), Timing(6241, 5860, 0, 185, 195))
        self.assertEqual(predict(64, 4, 0, "fused"), Timing(8673, 5860, 0, 185, 2627))

    def test_matching_injection_budget(self):
        # Compare the aggregated issue formula to a command-by-command trace.
        # Synthetic 8-tile case, two cores, five complete 128-command blocks.
        for offset in range(128):
            gaps = [384 if i % 128 == offset else 0 for i in range(640)] + [3] * 124
            issued = clocks = stalls = waited = 0

            def send(n, guard=False):
                nonlocal issued, clocks, stalls
                for i in range(n):
                    if i == 0 and guard and gaps[issued] == 0:
                        stalls += 1
                        clocks += 1
                    clocks += 1 + gaps[issued]
                    issued += 1

            send(2)
            send(36, True)
            due = []
            for tile in range(8):
                if tile >= 2:
                    wait = max(due[tile-2] - clocks, 0)
                    clocks += wait
                    waited += wait
                    send(16)
                    send(1, True)
                    send(1, True)
                send(73, tile >= 2)
                due.append(clocks + 234)
            for finish in due[-2:]:
                wait = max(finish - clocks, 0)
                clocks += wait
                waited += wait
                send(16)
                send(1, True)
            self.assertEqual(issued, 764)
            self.assertEqual(predict(8, 2, 3, "local", period=128, offset=offset),
                             Timing(clocks + 1, 764, 2292, stalls, waited))

    def test_first_and_last_interlocks(self):
        for cores in (1, 2, 4):
            for g in (0, 1, 4, 16):
                t = predict(4, cores, g, "local")
                self.assertEqual(t.host_gap_cycles, 400 * g)
                self.assertEqual(t.host_backpressure_cycles, 13 - 2 * cores if not g else 0)
                self.assertEqual(t.cycles, 400 * (g + 1) + t.host_backpressure_cycles
                                 + t.wait_done_cycles + 1)

    def test_outside_protocol(self):
        for bad in ((8, 8, 0), (7, 1, 1), (8, 1, -1), (8, 1, 17)):
            with self.assertRaises(ValueError):
                predict(*bad, "local")
        with self.assertRaises(ValueError):
            predict(8, 4, 0, "local", period=64, offset=64)
