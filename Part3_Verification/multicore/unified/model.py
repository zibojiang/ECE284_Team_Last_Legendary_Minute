"""Offline event schedule for the unified 16x8 block. No memory trace prediction."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Layer:
    name: str
    taps: int
    tiles: int
    inputs: int
    constants: int

    @property
    def compute(self):
        return 24 * self.taps + 18

    @property
    def payload(self):
        return self.taps * 8 + self.constants

    def commands(self, tiles):
        return self.inputs + (self.payload + 19) * tiles


LAYERS = (Layer("conv", 9, 64, 36, 0), Layer("ffn1", 16, 64, 256, 8),
          Layer("ffn2", 64, 16, 1024, 8))


def predict(layer, cores, gap, period=1, offset=0, limit=0):
    """Model the shared command port with fixed ordering and a known gap trace."""
    tiles = limit or layer.tiles
    if (cores not in (1, 2, 4) or not cores <= tiles <= layer.tiles or tiles % cores or
            not 0 <= gap <= 16 or not 0 <= offset < period <= 16384):
        raise ValueError("Unsupported schedule")
    total = layer.commands(tiles)
    prefix = total - total % period
    t = tx = stalls = waits = 0

    def issue(count, guard=False):
        nonlocal t, tx, stalls
        # Handle reset and pending-read interlocks on the first transfer only.
        if guard and (gap == 0 or (tx < prefix and tx % period != offset)):
            stalls += 1
            t += 1
        end = tx + count
        a, b = min(prefix, tx), min(prefix, end)
        delayed = (b - 1 - offset) // period - (a - 1 - offset) // period
        t += count + gap * (period * delayed + count - b + a)
        tx = end

    issue(cores)
    issue(layer.inputs, True)
    ready = []
    for _ in range(cores):
        issue(layer.payload + 1)
        ready.append(t + layer.compute)
    for i in range(tiles):
        delay = max(0, ready[i] - t)
        waits += delay
        t += delay
        issue(16)
        issue(1, True)
        if i + cores < tiles:
            issue(1, True)
            issue(layer.payload + 1, True)
            ready.append(t + layer.compute)
    if tx != total or t != tx * (gap + 1) + waits + stalls:
        raise ValueError("Inconsistent model")
    return dict(cycles=t + 1, issued=tx, injected=gap * tx, waits=waits, stalls=stalls,
                active=tiles * layer.compute, execute=tiles * layer.taps * 16,
                updates=tiles * layer.taps * 16, loads=tiles * layer.taps * 8,
                raw=tiles * 16, host=tiles * 16)
