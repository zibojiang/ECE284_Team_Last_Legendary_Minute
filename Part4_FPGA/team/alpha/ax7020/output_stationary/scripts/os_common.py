"""Paths, pinned source, expected values and checks for the output-stationary
AX7020 board test (Part 3). Generic helpers come from ../../baseline/scripts/common.py.

The design is maintained in Part2_RTL/designs/output_stationary. Every script
verifies its recorded Git blobs and stages their canonical bytes in work/;
no external clone, Git fetch or branch checkout is needed.
"""
import importlib.util
from pathlib import Path

AX = Path(__file__).resolve().parents[1]          # alpha/ax7020/output_stationary
# Load the baseline helpers by file path, so the baseline scripts folder never
# shadows this folder's modules (both have a prep_trained.py, for example).
_spec = importlib.util.spec_from_file_location("ax_baseline_common", AX.parent / "baseline/scripts/common.py")
base = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(base)

ROOT = base.ROOT
WORK = ROOT / "work/ax-os"
EVIDENCE = AX / "evidence"
AX_REL = "alpha/ax7020/output_stationary"

BRANCH = "output_stationary"
COMMIT = "246b858d1b335b7dd265fcf6f9a9ce4a49414663"
# Files taken from the pinned commit (relative to its tree).
SRC_PATHS = ["hardware/rtl", "hardware/tb/core_tb.v", "hardware/tb/vectors",
             "hardware/tb/generate_vectors.py", "hardware/tb/prepare_trained_vectors.py",
             "docs/results/part4/trained_vector_manifest.json",
             "artifacts/vectors/part4_trained_validation_0000"]

# Instantiation closure of the branch's hardware/rtl/core.v (relative to the source tree).
CORE_RTL = [
    "hardware/rtl/core.v",
    "hardware/rtl/corelet.v",
    "hardware/rtl/pe/mac.v",
    "hardware/rtl/pe/os_mac_tile.v",
    "hardware/rtl/array/os_mac_array.v",
    "hardware/rtl/buffers/fifo_sync.v",
    "hardware/rtl/buffers/l0.v",
    "hardware/rtl/buffers/ififo.v",
    "hardware/rtl/buffers/ofifo.v",
    "hardware/rtl/sfu/sfu.v",
    "hardware/rtl/memory/sram_32b_w2048.v",
    "hardware/rtl/memory/sram_128b_w2048.v",
]
CORE_TB = "hardware/tb/core_tb.v"                 # in the source tree
VECTOR_DIR = "hardware/tb/vectors"                # in the source tree
# This checkout's files (relative to ROOT).
AX_RTL = [f"{AX_REL}/rtl/os_seq.v", f"{AX_REL}/rtl/os_selftest.v"]
BOARD_RTL = ["alpha/ax7020/baseline/rtl/ax_reset_sync.v", f"{AX_REL}/fpga/os_board_top.v"]
SIM_TB = f"{AX_REL}/sim/tb_os_selftest.v"
TRACE_TOP = f"{AX_REL}/sim/os_tb_trace.v"
XDC = "alpha/ax7020/baseline/constraints/ax7020.xdc"

# Per case and schedule (0 in place, 1 tap-wise), from the branch's core_tb.v:
# (lane checks, ticks, readback ticks). Ticks are 1026 + 2*DRAIN_BUSY in place
# and 2050 + 18*DRAIN_BUSY tap-wise, where DRAIN_BUSY is the number of busy
# ticks of each wait_array_idle (one per unload).
SCHEDULES = {0: "in_place", 1: "tap_wise"}
EXPECT = {0: (256, 1056, 96), 1: (1536, 2320, 528)}
DRAIN_BUSY = 15

FAIL_CODES = {1: "OFIFO -> PMEM", 2: "SFU accumulation", 3: "accumulator -> PMEM", 4: "ReLU -> PMEM",
              5: "core error", 6: "drain timeout", 7: "missing OFIFO vector", 8: "OFIFO not empty",
              9: "buffers not ready"}

run, sha256, ascii_path, rel, tool, parse_results, read_cases = (
    base.run, base.sha256, base.ascii_path, base.rel, base.tool, base.parse_results, base.read_cases)
encode_first_fail = base.encode_first_fail


def extract_source(dest):
    """Stage the verified integrated design; return its source and file hashes."""
    dest.mkdir(parents=True, exist_ok=False)
    integrated = base.integration.copy_design_sources("output_stationary", SRC_PATHS, dest)
    if integrated["commit"] != COMMIT:
        raise ValueError("Integrated output-stationary commit changed; review the board assumptions first")
    used = CORE_RTL + [CORE_TB]
    return {"branch": BRANCH, "commit": COMMIT, "paths": SRC_PATHS, "dir": rel(dest),
            "integrated_source": integrated, "rtl_sha256": {p: sha256(dest / p) for p in used}}


def patch_srams(dest, src):
    return base.patch_srams(dest, root=src)


def expected_row(manifest, tw, slot):
    """Expected counters for one run of `slot` with schedule tw under the ROM images in manifest."""
    checks, cycles, _ = EXPECT[tw]
    want = {"slot_ok": 1, "done": 1, "busy": 0, "pass": 1, "fail": 0, "mismatches": 0,
            "checks": checks, "cycles": cycles, "err_ticks": 0, "timeouts": 0, "proto": 0, "first_fail": 0}
    bad = manifest.get("corrupt") or {}
    if bad and bad["slot"] == slot:
        exp = bad["expected"][SCHEDULES[tw]]
        want.update({"pass": 0, "fail": 1, "mismatches": exp["mismatches"], "first_fail": exp["first_fail"]})
    return want


def check_rows(rows, manifest):
    errors = []
    keys = ("slot_ok", "done", "busy", "pass", "fail", "mismatches", "checks", "cycles", "err_ticks",
            "timeouts", "proto", "first_fail")
    for r in rows:
        got = {k: int(r[k], 16) if k == "first_fail" else int(r[k]) for k in keys}
        want = expected_row(manifest, int(r["tw"]), int(r["case"]))
        diff = {k: (got[k], want[k]) for k in want if got[k] != want[k]}
        if diff:
            errors.append(f"run={r.get('run')} tw={r.get('tw')} case={r.get('case')}: (got, want) {diff}")
    return errors


def run_order(n):
    """(tw, case) of every run: automatic case 0 in place, cases 1..n-1 in place,
    cases 0..n-1 tap-wise, then case 0 in place again."""
    return [(0, 0)] + [(0, k) for k in range(1, n)] + [(1, k) for k in range(n)] + [(0, 0)]
