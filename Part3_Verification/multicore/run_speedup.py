#!/usr/bin/env python3
"""Compare the multicore designs with the pipelined single-core baseline on the same convolutions.

The baseline is Part2_RTL/designs/pipelined, which accepts one input vector per cycle. It computes eight output
channels per pass, so this runner splits a multicore fixture into eight-channel tiles, writes each tile in the course
text format, runs the unmodified pipelined testbench on it, and adds the cycles. The inputs, weights and expected
outputs are the files behind the archived multicore runs, checked by SHA-256. Every design here uses 32-bit psums.
The multicore cycle counts are read from their archived summaries.

The baseline runs in three settings, which launch different numbers of input vectors per tile:
  pipelined        324, every input position for every kernel position
  pipelined_skip1  144, only the vectors whose results are used. The multicore designs launch the same 144.
  pipelined_skip2  100, zero-padding vectors are left out as well. This is the fastest single-core setting.
The speedup column is relative to pipelined_skip2, so it is conservative: the single core has less work to do. The
other two columns are relative to the same vectors (skip1) and to the plain schedule (skip0).

Two windows are reported for the baseline:
  stages1to7  the count quoted elsewhere for this design. It includes the initial reset, not the final read-out.
  matched     the multicore window: from the first host write to the read-out of the last output word.
The multicore counts always include the read-out, so speedups from stages1to7 are slightly conservative.

--verify TAG recomputes an archived result from its logs without a simulator.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import sys
import uuid

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import run_local_accum as local

base = local.base
ROOT = base.ROOT
RESULTS = HERE / "results"
PROBE = HERE / "tb/window_probe.v"
FILELIST = ROOT / "Part2_RTL/designs/pipelined/filelists/core.f"
BENCH = ROOT / "Part3_Verification/pipelined/tb/core_tb_pipelined.v"
VARIANTS = {"pipelined": [], "pipelined_skip1": ["+skip=1"], "pipelined_skip2": ["+skip=2"]}
WORKLOADS = {"synthetic64": 8, "features30": 64}   # name -> tiles
PIXELS, READS_PER_WORD = 16, 2                      # the TB reads the accumulated and the ReLU word of every pixel
BAD = ("CORE_TB_FAIL", "MISMATCH", "FILE_ERROR", "WATCHDOG", "Data ERROR")


def lf_sha256(path):
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def sources(filelist):
    lines = (line.strip() for line in filelist.read_text(encoding="utf-8").splitlines())
    return [ROOT / line for line in lines if line and not line.startswith("#")]


def words(path):
    return [int(word, 16) for word in path.read_text(encoding="ascii").split()]


def write_tile(vectors, tile, folder):
    """Course format: one binary word per line, lane 0 rightmost, 32-bit psum lanes."""
    folder.mkdir(parents=True)
    addresses = [(ky * 3 + kx) * 36 + (y + ky) * 6 + x + kx
                 for y in range(4) for x in range(4) for ky in range(3) for kx in range(3)]
    parts = (("input.txt", words(vectors / "input.hex"), 32),
             ("weight.txt", words(vectors / "weight.hex")[tile * 72:tile * 72 + 72], 32),
             ("psum.txt", words(vectors / "relu.hex")[tile * PIXELS:(tile + 1) * PIXELS], 256),
             ("acc_address.txt", addresses, 11))
    for name, values, width in parts:
        (folder / name).write_text("".join(f"{value:0{width}b}\n" for value in values), encoding="ascii", newline="\n")


def parse(text):
    """Return both windows for one tile. Any reported error, or an unexpected window, is rejected."""
    done = re.search(r"^CORE_TB_PASS errors=0 checks=64 ", text, re.M)
    if not done or any(marker in text for marker in BAD):
        raise ValueError("The testbench did not report a clean PASS with 64 checks")
    fields = {k: int(v) for k, v in re.findall(r"(\w+)=(\d+)", re.search(r"^CORE_TB_CYCLES .*$", text, re.M)[0])}
    first, vectors = (int(re.search(rf"^WINDOW_PROBE {name}=(\d+)$", text, re.M)[1]) for name in ("first_write", "vectors"))
    # readback covers both stored regions; the last count is sampled one edge late.
    per_word, rest = divmod(fields["readback"] - 1, READS_PER_WORD * PIXELS)
    if rest or fields["raw_check"]:
        raise ValueError("Unexpected read-back or intermediate checks in the log")
    stages = fields["stages1to5"] + fields["stage6"] + fields["stage7"]
    return {"vectors": vectors, "stages1to7": stages, "matched": stages - (first - 1) + PIXELS * per_word}


def split_log(text):
    parts = re.split(r"^=== tile (\d+) ===\n", text, flags=re.M)[1:]
    return {int(tile): body for tile, body in zip(parts[::2], parts[1::2])}


def total(text, tiles):
    logs = split_log(text)
    if sorted(logs) != list(range(tiles)):
        raise ValueError(f"Expected logs for {tiles} tiles, found {sorted(logs)}")
    counts = [parse(logs[tile]) for tile in range(tiles)]
    if any(count != counts[0] for count in counts):
        raise ValueError("Cycle count depends on the data")
    return {"tiles": tiles, "per_tile": counts[0], **{key: tiles * counts[0][key] for key in counts[0]}}


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def multicore(workload, hashes):
    """Archived multicore cycles for exactly these inputs, weights and expected outputs."""
    def same(files):
        return all((files[name]["sha256"] if isinstance(files[name], dict) else files[name]) == digest
                   for name, digest in hashes.items())

    rows = []
    synthetic = workload == "synthetic64"
    runs, fixture = (("local-v1", "cout64_seed7") if synthetic else ("local-f30", "cout512_seed0"))
    summary = read_json(RESULTS / runs / "summary.json")
    if not summary["ok"] or not same(summary["fixtures"][fixture]["files"]):
        raise ValueError(f"{runs} used different vectors")
    for row in summary["runs"]:
        if row["variant"] == "local" and row["channels"] == (64 if synthetic else 512) and row["seed"] == (7 if synthetic else 0):
            count = row["metrics"]["totals"]
            rows.append(("multicore, local accumulation", row["cores"], count["cycles"], count["execute_commands"], runs))
    for runs, cores in (("packed-v1", 4), ("packed-idx", 8)):
        summary = read_json(RESULTS / runs / "summary.json")
        channels = "64" if synthetic else "512"
        first = {name[2:]: digest for name, digest in summary["fixtures"][channels].items() if name.startswith("0/")}
        if not summary["ok"] or not same(first):
            raise ValueError(f"{runs} used different vectors")
        for row in summary["runs"]:
            if row["channels"] == int(channels) and row["cores"] == cores:
                rows.append(("multicore, 64-bit weight writes", cores, row["cold"]["cycles"], row["cold"]["executes"], runs))
    if not synthetic:
        summary = read_json(RESULTS / "local-split-v1/summary.json")
        if not summary["ok"] or not same(summary["fixture"]["files"]):
            raise ValueError("local-split-v1 used different vectors")
        rows.append(("multicore, local accumulation, 8 jobs", 4, summary["cycles"]["local"], None, "local-split-v1"))
    return sorted(rows, key=lambda row: (-row[2], row[1]))


def compare(workload, measured, hashes):
    plain, used, fastest = (measured[name] for name in VARIANTS)
    rows = [(name, 1, count["stages1to7"], count["matched"], count["vectors"], "this run") for name, count in measured.items()]
    rows += [(design, cores, cycles, cycles, vectors, run) for design, cores, cycles, vectors, run in multicore(workload, hashes)]
    return [{"workload": workload, "design": design, "cores": cores, "vectors": vectors, "cycles": cycles,
             "cycles_matched_window": matched, "speedup": fastest["stages1to7"] / cycles,
             "speedup_matched_window": fastest["matched"] / matched, "speedup_vs_skip1": used["stages1to7"] / cycles,
             "speedup_vs_skip0": plain["stages1to7"] / cycles, "source": source}
            for design, cores, cycles, matched, vectors, source in rows]


def evaluate(folder, hashes):
    measured, rows = {}, []
    for workload, tiles in WORKLOADS.items():
        measured[workload] = {variant: total((folder / "logs" / f"{workload}_{variant}.log").read_text(encoding="utf-8"),
                                             tiles) for variant in VARIANTS}
        rows += compare(workload, measured[workload], hashes[workload])
    return measured, rows


def verify(tag):
    folder = RESULTS / tag
    summary = read_json(folder / "summary.json")
    measured, rows = evaluate(folder, summary["vectors"])
    if measured != summary["measured"] or rows != summary["comparison"] or not summary["ok"]:
        raise ValueError(f"{tag} does not match its logs")
    with (folder / "comparison.csv").open(encoding="utf-8", newline="") as stream:
        if [row["cycles"] for row in csv.DictReader(stream)] != [str(row["cycles"]) for row in rows]:
            raise ValueError(f"{tag}/comparison.csv differs from the summary")
    return rows


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--tag", default="speedup-" + uuid.uuid4().hex[:6])
    parser.add_argument("--jobs", type=int, default=2)
    parser.add_argument("--iverilog-bin")
    parser.add_argument("--verify", metavar="TAG", help="recheck an archived result and exit")
    args = parser.parse_args(argv)
    if args.verify:
        for row in verify(args.verify):
            print(f"{row['workload']:12s} {row['design']:37s} {row['cores']} core {row['cycles']:6d} {row['speedup']:6.2f}x"
                  f"  same vectors {row['speedup_vs_skip1']:6.2f}x  plain {row['speedup_vs_skip0']:6.2f}x")
        return 0
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,56}", args.tag) or args.jobs < 1:
        parser.error("Use a simple tag and at least one worker")
    work, evidence = ROOT / "Part3_Verification/work/speedup" / args.tag, RESULTS / args.tag
    if work.exists() or evidence.exists():
        parser.error("Choose a new tag to preserve existing results")
    work.mkdir(parents=True)
    (evidence / "logs").mkdir(parents=True)
    iverilog, vvp = (base.find_tool(name, args.iverilog_bin) for name in ("iverilog", "vvp"))
    version = base.run_command([iverilog, "-V"], work / "version.log", cwd=work, timeout=60).splitlines()[0]
    vectors = {"synthetic64": work / "synthetic64", "features30": work / "features30"}
    base.generate_fixture(vectors["synthetic64"], 64, 7)
    local.pinned_vectors(vectors["features30"])
    hashes = {name: {file: base.sha256(path / file) for file in ("input.hex", "weight.hex", "raw.hex", "relu.hex")}
              for name, path in vectors.items()}
    program, files = work / "pipelined.vvp", [*sources(FILELIST), BENCH, PROBE]
    if base.run_command([iverilog, "-DCORE_TB_NO_VCD", "-s", "core_tb", "-s", "window_probe", "-o", program, *files],
                        work / "compile.log", cwd=work, timeout=120).strip():
        raise ValueError("Unexpected compiler message")
    compiled = {base.relative(path): lf_sha256(path) for path in files}

    def simulate(job):
        workload, variant, tile = job
        folder = work / "tiles" / workload / f"{tile:02d}"
        run = folder / variant
        run.mkdir()
        return base.run_command([vvp, "-N", program, *VARIANTS[variant]], run / "simulation.log", cwd=run, timeout=600)

    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        for workload, tiles in WORKLOADS.items():
            for tile in range(tiles):
                # The testbench reads ../datafiles/ relative to its run directory.
                write_tile(vectors[workload], tile, work / "tiles" / workload / f"{tile:02d}" / "datafiles")
            for variant in VARIANTS:
                logs = pool.map(simulate, [(workload, variant, tile) for tile in range(tiles)])
                text = "".join(f"=== tile {tile} ===\n{log.rstrip()}\n" for tile, log in enumerate(logs))
                (evidence / "logs" / f"{workload}_{variant}.log").write_text(text, encoding="utf-8", newline="\n")
                print(f"PASS {workload} {variant} {total(text, tiles)}", flush=True)
    measured, rows = evaluate(evidence, hashes)
    summary = {"ok": True, "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
               "scope": "RTL simulation cycles at equal clock frequency. No board measurement.",
               "psum_bits": 32, "simulator": version, "vectors": hashes, "sources_lf_sha256": compiled,
               "runner_lf_sha256": lf_sha256(Path(__file__)), "measured": measured, "comparison": rows}
    base.write_json(evidence / "summary.json", summary)
    with (evidence / "comparison.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    verify(args.tag)
    print(f"PASS results at {base.relative(evidence)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
