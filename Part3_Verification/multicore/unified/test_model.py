"""Check the aggregate schedule against the command sequence in unified_tb.sv."""
import unittest

if __package__:
    from . import model
else:
    import model


# Per job: blocks, broadcast words. Per block: weights, constants, busy cycles.
# These values come from the RTL schedule, independent of Layer's formulas.
SHAPES = {
    "conv": (64, 36, 72, 0, 234),
    "ffn1": (64, 256, 128, 8, 402),
    "ffn2": (16, 1024, 512, 8, 1554),
}


def replay(name, cores, gap, period=1, offset=0, limit=0):
    """Replay each command with a per-core completion time and port interlocks."""
    blocks, inputs, weights, constants, latency = SHAPES[name]
    blocks = limit or blocks
    trace = [("alloc", core) for core in range(cores)]
    trace.extend([("broadcast", None)] * inputs)

    def start(core):
        trace.extend([("write", core)] * (weights + constants))
        trace.append(("start", core))

    for core in range(cores):
        start(core)
    for block in range(blocks):
        core = block % cores
        trace.extend([("read", core)] * 16)
        trace.append(("release", core))
        if block + cores < blocks:
            trace.append(("alloc", core))
            start(core)

    done = [0] * cores
    blocked_until = [0] * cores
    time = waits = stalls = injected = reads = 0
    for base in range(0, len(trace), period):
        group = trace[base:base + period]
        # Only complete periods use a single burst. The tail pays per command.
        gaps = [gap] * len(group)
        if len(group) == period:
            gaps = [0] * period
            gaps[offset] = period * gap
        for (op, core), delay in zip(group, gaps):
            # The host waits for done *before* entering the first read's gap.
            if op == "read" and time < done[core]:
                waits += done[core] - time
                time = done[core]
            time += delay
            injected += delay
            if op != "read":  # Consecutive reads can be pipelined.
                ready = max(blocked_until) if op == "broadcast" else blocked_until[core]
                if time < ready:
                    stalls += ready - time
                    time = ready
            time += 1
            if op == "start":
                done[core] = time + latency
            if op == "read":
                reads += 1
            if op in ("alloc", "release", "read"):
                blocked_until[core] = time + 1

    executions = blocks * (weights // 8) * 16
    return dict(cycles=time + 1, issued=len(trace), injected=injected, waits=waits,
                stalls=stalls, active=blocks * latency, execute=executions,
                updates=executions, loads=blocks * weights, raw=blocks * 16, host=reads)


class UnifiedSchedule(unittest.TestCase):
    def test_full_jobs(self):
        self.assertEqual([layer.name for layer in model.LAYERS], list(SHAPES))
        for layer in model.LAYERS:
            for cores in (1, 2, 4):
                for gap, period, offset in ((0, 1, 0), (3, 1, 0), (3, 128, 64),
                                            (3, 104, 7), (3, 104, 103), (16, 16384, 16383)):
                    with self.subTest(layer=layer.name, cores=cores, gap=gap,
                                      period=period, offset=offset):
                        args = cores, gap, period, offset
                        self.assertEqual(model.predict(layer, *args), replay(layer.name, *args))

    def test_single_block_and_partial_periods(self):
        conv = model.LAYERS[0]
        # 127 commands, 2 interlocks, 234 busy cycles and the final drain.
        self.assertEqual(model.predict(conv, 1, 0, limit=1)["cycles"], 364)
        for period in (1, 17, 63, 126, 127, 128):
            for offset in {0, 1 % period, period - 1}:
                with self.subTest(period=period, offset=offset):
                    args = 1, 16, period, offset, 1
                    actual = model.predict(conv, *args)
                    self.assertEqual(actual, replay("conv", *args))
                    self.assertEqual(actual["injected"], 16 * 127)
                    if period > 127:
                        self.assertEqual(actual, model.predict(conv, 1, 16, limit=1))

    def test_interlock_boundaries_on_reuse(self):
        # Two consecutive blocks on core 0. Move a single burst across every
        # command, including the read response, release and reallocation.
        conv = model.LAYERS[0]
        for offset in range(218):
            with self.subTest(offset=offset):
                args = 1, 1, 218, offset, 2
                actual = model.predict(conv, *args)
                self.assertEqual(actual, replay("conv", *args))
                self.assertEqual(actual["stalls"], 4 if offset in (1, 126, 127, 128, 217) else 5)

    def test_equal_gap_budgets_overlap_different_work(self):
        conv = model.LAYERS[0]
        results = []
        for period, offset in ((1, 0), (218, 0), (218, 184)):
            args = 2, 3, period, offset, 2
            result = model.predict(conv, *args)
            self.assertEqual(result, replay("conv", *args))
            self.assertEqual(result["injected"], 654)
            results.append(result)
        # A burst on the first read occurs after waiting for core 0. It hides
        # the remaining wait for core 1, unlike a burst before allocation.
        self.assertEqual([r["waits"] for r in results], [166, 216, 161])

    def test_reject_unsupported_schedules(self):
        ffn2 = model.LAYERS[2]
        for kwargs in (dict(cores=0), dict(cores=3), dict(cores=8),
                       dict(gap=-1), dict(gap=17), dict(period=0), dict(period=16385),
                       dict(offset=-1), dict(period=8, offset=8),
                       dict(limit=-4), dict(limit=2), dict(limit=6), dict(limit=20)):
            with self.subTest(**kwargs), self.assertRaises(ValueError):
                model.predict(ffn2, **{"cores": 4, "gap": 0, **kwargs})


if __name__ == "__main__":
    unittest.main()
