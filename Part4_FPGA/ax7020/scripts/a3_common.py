"""Shared paths, filelist handling and expectations for the Alpha3 scripts."""
import hashlib
import re
import subprocess
import sys
from pathlib import Path

A3 = Path(__file__).resolve().parents[1]
ROOT = A3.parents[1]
WORK = A3 / "work"
EVIDENCE = A3 / "evidence"
A3_REL = A3.relative_to(ROOT).as_posix()
# Core RTL closure. The pipelined alternative lives in
# Part2_RTL/designs/pipelined/filelists/core.f; a different core also needs
# matching cycle expectations before it can use this baseline self-test gate.
DEFAULT_CORE_FILELIST = "Part2_RTL/filelists/core.f"
A3_RTL = [f"{A3_REL}/rtl/a3_seq.v", f"{A3_REL}/rtl/a3_selftest.v"]
BOARD_RTL = [f"{A3_REL}/rtl/a3_reset_sync.v", f"{A3_REL}/fpga/a3_board_top.v"]
A3_SIM_TB = f"{A3_REL}/sim/tb_a3_selftest.v"
EXPECT_CYCLES = {1: 9681, 0: 8385}   # Part3 core_tb.v CORE_TB_CYCLES total
EXPECT_CHECKS = {1: 420, 0: 64}      # Part3 core_tb.v CORE_TB_PASS checks
# gen_mem.py --corrupt flips fin[s0][5] (4 checks use it) and kij[s0][100] (1 check, inter only)
EXPECT_CORRUPT_MISMATCHES = {1: 5, 0: 4}


def read_filelist(rel):
    """Return the repo-root-relative source paths listed in a filelist."""
    out = []
    for line in (ROOT / rel).read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or line.startswith("//"):
            continue
        out.append(line)
    if not out:
        raise ValueError(f"empty filelist {rel}")
    return out


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def resolve_artifact_path(recorded):
    """Locate a historical build after the directory move; callers verify SHA256."""
    relative = str(recorded).replace("\\", "/")
    old_prefix = "Part6_Alpha/Alpha3_AX7020_OnBoard/"
    if relative.startswith(old_prefix):
        relative = A3_REL + "/" + relative[len(old_prefix):]
    return ROOT / relative


def ascii_path(path):
    s = str(Path(path).resolve())
    if not s.isascii() or " " in s:
        raise SystemExit(f"non-ASCII or space in path (Vivado 2018.3 breaks): {s}")
    return s.replace("\\", "/")


def run(cmd, log, cwd=None, timeout=None):
    """Run a command, tee stdout+stderr to log, return (exit code, text)."""
    log.parent.mkdir(parents=True, exist_ok=True)
    with open(log, "w", encoding="utf-8", errors="replace") as f:
        f.write("COMMAND: " + " ".join(str(c) for c in cmd) + "\n")
        f.flush()
        p = subprocess.run([str(c) for c in cmd], cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           timeout=timeout)
        text = p.stdout.decode("utf-8", "replace")
        f.write(text)
        f.write(f"\nEXIT_CODE: {p.returncode}\n")
    return p.returncode, text


RESULT_RE = re.compile(r"(A3_(?:SIM|HW)_RESULT[^\r\n]*)")


def parse_results(text):
    rows = []
    for line in RESULT_RE.findall(text):
        rows.append(dict(kv.split("=", 1) for kv in line.split()[1:] if "=" in kv))
    return rows


def check_rows(rows, variant):
    """Expected outcome per (sample, inter) for the base or corrupt ROM variant."""
    errors = []
    for r in rows:
        s, m = int(r["sample"]), int(r["inter"])
        got = {k: int(r[k]) for k in ("done", "pass", "fail", "mismatches", "checks", "cycles", "watchdog")}
        bad_sample = variant == "corrupt" and s == 0
        want = {"done": 1, "pass": 0 if bad_sample else 1, "fail": 1 if bad_sample else 0,
                "mismatches": EXPECT_CORRUPT_MISMATCHES[m] if bad_sample else 0,
                "checks": EXPECT_CHECKS[m], "cycles": EXPECT_CYCLES[m], "watchdog": 0}
        diff = {k: (got[k], want[k]) for k in want if got[k] != want[k]}
        if diff:
            errors.append(f"sample={s} inter={m}: (got, want) {diff}")
    return errors


def tool(path_dir, name):
    p = Path(path_dir) / name
    if not p.exists():
        sys.exit(f"missing tool {p}")
    return p
