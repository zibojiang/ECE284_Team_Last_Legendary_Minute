"""Run primitive op cases on the unmodified RTL with Icarus Verilog.

The flow of one case: read the case files, build the control program
(schedule.build_program), check it against the control-level model
(schedule.check_program), let the testbench alpha/nlp/tb/nlp_matmul_tb.v play it
on hardware/rtl/core.v, read the captured PMEM words back and compare them with
the expected result of the case. The comparison is done here, in Python; the
testbench only plays and records.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np

from . import hwio
from . import primitive as P
from . import schedule as S

REPO = Path(__file__).resolve().parents[3]
RTL_FILES = (
    "hardware/rtl/core.v",
    "hardware/rtl/corelet.v",
    "hardware/rtl/array/mac_array.v",
    "hardware/rtl/buffers/fifo_sync.v",
    "hardware/rtl/buffers/l0.v",
    "hardware/rtl/buffers/ofifo.v",
    "hardware/rtl/memory/sram_32b_w2048.v",
    "hardware/rtl/memory/sram_128b_w2048.v",
    "hardware/rtl/pe/mac.v",
    "hardware/rtl/pe/mac_tile.v",
    "hardware/rtl/sfu/sfu.v",
)
TESTBENCH = "alpha/nlp/tb/nlp_matmul_tb.v"
TB_FIELDS_ZERO = ("error", "ofifo_valid", "array_busy", "l0_ready", "l0_full")


def _git(*args: str) -> Optional[subprocess.CompletedProcess]:
    try:
        return subprocess.run(["git", *args], cwd=REPO, text=True,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except OSError:
        return None


def _git_text(*args: str) -> Optional[str]:
    done = _git(*args)
    return done.stdout.strip() if done is not None and done.returncode == 0 else None


def _sha256(*paths: Any) -> str:
    digest = hashlib.sha256()
    for path in paths:
        digest.update(Path(path).read_bytes())
    return digest.hexdigest()


def source_digest() -> str:
    """One hash over everything that is simulated: the RTL files and the testbench."""
    return _sha256(*[REPO / rel for rel in RTL_FILES], REPO / TESTBENCH)


def case_digest(case_dir: Any) -> str:
    """Hash of the five files of an op case."""
    case_dir = Path(case_dir)
    return _sha256(*[case_dir / name for name in
                     ("op.json", "input.txt", "weight.txt", "const.txt", "psum.txt")])


def program_digest(program: S.Program) -> str:
    """Hash of the control words that the testbench plays."""
    return hashlib.sha256(chr(10).join(program.lines()).encode("ascii")).hexdigest()


def rtl_fingerprint() -> Dict[str, Any]:
    """Identity of the RTL that is simulated: file hashes and Git state.

    ``unmodified``: hardware/rtl has no difference to HEAD and no untracked
    file. ``identical_to_origin_main``: hardware/rtl equals the course design
    on origin/main. Both are None when Git cannot answer, never True by default.
    """
    status = _git_text("status", "--porcelain", "--", "hardware/rtl")
    versus_main = _git("diff", "--quiet", "origin/main", "--", "hardware/rtl")
    return {
        "head": _git_text("rev-parse", "HEAD"),
        "rtl_last_commit": _git_text("log", "-1", "--format=%H", "--", "hardware/rtl"),
        "origin_main": _git_text("rev-parse", "origin/main"),
        "unmodified": None if status is None else status == "",
        "identical_to_origin_main": (None if versus_main is None or versus_main.returncode not in (0, 1)
                                     else versus_main.returncode == 0),
        "sha256": {rel: _sha256(REPO / rel) for rel in RTL_FILES},
        "testbench_sha256": _sha256(REPO / TESTBENCH),
        "source_digest": source_digest(),
    }


def compile_testbench(out_dir: Any) -> Path:
    """Compile the testbench with the RTL sources; returns the vvp file."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    vvp = out_dir / "nlp_matmul_tb.vvp"
    command = ["iverilog", "-g2005", "-Wall", "-I", "hardware/rtl", "-s", "nlp_matmul_tb",
               "-o", str(vvp), *RTL_FILES, TESTBENCH]
    done = subprocess.run(command, cwd=REPO, text=True,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    (out_dir / "compile.log").write_text(done.stdout, encoding="utf-8")
    if done.returncode != 0:
        raise RuntimeError("iverilog failed:\n" + done.stdout)
    return vvp


def run_program(vvp: Any, program: S.Program, work_dir: Any, trace: bool = False,
                keep_program: bool = False, timeout: float = 7200.0) -> Dict[str, Any]:
    """Play one control program on the RTL; returns testbench fields and captures."""
    work_dir = Path(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)
    program_path = work_dir / "program.hex"
    capture_path = work_dir / "capture.hex"
    hwio.write_text_lines(program_path, program.lines())
    command = ["vvp", "-N", str(Path(vvp).resolve()),
               "+PROGRAM=" + program_path.resolve().as_posix(),
               "+CAPTURE=" + capture_path.resolve().as_posix()]
    if trace:
        command.append("+TRACE=" + (work_dir / "trace.txt").resolve().as_posix())
    start = time.time()
    done = subprocess.run(command, cwd=REPO, text=True, timeout=timeout,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    seconds = time.time() - start
    (work_dir / "sim.log").write_text(done.stdout, encoding="utf-8")
    fields = hwio.parse_tb_result(done.stdout)
    words, bad = (hwio.read_capture_file(capture_path) if capture_path.exists()
                  else (np.zeros((0, P.LANES), dtype=np.int64), []))
    if not keep_program:
        program_path.unlink()
    return {"tb": fields, "words": words, "bad_words": bad, "seconds": seconds,
            "returncode": done.returncode}


def run_case(vvp: Any, case_dir: Any, out_dir: Any, trace: bool = False,
             keep_program: bool = False, mem_words: int = S.MEM_WORDS) -> Dict[str, Any]:
    """Simulate one op case; writes actual.txt and result.json into out_dir."""
    out_dir = Path(out_dir)
    for stale in ("result.json", "actual.txt", "capture.hex", "sim.log"):
        if (out_dir / stale).exists():          # never leave the outputs of an earlier run
            (out_dir / stale).unlink()
    case = P.read_case(case_dir)
    program = S.build_program(case.x, case.w, case.c, case.relu, mem_words=mem_words)
    occupancy = S.check_program(program)
    fingerprint = {"case": case_digest(case_dir), "program": program_digest(program),
                   "sources": source_digest()}
    sim = run_program(vvp, program, out_dir, trace=trace, keep_program=keep_program)
    tb = sim["tb"]
    expected_words = int(program.capture_map.shape[0])
    reasons: List[str] = []
    if not tb:
        reasons.append("the simulation did not report a result line")
    if tb.get("cycles") != program.cycles:
        reasons.append("the testbench played %s of %d cycles" % (tb.get("cycles"), program.cycles))
    for name in TB_FIELDS_ZERO:
        if tb.get(name) != 0:
            reasons.append("%s is %s at the end" % (name, tb.get(name)))
    if sim["bad_words"]:
        reasons.append("%d captured words contain X or Z" % len(sim["bad_words"]))
    mismatches = pad_nonzero = -1
    if sim["words"].shape[0] != expected_words:
        reasons.append("captured %d of %d words" % (sim["words"].shape[0], expected_words))
    else:
        full = program.unpack_captures(sim["words"])
        actual = full[:, :case.d_out]
        mismatches = int((actual != case.y).sum())
        pad_nonzero = int(np.count_nonzero(full[:, case.d_out:]))
        hwio.write_int_lines(out_dir / "actual.txt", actual)
        if mismatches:
            reasons.append("%d of %d results differ from the reference" % (mismatches, actual.size))
        if pad_nonzero:
            reasons.append("%d padded outputs are not zero" % pad_nonzero)
    result = {
        "name": case.name, "kind": case.kind, "pass": not reasons, "reasons": reasons,
        "positions": case.positions, "d_in": case.d_in, "d_out": case.d_out,
        "relu": bool(case.relu), "cycles": program.cycles,
        "results": int(case.y.size) if mismatches >= 0 else 0,      # values really compared
        "mismatches": mismatches, "padded_nonzero": pad_nonzero, "testbench": tb,
        "fingerprint": fingerprint,
        "occupancy": occupancy, "schedule": program.info,
        "sim_seconds": round(sim["seconds"], 3),
    }
    (out_dir / "result.json").write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    return result


def expected_fingerprint(case_dir: Any, mem_words: int = S.MEM_WORDS) -> Dict[str, str]:
    """Fingerprint a result of this case must carry to be valid for the current sources."""
    case = P.read_case(case_dir)
    program = S.build_program(case.x, case.w, case.c, case.relu, mem_words=mem_words)
    return {"case": case_digest(case_dir), "program": program_digest(program),
            "sources": source_digest()}
