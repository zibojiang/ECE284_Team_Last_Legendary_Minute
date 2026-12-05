"""Shared paths, source lists and expected values for the baseline AX7020 on-board scripts."""
import hashlib
import os
import re
import subprocess
import sys
from pathlib import Path

AX = Path(__file__).resolve().parents[1]          # alpha/ax7020/baseline
ROOT = AX.parents[2]                              # integrated FPGA package root
sys.path.insert(0, str(ROOT))
import integration_sources as integration  # noqa: E402
DESIGN_ROOT = integration.design_root("team_baseline")
WORK = ROOT / "work/ax-baseline"
EVIDENCE = AX / "evidence"
AX_REL = "alpha/ax7020/baseline"

# Instantiation closure of hardware/rtl/core.v only. hardware/filelists/core.f
# is not used: it also lists command_core.v and command_corelet.v.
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
]
AX_RTL = [f"{AX_REL}/rtl/ax_seq.v", f"{AX_REL}/rtl/ax_selftest.v"]
BOARD_RTL = [f"{AX_REL}/rtl/ax_reset_sync.v", f"{AX_REL}/fpga/ax_board_top.v"]
SIM_TB = f"{AX_REL}/sim/tb_ax_selftest.v"
TRACE_TOP = f"{AX_REL}/sim/ax_tb_trace.v"
CORE_TB = "hardware/tb/core_tb.v"
VECTOR_DIR = "hardware/tb/vectors"
XDC = f"{AX_REL}/constraints/ax7020.xdc"

# The course SRAM models in hardware/rtl/memory/ set `default_nettype none but
# declare their ports without a net type (`input CLK;`). iverilog accepts this;
# Vivado 2018.3 rejects it in XSim (VRFC 10-1103) and synthesis (Synth 8-6735).
# The board flows leave main's files untouched and compile a copy in work/ that
# only adds `wire` to those port declarations; the behavior is unchanged.
SRAM_FIX = ("hardware/rtl/memory/sram_32b_w2048.v", "hardware/rtl/memory/sram_128b_w2048.v")
SRAM_FIX_PORTS = 6
_PORT_DECL = re.compile(r"^([ \t]*)(input|output)([ \t]+)(?!wire\b|reg\b)", re.M)


def patch_srams(dest, root=None):
    """Write the SRAM models with explicit `wire` ports to dest.

    root is the source tree that holds hardware/rtl/memory/ (default: this
    checkout; Part 3 passes a teammate commit extracted to work/).
    Returns ({repo-relative source: patched path}, provenance record)."""
    root = DESIGN_ROOT if root is None else root
    dest.mkdir(parents=True, exist_ok=True)
    patched, record = {}, {}
    for src_rel in SRAM_FIX:
        src = root / src_rel
        text, n = _PORT_DECL.subn(r"\1\2 wire\3", src.read_bytes().decode("ascii"))
        if n != SRAM_FIX_PORTS:
            raise SystemExit(f"{src_rel}: expected {SRAM_FIX_PORTS} port declarations to patch, found {n}")
        out = dest / src.name
        out.write_bytes(text.encode("ascii"))
        patched[src_rel] = out
        record[src_rel] = {"original_sha256": sha256(src), "patched": rel(out),
                           "patched_sha256": sha256(out), "ports_patched": n}
    return patched, record


def source_paths(srcs, patched):
    """Absolute paths for repo-relative sources, using patched copies where given."""
    return [patched.get(s, resolve_source(s)) for s in srcs]


def resolve_source(relative):
    """Use the maintained design for core RTL/data and this package for board logic."""
    if str(relative).startswith(("hardware/", "artifacts/", "docs/results/part4/")):
        return DESIGN_ROOT / relative
    return ROOT / relative

