"""Archived timing and power of the imported team baseline, from its Part 5 run.

The NLP +alpha does not change the RTL, so the numbers of the course Part 5
compile of ``corelet`` (the SRAM-free top, Cyclone IV GX EP4CGX150DF31I7AD,
run-20261122T223701Z-ae4aa5, recorded in Team_Repo/onboard/CHANGELOG.md and its docs/results/part5)
carry over. They are estimates of the FPGA tool, not measurements:

* Fmax is the slow-corner value (Slow 1200mV 100C) of ``corelet`` alone. The
  paths through the two SRAMs of ``core`` were not timed, so a latency at
  67.91 MHz is "program length divided by the corelet Fmax", not a measured
  system speed. 50 MHz is the clock the design was constrained and powered at.
* The power figure is vectorless ("Low" confidence) and was computed for a
  50 MHz clock; it excludes the two SRAMs and whatever plays the controller.
* A program length counts the clocks of the 22 array calls of a sentence only.
  The host-side steps between the calls (embedding, LayerNorm, softmax,
  rescaling) and the delivery of the control words are not included.
"""

from __future__ import annotations

FMAX_MHZ = 67.91
POWER_CLOCK_MHZ = 50.0
POWER_TOTAL_MW = 184.76
POWER_DYNAMIC_MW = 55.71
POWER_STATIC_MW = 119.01
POWER_IO_MW = 10.04
LOGIC_ELEMENTS = 6200
PEAK_MACS_PER_CYCLE = 64


def latency_ms(cycles: float, clock_mhz: float = FMAX_MHZ) -> float:
    """Run time of a program of the given length at the given clock."""
    return cycles / (clock_mhz * 1e6) * 1e3


def energy_mj(cycles: float) -> float:
    """Energy at the 50 MHz operating point of the power estimate (total power)."""
    return POWER_TOTAL_MW * 1e-3 * cycles / (POWER_CLOCK_MHZ * 1e6) * 1e3


def summary() -> dict:
    return {"fmax_mhz": FMAX_MHZ, "power_clock_mhz": POWER_CLOCK_MHZ,
            "power_total_mw": POWER_TOTAL_MW, "power_dynamic_mw": POWER_DYNAMIC_MW,
            "power_static_mw": POWER_STATIC_MW, "power_io_mw": POWER_IO_MW,
            "logic_elements": LOGIC_ELEMENTS,
            "source": "Team baseline Quartus corelet, run-20261122T223701Z-ae4aa5 (Team_Repo/onboard/CHANGELOG.md)"}
