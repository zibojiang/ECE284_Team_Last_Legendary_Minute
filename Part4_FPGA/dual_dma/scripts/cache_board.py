"""Compare ways to make the DMA results readable by the CPU on the AX7020.

  python -B cache_board.py sdk    --tag y1                      build software/cache_test.c for work/y1
  python -B cache_board.py run    --tag y1 --archive cache-v1   plain program, then the one with a corrupted weight
  python -B cache_board.py verify                               reread evidence/cache-*

Needs a finished system build (build.py system). The bitstream and the program
are loaded over JTAG only, as in board.py. Results are read from DDR by the
debugger.
"""
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
import shutil
import statistics
import struct
import time

import board
from board import BASE, ROOT, build, sha, spread

SOURCES = ("cache_test.c", "cache.h")
RUNS, SAMPLES, RESULT_BYTES = 100, 16, 16384
STRATEGIES = ("none", "bsp", "uncached", "overlap")
MICROS = "bsp_invalidate drop map read_plain read_ahead read_fast read_l2 read_uncached".split()
HEAD = ("magic state strategies runs run_words id config ticks_per_second corrupt_weight reference_sum failed_runs "
        "unprotected_clean micro_errors l2_id midr reserved arm_pll_ctrl io_pll_ctrl arm_clk_ctrl fpga0_clk_ctrl").split()
RUN = ("strategy warm status release output starved0 blocked0 starved1 blocked1 clean_ticks start_ticks mapped_ticks "
       "dropped_ticks stored_ticks readable_ticks consumed_ticks received0 received1 mm2s0_status s2mm0_status "
       "mm2s1_status s2mm1_status mismatches stale sum").split()
WORDS = len(HEAD) + len(MICROS) * SAMPLES + len(STRATEGIES) * 2 * RUNS * len(RUN)
TIMES = ("clean", "start", "mapped", "dropped", "stored", "readable", "consumed")


def sdk(folder):
    source, workspace = folder / "src_cache", folder / "sdk_cache"
    for path in (source, workspace):            # both are written by this script only
        if path.exists():
            shutil.rmtree(path)
    source.mkdir()
    for name in SOURCES:
        (source / name).write_bytes((BASE / "software" / name).read_bytes())
    vectors = ROOT / "Part3_Verification/work/dual_dma_rtl" / f"{folder.name}_cache_vectors"
    if vectors.exists():
        shutil.rmtree(vectors)
    vectors.parent.mkdir(parents=True, exist_ok=True)
    build.sim.packed.vectors(vectors, 512, 7)
    (source / "vectors.h").write_text(board.make_vectors.header(vectors)[0], encoding="ascii", newline="\n")
    shutil.rmtree(vectors)
    board.xsct(folder / "sdk_cache.log", "SDK_BUILD_COMPLETED", BASE / "scripts/sdk.tcl", folder / "sys.hdf", workspace, source)


def decode(path):
    data = path.read_bytes()
    if len(data) != 4 * WORDS:
        raise ValueError(f"{path.name}: expected {WORDS} words")
    values = struct.unpack(f"<{WORDS}I", data)
    head = dict(zip(HEAD, values))
    if ((head["magic"], head["strategies"], head["runs"], head["run_words"], head["id"])
            != (0x44444d43, len(STRATEGIES), 2 * RUNS, len(RUN), 0x44444d41)):
        raise ValueError(f"{path.name}: not a finished record")
    at = len(HEAD)
    micro = {name: list(values[at + k * SAMPLES:at + (k + 1) * SAMPLES]) for k, name in enumerate(MICROS)}
    at += len(MICROS) * SAMPLES
    rows = [dict(zip(RUN, values[at + k * len(RUN):at + (k + 1) * len(RUN)])) for k in range(len(STRATEGIES) * 2 * RUNS)]
    return head, micro, rows


def micros(ticks, column):
    return {k: round(v * 1e6 / ticks, 3) for k, v in spread(column).items()}


