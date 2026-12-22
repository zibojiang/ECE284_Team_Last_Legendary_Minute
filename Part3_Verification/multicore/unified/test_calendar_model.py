"""Independent clock-by-clock checks for the external command grant experiment."""
import unittest

if __package__:
    from . import calendar_model as calendar, model
    from .test_model import SHAPES
else:
    import calendar_model as calendar
    import model
    from test_model import SHAPES


def commands(tiles, cores, inputs, words):
    """Explicit request order from run_job in unified_tb.sv."""
    for core in range(cores):
        yield "alloc", core
    for _ in range(inputs):
        yield "broadcast", None

    def load(core):
        for _ in range(words):
            yield "write", core
        yield "start", core

    for core in range(cores):
        yield from load(core)
    for tile in range(tiles):
        core = tile % cores
        for _ in range(16):
            yield "read", core
        yield "release", core
        if tile + cores < tiles:
            yield "alloc", core
            yield from load(core)


def tick_reference(name, cores, window, phase, limit=0):
    """Advance one clock at a time, observing individual core reset and read guards."""
    tiles, inputs, weights, constants, busy = SHAPES[name]
    done = [0] * cores
    reset = response = None
    t = issued = waits = stalls = port_wait = lost_open = 0
    for op, core in commands(limit or tiles, cores, inputs, weights + constants):
        while True:
            grant = not window or (t + phase) % (4 * window) < window
            if op == "read" and t < done[core]:
                waits += 1
            elif ((reset is not None and (core == reset or op == "broadcast")) or
                  (op == "release" and response == core)):
                stalls += 1
            elif not grant:
                port_wait += 1
            else:
                issued += 1
                t += 1
                reset = core if op in ("alloc", "release") else None
                response = core if op == "read" else None
                if op == "start":
                    done[core] = t + busy
                break
            lost_open += grant
            t += 1
            reset = response = None
    return dict(cycles=t + 1, issued=issued, waits=waits, stalls=stalls,
                port_wait=port_wait, lost_open=lost_open)


class CalendarTest(unittest.TestCase):
    def test_archived_pairs(self):
        self.assertEqual(calendar.csv_text(), calendar.OUTPUT.read_bytes().decode("ascii"))
        count = 0
        for layer in model.LAYERS:
            for window in calendar.WINDOWS:
                for phase in calendar.phases(window):
                    for n in (2, 4):
                        with self.subTest(layer=layer.name, cores=n, window=window, phase=phase):
                            actual = calendar.predict(layer, n, window, phase)
                            self.assertEqual(actual, tick_reference(layer.name, n, window, phase))
                            count += 1
        self.assertEqual(count, 138)

    def test_always_open(self):
        for layer in model.LAYERS:
            for n in (1, 2, 4):
                for limit in (n, 2 * n, layer.tiles):
                    with self.subTest(layer=layer.name, cores=n, tiles=limit):
                        base = model.predict(layer, n, gap=0, limit=limit)
                        result = calendar.predict(layer, n, limit=limit)
                        for field in ("cycles", "issued", "waits", "stalls"):
                            self.assertEqual(result[field], base[field])
                        self.assertEqual(result["port_wait"], 0)
                        self.assertEqual(result["lost_open"], base["waits"] + base["stalls"])

    def test_reuse_at_every_phase(self):
        conv = model.LAYERS[0]
        for window in (1, 2, 7, 91):
            for phase in range(4 * window):
                with self.subTest(window=window, phase=phase):
                    self.assertEqual(calendar.predict(conv, 1, window, phase, limit=2),
                                     tick_reference("conv", 1, window, phase, limit=2))

    def test_elapsed_grants_do_not_accumulate(self):
        # One tile, P=1, phase=0. START at clock 436, ready at 671.
        # First read is at 672, RELEASE at 736, final reset at 737.
        conv = model.LAYERS[0]
        self.assertEqual(calendar.predict(conv, 1, 1, 0, limit=1),
                         dict(cycles=738, issued=127, waits=234, stalls=2,
                              port_wait=374, lost_open=58))
        self.assertEqual(model.predict(conv, 1, 3, limit=1)["cycles"], 743)

    def test_ffn2_phase_boundaries(self):
        # Additional cases selected after scanning the sparse table's windows.
        ffn2 = model.LAYERS[2]
        for phase in (19, 20, 45, 111, 112):
            with self.subTest(phase=phase):
                a, b = [calendar.predict(ffn2, n, 608, phase) for n in (2, 4)]
                self.assertEqual(a, tick_reference("ffn2", 2, 608, phase))
                self.assertEqual(b, tick_reference("ffn2", 4, 608, phase))
                self.assertEqual(100 * a["cycles"] > 105 * b["cycles"], 20 <= phase < 112)
                if phase == 45:
                    self.assertEqual(a["lost_open"] - b["lost_open"], 608)
                    self.assertEqual(a["cycles"] - b["cycles"], 4 * 608)

    def test_invalid_schedules(self):
        for args in [(3,), (2, -1), (2, 0, 1), (2, 1, -1), (2, 7, 28),
                     (2, 0, 0, 3), (4, 7, 1, 68), (2, 1.5), (2, 7, 1.5)]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                calendar.predict(model.LAYERS[0], *args)


if __name__ == "__main__":
    unittest.main()
