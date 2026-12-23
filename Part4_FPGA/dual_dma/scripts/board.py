"""Build the bare-metal test, run it on the AX7020 over JTAG and check the result record.

  python -B board.py scan                         list the JTAG devices, change nothing
  python -B board.py sdk    --tag s1              build both programs from work/s1/sys.hdf
  python -B board.py run    --tag s1 --archive board-v1
                                                  plain program, then the one with a corrupted weight
  python -B board.py verify                       reread evidence/board-*

The PL and the program are loaded over JTAG only. No flash is written. Results
are read from DDR by the debugger, the serial port is not used.
"""
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
import re
import shutil
import statistics
import struct
import subprocess
import time

import build
import make_vectors

BASE, ROOT, sha = build.BASE, build.ROOT, build.sha
XSCT = Path("F:/Vivado/SDK/2018.3/bin/xsct.bat")
HW_SERVER = Path("F:/Vivado/Vivado/2018.3/bin/hw_server.bat")
SERIAL = "210512180081"
RUNS, RESULT_BYTES = 100, 16384
HEAD = ("magic state runs run_words id config ticks_per_second corrupt_weight failed_runs values_compared "
        "total_mismatches reserved arm_pll_ctrl io_pll_ctrl arm_clk_ctrl fpga0_clk_ctrl").split()
RUN = ("warm status release output release0 output0 release1 output1 starved0 blocked0 starved1 blocked1 flush_ticks "
       "start_ticks stored_ticks total_ticks received0 received1 mm2s0_status s2mm0_status mm2s1_status s2mm1_status "
       "mismatches first_mismatch").split()
WORDS = len(HEAD) + 2 * RUNS * len(RUN)


def xsct(log, marker, *arguments):
    """Run one XSCT script. Its exit code is not reliable, the marker line is."""
    command = [str(XSCT), *map(str, arguments)]
    result = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                            errors="replace", timeout=900)
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text(json.dumps(command) + "\n" + result.stdout + f"\nEXIT_CODE: {result.returncode}\n", encoding="utf-8", newline="\n")
    if result.returncode or not re.search("^" + marker, result.stdout, re.M) or re.search(r"^ERROR", result.stdout, re.M):
        raise SystemExit(f"XSCT failed, see {log}")
    return result.stdout