# Per case, from core_tb.v run_case: ticks, and lane checks
# (324 OFIFO->PMEM + 16 sfp_out + 16 accumulator + 16 ReLU readbacks) x 8 lanes.
EXPECT_CYCLES = 3430
EXPECT_CHECKS = 2976
# Ticks before stage 6 = 3430 - 16*30 (stage 6) - 16*9 (stage 7) - 2 (final idle).
# The stage-6 sfp_out compare of output i happens after 2804 + 30*i + 24 ticks.
TICKS_BEFORE_STAGE6 = EXPECT_CYCLES - 16 * 30 - 16 * 9 - 2

# first_fail codes (ax_selftest.v)
FAIL_CODES = {1: "OFIFO -> PMEM", 2: "SFU accumulation", 3: "accumulator -> PMEM",
              4: "ReLU -> PMEM", 5: "core error", 6: "drain timeout", 7: "missing OFIFO vector"}


def encode_first_fail(code, index, lane, cycle):
    return (1 << 31) | (code << 27) | (index << 18) | (lane << 15) | (cycle & 0x7FFF)


def decode_first_fail(value):
    if not value >> 31:
        return None
    code = (value >> 27) & 0xF
    return {"code": code, "stage": FAIL_CODES.get(code, "?"), "index": (value >> 18) & 0x1FF,
            "lane": (value >> 15) & 0x7, "cycle": value & 0x7FFF}


def read_cases(path):
    names = Path(path).read_text(encoding="ascii").split()
    if not names:
        raise ValueError(f"empty case list {path}")
    return names


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def ascii_path(path):
    s = str(Path(path).resolve())
    if not s.isascii() or " " in s:
        raise SystemExit(f"non-ASCII or space in path (Vivado 2018.3 breaks): {s}")
    return s.replace("\\", "/")


def rel(path):
    return os.path.relpath(Path(path).resolve(), ROOT).replace("\\", "/")


def run(cmd, log, cwd=None, timeout=None):
    """Run a command, tee stdout+stderr to log, return (exit code, text)."""
    log.parent.mkdir(parents=True, exist_ok=True)
    with open(log, "w", encoding="utf-8", errors="replace", newline="\n") as f:
        f.write("COMMAND: " + " ".join(str(c) for c in cmd) + "\n")
        f.flush()
        p = subprocess.run([str(c) for c in cmd], cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           timeout=timeout)
        text = p.stdout.decode("utf-8", "replace").replace("\r\n", "\n")
        f.write(text)
        f.write(f"\nEXIT_CODE: {p.returncode}\n")
    return p.returncode, text


RESULT_RE = re.compile(r"(AX_(?:SIM|HW)_RESULT[^\r\n]*)")


def parse_results(text):
    rows = []
    for line in RESULT_RE.findall(text):
        rows.append(dict(kv.split("=", 1) for kv in line.split()[1:] if "=" in kv))
    return rows


def expected_row(manifest, slot):
    """Expected counters for one run of `slot` under the ROM images in manifest."""
    bad = manifest.get("corrupt") or {}
    want = {"slot_ok": 1, "done": 1, "busy": 0, "pass": 1, "fail": 0, "mismatches": 0,
            "checks": EXPECT_CHECKS, "cycles": EXPECT_CYCLES, "err_ticks": 0, "timeouts": 0,
            "ofifo_miss": 0, "first_fail": 0}
    if bad and bad["slot"] == slot:
        want.update({"pass": 0, "fail": 1, "mismatches": bad["expected_mismatches"],
                     "first_fail": bad["expected_first_fail"]})
    return want


def check_rows(rows, manifest):
    errors = []
    for r in rows:
        slot = int(r["case"])
        got = {k: int(r[k], 16) if k == "first_fail" else int(r[k])
               for k in ("slot_ok", "done", "busy", "pass", "fail", "mismatches", "checks", "cycles",
                         "err_ticks", "timeouts", "ofifo_miss", "first_fail")}
        want = expected_row(manifest, slot)
        diff = {k: (got[k], want[k]) for k in want if got[k] != want[k]}
        if diff:
            errors.append(f"run={r.get('run')} case={slot}: (got, want) {diff}")
    return errors


def tool(path_dir, name):
    p = Path(path_dir) / name
    if not p.exists():
        sys.exit(f"missing tool {p}")
    return p
