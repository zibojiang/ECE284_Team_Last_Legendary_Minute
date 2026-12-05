"""Paths, pinned sources, expected values and checks for the multicore AX7020
board test (Part 3). Generic helpers come from ../../baseline/scripts/common.py.

The design is split over two teammate branches, neither merged here:
  RTL        alpha-scalable-multicore @ RTL_COMMIT (yiming-lu): scalable_core.v,
             plus the unchanged core closure, vector helpers and Part 4 export
  testbench  multicore-testbench @ TB_COMMIT (wuwlwuwl): the newer
             scalable_core_tb.v, scalable_vectors.py and its validation records
The integrated flow verifies the design manifest and stages canonical Git blob
bytes from Part2_RTL/designs/multicore, overlaying its supplemental testbench.
The original board fix below is still applied only to generated work copies.
"""
import importlib.util
from pathlib import Path

AX = Path(__file__).resolve().parents[1]          # alpha/ax7020/multicore
_spec = importlib.util.spec_from_file_location("ax_baseline_common", AX.parent / "baseline/scripts/common.py")
base = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(base)

ROOT = base.ROOT
WORK = ROOT / "work/ax-multicore"
EVIDENCE = AX / "evidence"
AX_REL = "alpha/ax7020/multicore"

RTL_BRANCH, RTL_COMMIT = "alpha-scalable-multicore", "3df6c1d2d747ccb54ef23be9a58b16e76e7f4ee3"
TB_BRANCH, TB_COMMIT = "multicore-testbench", "0dd7d0ae9afbb2518b2aaa52862e56470b185d67"
RTL_PATHS = ["hardware/rtl", "hardware/filelists/scalable_core.f", "hardware/tb/generate_vectors.py",
             "hardware/tb/prepare_trained_vectors.py", "hardware/tb/vectors",
             "artifacts/vectors/part4_trained_validation_0000"]
TB_PATHS = ["hardware/tb/scalable_core_tb.v", "hardware/tb/scalable_vectors.py",
            "docs/results/scalable_alpha_validation.json", "docs/results/scalable_part4_golden_validation.json"]

# scalable_core.v and the instantiation closure of its `core` copies (relative to the source tree).
CORE_RTL = [
    "hardware/rtl/core.v",
    "hardware/rtl/corelet.v",
    "hardware/rtl/pe/mac.v",
    "hardware/rtl/pe/mac_tile.v",
    "hardware/rtl/array/mac_array.v",
    "hardware/rtl/buffers/fifo_sync.v",
    "hardware/rtl/buffers/l0.v",
    "hardware/rtl/buffers/ofifo.v",
    "hardware/rtl/sfu/sfu.v",
    "hardware/rtl/memory/sram_32b_w2048.v",
    "hardware/rtl/memory/sram_128b_w2048.v",
    "hardware/rtl/scalable_core.v",
]
TB = "hardware/tb/scalable_core_tb.v"                 # in the source tree
AX_RTL = [f"{AX_REL}/rtl/mc_selftest.v"]
BOARD_RTL = ["alpha/ax7020/baseline/rtl/ax_reset_sync.v", f"{AX_REL}/fpga/mc_board_top.v"]
SIM_TB = f"{AX_REL}/sim/tb_mc_selftest.v"
TRACE_TOP = f"{AX_REL}/sim/mc_tb_trace.v"
XDC = "alpha/ax7020/baseline/constraints/ax7020.xdc"

# Board ROM slots: (case, tiles). The three 3-tile cases are the testbench's
# documented regression; part4_golden splits the real trained layer over two cores.
CASES = [("random", 3), ("edge", 3), ("trained_plus_synthetic", 3), ("part4_golden", 2)]

FAIL_CODES = {1: "PMEM read data", 4: "error_mask", 5: "response valid", 6: "response tag", 7: "allocation",
              8: "rejected allocation", 9: "stale command", 10: "command ready/status", 11: "release",
              12: "rejected release", 13: "mask", 14: "wait busy", 15: "drained"}

run, sha256, ascii_path, rel, tool, parse_results = (
    base.run, base.sha256, base.ascii_path, base.rel, base.tool, base.parse_results)


def extract_source(dest):
    """Stage verified RTL and supplemental TB without an external Git checkout."""
    dest.mkdir(parents=True, exist_ok=False)
    rtl = base.integration.copy_design_sources("multicore", RTL_PATHS, dest)
    tb = base.integration.copy_design_sources("multicore", TB_PATHS, dest, prefix="supplemental/")
    if rtl["commit"] != "68d3ad6aa78e2198ff92455ca0bfdd6a51f987a6" or tb["commit"] != TB_COMMIT:
        raise ValueError("Integrated multicore commits changed; review the board assumptions first")
    return {"rtl": {"branch": RTL_BRANCH, "commit": rtl["commit"], "paths": RTL_PATHS,
                    "original_board_commit": RTL_COMMIT,
                    "comparison": "The selected RTL_PATHS have no Git diff between the original board commit and this imported commit (checked 2026-12-04).",
                    "integrated_source": rtl},
            "testbench": {"branch": TB_BRANCH, "commit": TB_COMMIT, "paths": TB_PATHS, "integrated_source": tb},
            "dir": rel(dest), "sha256": {p: sha256(dest / p) for p in CORE_RTL + [TB]}}