def start_server():
    # It ends by itself after 60 idle seconds.
    subprocess.Popen([str(HW_SERVER), "-stcp:127.0.0.1:3121", "-p0", "-I60"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(4)


def sdk(folder):
    source = folder / "src"
    source.mkdir()
    (source / "main.c").write_bytes((BASE / "software/main.c").read_bytes())
    vectors = ROOT / "Part3_Verification/work/dual_dma_rtl" / f"{folder.name}_vectors"
    if vectors.exists():
        shutil.rmtree(vectors)
    vectors.parent.mkdir(parents=True, exist_ok=True)
    build.sim.packed.vectors(vectors, 512, 7)
    (source / "vectors.h").write_text(make_vectors.header(vectors)[0], encoding="ascii", newline="\n")
    shutil.rmtree(vectors)
    xsct(folder / "sdk.log", "SDK_BUILD_COMPLETED", BASE / "scripts/sdk.tcl", folder / "sys.hdf", folder / "sdk", source)


def decode(path):
    data = path.read_bytes()
    if len(data) != 4 * WORDS:
        raise ValueError(f"{path.name}: expected {WORDS} words")
    values = struct.unpack(f"<{WORDS}I", data)
    head = dict(zip(HEAD, values))
    size = len(RUN)
    rows = [dict(zip(RUN, values[len(HEAD) + k * size:len(HEAD) + (k + 1) * size])) for k in range(2 * RUNS)]
    if (head["magic"], head["runs"], head["run_words"], head["id"]) != (0x44444d42, 2 * RUNS, size, 0x44444d41):
        raise ValueError(f"{path.name}: not a finished record")
    return head, rows


def pl_clock(head):
    """PL clock in MHz from the clock registers and the 33.333333 MHz crystal."""
    multiplier = head["io_pll_ctrl"] >> 12 & 0x7f
    if head["fpga0_clk_ctrl"] >> 4 & 3 > 1:
        raise ValueError("FCLK0 does not come from the IO PLL")
    return 33.333333 * multiplier / ((head["fpga0_clk_ctrl"] >> 8 & 0x3f) * (head["fpga0_clk_ctrl"] >> 20 & 0x3f))


def spread(column):
    return dict(min=min(column), median=statistics.median(column), max=max(column))


def evaluate(path, corrupt):
    """Check one record and return its statistics. Times in microseconds."""
    head, rows = decode(path)
    simulated = json.loads((ROOT / "Part3_Verification/multicore/results/dual-dma-v1/summary.json").read_text(encoding="utf-8"))
    wrong = sum(simulated["cases"]["fault_weight_512"]["fault"]["mismatches"]) if corrupt else 0
    failed = 2 * RUNS if corrupt else 0
    if (head["state"] != (3 if corrupt else 2) or head["corrupt_weight"] != int(corrupt) or head["failed_runs"] != failed
            or head["values_compared"] != 2 * RUNS * 2 * RESULT_BYTES // 4 or head["total_mismatches"] != 2 * RUNS * wrong):
        raise ValueError(f"{path.name}: unexpected verdict {head}")
    for k, r in enumerate(rows):
        if (r["warm"] != int(k >= RUNS) or r["status"] != 0x202 or r["mismatches"] != wrong or (r["received0"], r["received1"]) != (RESULT_BYTES,) * 2
                or any(r[f"{c}{n}_status"] & 0x771 or not r[f"{c}{n}_status"] & 2 for c in ("mm2s", "s2mm") for n in (0, 1))
                or r["output"] != max(r["output0"], r["output1"]) or r["release"] != max(r["release0"], r["release1"])):
            raise ValueError(f"{path.name}: run {k} is not as expected: {r}")
    tick = 1e6 / head["ticks_per_second"]
    result = dict(pl_clock_mhz=round(pl_clock(head), 3), ticks_per_second=head["ticks_per_second"], values_compared=head["values_compared"],
                  mismatches_per_run=wrong, failed_runs=head["failed_runs"])
    for name, part, ideal in zip(("cold", "warm"), (rows[:RUNS], rows[RUNS:]), simulated["cases"]["ideal_p2_512"]["runs"]):
        stats = dict(simulated={k: ideal[k] for k in ("release", "output")})
        for key in ("release", "output", "starved0", "blocked0", "starved1", "blocked1"):
            stats[f"{key}_cycles"] = spread([r[key] for r in part])
        for n in (0, 1):                        # cycles beyond the simulation with ideal streams
            stats[f"cluster{n}_extra_cycles"] = {k: spread([r[f"{k}{n}"] - ideal[k] for r in part]) for k in ("release", "output")}
        for key in ("flush", "start", "stored", "total"):
            stats[f"{key}_us"] = {k: round(v * tick, 3) for k, v in spread([r[f"{key}_ticks"] for r in part]).items()}
        stats["invalidate_us"] = {k: round(v * tick, 3) for k, v in spread([r["total_ticks"] - r["stored_ticks"] for r in part]).items()}
        result[name] = stats
    return result


def write_runs(record, target):
    _, rows = decode(record)
    with target.open("w", newline="", encoding="ascii") as f:
        w = csv.DictWriter(f, RUN, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def show(r):
    print(f"PL clock {r['pl_clock_mhz']} MHz, {r['values_compared']} values, {r['failed_runs']} failed runs, {r['mismatches_per_run']} mismatches per run")
    for name in ("cold", "warm"):
        print(f"  {name}: " + ", ".join(f"{k} {v['median']:g} (max {v['max']:g})" for k, v in r[name].items() if "median" in v))
        print(f"        simulated {r[name]['simulated']}, extra output cycles of cluster 0 and 1: "
              + ", ".join("{min:g}..{max:g}".format(**r[name][f"cluster{n}_extra_cycles"]["output"]) for n in (0, 1)))


def verify(target):
    summary = json.loads((target / "summary.json").read_text(encoding="utf-8"))
    if any(sha(target / n) != h for n, h in summary["files"].items()):
        raise ValueError("Changed evidence")
    systems = [json.loads(q.read_text(encoding="utf-8")) for q in (BASE / "evidence").glob("*/summary.json")]
    if (summary["bitstream_sha256"] not in [q.get("bitstream_sha256") for q in systems if q.get("kind") == "system"]
            or summary["main_c_sha256"] != sha(BASE / "software/main.c")):
        raise ValueError("The bitstream or the program is not the archived one")
    for name, corrupt in (("test", False), ("fault", True)):
        if evaluate(target / f"record_{name}.bin", corrupt) != summary[name]:
            raise ValueError("Summary and record disagree")
    return summary


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("action", choices=("scan", "sdk", "run", "verify"))
    p.add_argument("--tag", help="finished system build below work/")
    p.add_argument("--serial", default=SERIAL, help="serial number of the JTAG cable")
    p.add_argument("--archive", metavar="NAME", help="write evidence/NAME")
    p.add_argument("--reuse", metavar="FOLDER", help="evaluate an earlier run below work/<tag>, no board needed")
    a = p.parse_args()
    if a.action == "verify":
        for target in sorted(q.parent for q in (BASE / "evidence").glob("board-*/summary.json")):
            summary = verify(target)
            print(target.name)
            show(summary["test"])
            show(summary["fault"])
        return
    if a.action == "scan":
        start_server()
        print(xsct(BASE / "work/scan.log", "BOARD_FOUND", BASE / "scripts/board.tcl", "scan", a.serial))
        return
    folder = BASE / "work" / (a.tag or p.error("--tag is required"))
    if not (folder / "sys.hdf").is_file():
        p.error("No finished system build with this tag")
    if a.action == "sdk":
        sdk(folder)
        return
    if sha(folder / "src/main.c") != sha(BASE / "software/main.c"):
        p.error("The program was built from another main.c")
    out = folder / (a.reuse or f"board{time.strftime('%H%M%S')}")
    if not a.reuse:
        out.mkdir()
        start_server()
        xsct(out / "scan.log", "BOARD_FOUND", BASE / "scripts/board.tcl", "scan", a.serial)
    report = dict(kind="board", board="ALINX AX7020", cable=a.serial, bitstream_sha256=sha(folder / "sys.bit"), hdf_sha256=sha(folder / "sys.hdf"),
                  main_c_sha256=sha(BASE / "software/main.c"), vectors_sha256=sha(folder / "src/vectors.h"), elf_sha256={})
    for name in ("test", "fault"):
        elf = folder / f"sdk/{name}/Release/{name}.elf"
        report["elf_sha256"][name] = sha(elf)
        if not a.reuse:
            xsct(out / f"run_{name}.log", "BOARD_RUN_COMPLETED", BASE / "scripts/board.tcl", "run", a.serial, folder / "sys.bit", folder / "sys.hdf",
                 folder / "sdk/hw/ps7_init.tcl", elf, out / f"record_{name}.bin", WORDS)
        write_runs(out / f"record_{name}.bin", out / f"runs_{name}.csv")
        report[name] = evaluate(out / f"record_{name}.bin", name == "fault")
        show(report[name])
    if a.archive:
        target = BASE / "evidence" / a.archive
        if target.exists():
            p.error("Choose a fresh evidence name")
        shutil.copytree(out, target)
        shutil.copy2(folder / "sdk.log", target / "sdk.log")
        report["files"] = {q.name: sha(q) for q in sorted(target.iterdir())}
        (target / "summary.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
        verify(target)


if __name__ == "__main__":
    main()
