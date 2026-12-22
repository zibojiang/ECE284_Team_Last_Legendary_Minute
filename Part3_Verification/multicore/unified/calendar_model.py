"""Offline experiment with a periodic command grant independent of host progress."""
import argparse
import csv
import io
from pathlib import Path

if __package__:
    from .model import LAYERS
else:
    from model import LAYERS


OUTPUT = Path(__file__).resolve().parents[1] / "results/unified-calendar/pairs.csv"
WINDOWS = (0, 1, 104, 128, 176, 608, 1024)


def phases(window):
    """Start at the first, middle or last grant, or the first denied slot."""
    return sorted({0, window // 2, window - 1, window}) if window else [0]


def _capacity(time, window):
    """Number of open slots in [0, time). Zero window denotes always open."""
    if not window:
        return time
    groups, remainder = divmod(time, 4 * window)
    return groups * window + min(remainder, window)


def _transfer(time, count, window):
    """Earliest finish for count consecutive ready requests, starting at time."""
    if not window:
        return time + count
    # Zero-based rank of the last grant. Slots before readiness are lost.
    rank = _capacity(time, window) + count - 1
    group, slot = divmod(rank, window)
    return 4 * window * group + slot + 1


def predict(layer, cores, window=0, phase=0, limit=0):
    """Use unified_tb's ordering with open slots at (elapsed + phase) % (4P) < P."""
    tiles = limit or layer.tiles
    if (any(type(v) is not int for v in (cores, window, phase, limit)) or
            cores not in (1, 2, 4) or not cores <= tiles <= layer.tiles or tiles % cores or
            window < 0 or not 0 <= phase < max(1, 4 * window)):
        raise ValueError("Unsupported calendar or schedule")
    time = phase
    issued = waits = stalls = port_wait = 0

    def issue(count, interlock=False):
        nonlocal time, issued, stalls, port_wait
        # A pending response or a reset prevents acceptance for one clock,
        # even when the external grant would also have been unavailable.
        if interlock:
            time += 1
            stalls += 1
        end = _transfer(time, count, window)
        port_wait += end - time - count
        time = end
        issued += count

    issue(cores)
    issue(layer.inputs, interlock=True)
    done = []
    for _ in range(cores):
        issue(layer.payload + 1)  # writes and START
        done.append(time + layer.compute)
    for i in range(tiles):
        delay = max(0, done[i] - time)
        waits += delay
        time += delay
        issue(16)                 # pipelined readbacks
        issue(1, interlock=True)  # RELEASE after the last response
        if i + cores < tiles:
            issue(1, interlock=True)  # ALLOC after RELEASE
            issue(layer.payload + 1, interlock=True)
            done.append(time + layer.compute)

    elapsed = time - phase
    lost_open = _capacity(time, window) - _capacity(phase, window) - issued
    if (issued != layer.commands(tiles) or elapsed != issued + waits + stalls + port_wait or
            port_wait < 0 or not 0 <= lost_open <= waits + stalls):
        raise ValueError("Inconsistent command accounting")
    # The final reset is internal and does not need a grant.
    return dict(cycles=elapsed + 1, issued=issued, waits=waits, stalls=stalls,
                port_wait=port_wait, lost_open=lost_open)


def csv_text():
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    fields = ("cycles", "waits", "stalls", "port_wait", "lost_open")
    writer.writerow(["layer", "window", "phase", "issued",
                     *(f"{f}_{n}" for n in (2, 4) for f in fields), "two_cost_pct"])
    for layer in LAYERS:
        for window in WINDOWS:
            for phase in phases(window):
                a, b = [predict(layer, n, window, phase) for n in (2, 4)]
                cost = 100 * (a["cycles"] - b["cycles"]) / b["cycles"]
                writer.writerow([layer.name, window, phase, a["issued"],
                                 *(r[f] for r in (a, b) for f in fields), f"{cost:.6f}"])
    return buf.getvalue()


def scan_phases():
    """Exploratory check for a 5% decision change missed by the sparse CSV."""
    for layer in LAYERS:
        for window in WINDOWS:
            if not window:
                continue
            total = 4 * window
            over = []
            for phase in range(total):
                a, b = [predict(layer, n, window, phase)["cycles"] for n in (2, 4)]
                if 100 * a > 105 * b:
                    over.append(phase)
            print(layer.name, window, f"{len(over)}/{total} over 5%")
            if 0 < len(over) < total:
                print("  phases", over)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", action="store_true", help="Compare with the archived CSV")
    parser.add_argument("--scan", action="store_true", help="Also check every initial phase")
    args = parser.parse_args()
    content = csv_text().encode("ascii")
    if args.verify:
        if content != OUTPUT.read_bytes():
            raise ValueError(f"Calendar results changed: {OUTPUT}")
    else:
        OUTPUT.parent.mkdir(parents=True, exist_ok=True)
        with OUTPUT.open("xb") as target:
            target.write(content)
    print(f"{len(content.splitlines()) - 1} model-only pairs: {OUTPUT}")
    if args.scan:
        scan_phases()


if __name__ == "__main__":
    main()