def patch_srams(dest, src):
    return base.patch_srams(dest, root=src)


# Board fix of hardware/rtl/scalable_core.v @ RTL_COMMIT (exact text
# replacements; each original text must occur exactly once). In that version
# release_fire combinationally resets the released core, while
# tile_release_ready reads that core's reset-gated status (l0_ready,
# ofifo_valid, the array's in_valid): a combinational loop (Vivado DRC
# LUTLP-1) that is bistable when a release must be refused. The fix registers
# the release-triggered reset, so it takes effect one cycle after the release.
SCALABLE_FIX = [
    ("    reg read_pending_q;\n",
     "    reg read_pending_q;\n"
     "    // Board fix (branch alpha-ax7020-onboard, alpha/ax7020/multicore): the reset\n"
     "    // that a release applies to its core is registered and takes effect one\n"
     "    // cycle later. Combinational, it closed a loop through tile_release_ready,\n"
     "    // which reads that core's reset-gated status (Vivado DRC LUTLP-1).\n"
     "    reg [NUM_CORES-1:0] release_reset_q;\n"),
    ("        if (release_fire)\n            core_reset_bus[release_owner_index] = 1'b1;\n",
     "        core_reset_bus = core_reset_bus | release_reset_q;\n"),
    ("            read_core_q <= {CORE_ID_W{1'b0}};\n        end else begin\n"
     "            read_pending_q <= pmem_read_fire;\n",
     "            read_core_q <= {CORE_ID_W{1'b0}};\n            release_reset_q <= {NUM_CORES{1'b0}};\n"
     "        end else begin\n            read_pending_q <= pmem_read_fire;\n"
     "            release_reset_q <= {NUM_CORES{1'b0}};\n            if (release_fire)\n"
     "                release_reset_q[release_owner_index] <= 1'b1;\n"),
]
SCALABLE = "hardware/rtl/scalable_core.v"


def patch_scalable_core(dest, src):
    """Write the board version of scalable_core.v to dest; return (path, provenance record)."""
    original = src / SCALABLE
    text = original.read_bytes().decode("ascii")
    for old, new in SCALABLE_FIX:
        if text.count(old) != 1:
            raise SystemExit(f"{SCALABLE}: expected exactly one occurrence of {old[:50]!r}")
        text = text.replace(old, new)
    dest.mkdir(parents=True, exist_ok=True)
    out = dest / "scalable_core.v"
    out.write_bytes(text.encode("ascii"))
    return out, {SCALABLE: {"original_sha256": sha256(original), "patched": rel(out), "patched_sha256": sha256(out),
                            "replacements": len(SCALABLE_FIX),
                            "purpose": "register the release-triggered core reset (removes DRC LUTLP-1 loop)"}}


def board_rtl(dest, src):
    """Board versions of the core closure: patched SRAMs and scalable_core; returns (paths, record)."""
    patched, record = patch_srams(dest, src)
    sc, sc_record = patch_scalable_core(dest, src)
    patched[SCALABLE] = sc
    record.update(sc_record)
    return [patched.get(s, src / s) for s in CORE_RTL], record


def expected_row(manifest, slot):
    case = manifest["cases"][slot]
    exp = manifest["program"]["expected"][str(case["tiles"])]
    want = {"slot_ok": 1, "done": 1, "busy": 0, "pass": 1, "fail": 0, "mismatches": 0,
            "checks": exp["checks"], "cycles": exp["cycles"], "err_ticks": 0, "responses": exp["responses"],
            "proto": 0, "commands": exp["commands"], "first_fail": 0, "first_cycle": 0}
    bad = manifest.get("corrupt") or {}
    if bad and bad["slot"] == slot:
        want.update({"pass": 0, "fail": 1, "mismatches": bad["expected_mismatches"],
                     "first_fail": bad["expected_first_fail"], "first_cycle": bad["expected_first_cycle"]})
    return want


def check_rows(rows, manifest):
    errors = []
    keys = ("slot_ok", "done", "busy", "pass", "fail", "mismatches", "checks", "cycles", "err_ticks",
            "responses", "proto", "commands", "first_fail", "first_cycle")
    for r in rows:
        got = {k: int(r[k], 16) if k == "first_fail" else int(r[k]) for k in keys}
        want = expected_row(manifest, int(r["case"]))
        diff = {k: (got[k], want[k]) for k in want if got[k] != want[k]}
        if diff:
            errors.append(f"run={r.get('run')} case={r.get('case')}: (got, want) {diff}")
    return errors


def run_order(n):
    """Case of every run: the automatic case 0, cases 1..n-1, then case 0 again."""
    return [0] + list(range(1, n)) + [0]