def evaluate(path, corrupt):
    """Check one record and return its statistics. Times in microseconds."""
    head, micro, rows = decode(path)
    simulated = json.loads((ROOT / "Part3_Verification/multicore/results/dual-dma-v1/summary.json").read_text(encoding="utf-8"))
    wrong = sum(simulated["cases"]["fault_weight_512"]["fault"]["mismatches"]) if corrupt else 0
    protected = (len(STRATEGIES) - 1) * 2 * RUNS
    if (head["state"] != (3 if corrupt else 2) or head["corrupt_weight"] != int(corrupt) or head["failed_runs"] != (protected if corrupt else 0)
            or head["unprotected_clean"] or head["micro_errors"]):
        raise ValueError(f"{path.name}: unexpected verdict {head}")
    for k, r in enumerate(rows):
        strategy = STRATEGIES[k // (2 * RUNS)]
        good = (r["mismatches"] >= r["stale"] > 0 if strategy == "none" else
                r["mismatches"] == wrong and r["stale"] == 0 and (corrupt or r["sum"] == head["reference_sum"]))
        if (not good or STRATEGIES[r["strategy"]] != strategy or r["warm"] != k // RUNS % 2 or r["status"] != 0x202
                or (r["received0"], r["received1"]) != (RESULT_BYTES,) * 2
                or any(r[f"{c}{n}_status"] & 0x771 or not r[f"{c}{n}_status"] & 2 for c in ("mm2s", "s2mm") for n in (0, 1))):
            raise ValueError(f"{path.name}: run {k} ({strategy}) is not as expected: {r}")
    ticks = head["ticks_per_second"]
    result = dict(pl_clock_mhz=round(board.pl_clock(head), 3), ticks_per_second=ticks, l2_id=f"0x{head['l2_id']:08x}",
                  midr=f"0x{head['midr']:08x}", values_compared=len(rows) * 2 * RESULT_BYTES // 4, mismatches_per_run=wrong,
                  micro={name: micros(ticks, column) for name, column in micro.items()}, strategies={})
    for s, name in enumerate(STRATEGIES):
        for w, mode in enumerate(("cold", "warm")):
            part = rows[(2 * s + w) * RUNS:(2 * s + w + 1) * RUNS]
            ideal = simulated["cases"]["ideal_p2_512"]["runs"][w]
            stats = {f"{t}_us": micros(ticks, [r[f"{t}_ticks"] for r in part]) for t in TIMES}
            stats["maintenance_us"] = micros(ticks, [r["readable_ticks"] - r["stored_ticks"] for r in part])
            stats["read_us"] = micros(ticks, [r["consumed_ticks"] - r["readable_ticks"] for r in part])
            stats["extra_output_cycles"] = spread([r["output"] - ideal["output"] for r in part])
            stats["stale"] = spread([r["stale"] for r in part])
            result["strategies"][f"{name}_{mode}"] = stats
    return result


def write_runs(record, target):
    _, _, rows = decode(record)
    with target.open("w", newline="", encoding="ascii") as f:
        w = csv.DictWriter(f, RUN, lineterminator="\n")
        w.writeheader()
        w.writerows(dict(r, strategy=STRATEGIES[r["strategy"]]) for r in rows)


def show(r):
    print(f"PL clock {r['pl_clock_mhz']} MHz, L2 id {r['l2_id']}, {r['values_compared']} values, {r['mismatches_per_run']} mismatches per protected run")
    print("  single costs, median (max) in us: " + ", ".join(f"{k} {v['median']:g} ({v['max']:g})" for k, v in r["micro"].items()))
    print(f"  {'':14}{'dropped':>16}{'stored':>16}{'maintenance':>16}{'readable':>16}{'read':>16}{'consumed':>16}{'stale words':>14}")
    for name, s in r["strategies"].items():
        cells = [f"{s[k]['median']:.2f} ({s[k]['max']:.2f})" for k in ("dropped_us", "stored_us", "maintenance_us", "readable_us", "read_us", "consumed_us")]
        print(f"  {name:14}" + "".join(f"{c:>16}" for c in cells) + f"{s['stale']['min']:>8}-{s['stale']['max']}")


def verify(target):
    summary = json.loads((target / "summary.json").read_text(encoding="utf-8"))
    if any(sha(target / n) != h for n, h in summary["files"].items()):
        raise ValueError("Changed evidence")
    evidence = [json.loads(q.read_text(encoding="utf-8")) for q in (BASE / "evidence").glob("*/summary.json")]
    if summary["bitstream_sha256"] not in [q.get("bitstream_sha256") for q in evidence if q.get("kind") == "system"]:
        raise ValueError("The bitstream is not an archived one")
    if summary["vectors_sha256"] not in [q["vectors_sha256"] for q in evidence if q.get("kind") == "board"]:
        raise ValueError("Not the vectors of the board test")
    if summary["source_sha256"] != {n: sha(BASE / "software" / n) for n in SOURCES}:
        raise ValueError("The program was changed after the run")
    for name, corrupt in (("test", False), ("fault", True)):
        if evaluate(target / f"record_{name}.bin", corrupt) != summary[name]:
            raise ValueError("Summary and record disagree")
    return summary


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("action", choices=("sdk", "run", "verify"))
    p.add_argument("--tag", help="finished system build below work/")
    p.add_argument("--serial", default=board.SERIAL, help="serial number of the JTAG cable")
    p.add_argument("--archive", metavar="NAME", help="write evidence/NAME")
    a = p.parse_args()
    if a.action == "verify":
        for target in sorted(q.parent for q in (BASE / "evidence").glob("cache-*/summary.json")):
            summary = verify(target)
            print(target.name)
            show(summary["test"])
            show(summary["fault"])
        return
    folder = BASE / "work" / (a.tag or p.error("--tag is required"))
    if not (folder / "sys.hdf").is_file():
        p.error("No finished system build with this tag")
    if a.action == "sdk":
        sdk(folder)
        return
    if {n: sha(folder / "src_cache" / n) for n in SOURCES} != {n: sha(BASE / "software" / n) for n in SOURCES}:
        p.error("The program was built from other sources, run sdk again")
    out = folder / f"cache{time.strftime('%H%M%S')}"
    out.mkdir()
    board.start_server()
    board.xsct(out / "scan.log", "BOARD_FOUND", BASE / "scripts/board.tcl", "scan", a.serial)
    report = dict(kind="cache", board="ALINX AX7020", cable=a.serial, bitstream_sha256=sha(folder / "sys.bit"), hdf_sha256=sha(folder / "sys.hdf"),
                  source_sha256={n: sha(BASE / "software" / n) for n in SOURCES}, vectors_sha256=sha(folder / "src_cache/vectors.h"), elf_sha256={})
    for name in ("test", "fault"):
        elf = folder / f"sdk_cache/{name}/Release/{name}.elf"
        report["elf_sha256"][name] = sha(elf)
        board.xsct(out / f"run_{name}.log", "BOARD_RUN_COMPLETED", BASE / "scripts/board.tcl", "run", a.serial, folder / "sys.bit", folder / "sys.hdf",
                   folder / "sdk_cache/hw/ps7_init.tcl", elf, out / f"record_{name}.bin", WORDS)
        write_runs(out / f"record_{name}.bin", out / f"runs_{name}.csv")
        report[name] = evaluate(out / f"record_{name}.bin", name == "fault")
        show(report[name])
    if a.archive:
        target = BASE / "evidence" / a.archive
        if target.exists():
            p.error("Choose a fresh evidence name")
        shutil.copytree(out, target)
        shutil.copy2(folder / "sdk_cache.log", target / "sdk.log")
        report["files"] = {q.name: sha(q) for q in sorted(target.iterdir())}
        (target / "summary.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
        verify(target)


if __name__ == "__main__":
    main()
