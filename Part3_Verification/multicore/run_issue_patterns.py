"""Compare uniform and bursty host issue with the same injected stall budget.

Use the existing local-accumulation controller and testbench. The only variant
is the placement of idle clocks in the staged driver's send_host task.
"""

import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
from pathlib import Path
import re
import uuid

import host_issue_model as model
import run_local_accum as bench

base = bench.base
GAP = 3
PERIOD = 128
CORES = (2, 4)
PATTERNS = ((1, 0), (64, 32), (PERIOD, 0), (PERIOD, PERIOD // 2), (PERIOD, PERIOD - 1))


def prepare(directory: Path, period: int, offset: int, tiles: int, iv: Path):
    directory.mkdir()
    rtl, _ = bench.stage(directory)
    tb = directory / "personal/broadcast_perf_tb.v"
    if period > 1:
        # Modify only the copy compiled for this trial. host_transactions
        # counts prior handshakes, not the elapsed time or rejected requests.
        source = tb.read_bytes()
        old = b"for (gap = 0; gap < host_gap; gap = gap + 1)"
        if source.count(old) != 1:
            raise ValueError("Unrecognized host driver")
        total = bench.bc.host_plan(2, tiles, "stream", "resident")["host_transactions"]
        prefix = total // period * period
        delay = (f"(host_transactions >= {prefix} ? host_gap : "
                 f"(host_transactions % {period} == {offset} ? {period} * host_gap : 0))")
        tb.write_bytes(source.replace(old, old.replace(b"host_gap", delay.encode("ascii"))))
    exes = {c: bench.compile_tb(directory, rtl["local"], "local", c, tiles, iv) for c in CORES}
    return exes, base.sha256(tb), {p.name: base.sha256(p) for p in rtl["local"]}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--tag", default="patterns-" + uuid.uuid4().hex[:8])
    p.add_argument("--jobs", type=int, default=4)
    p.add_argument("--iverilog-bin")
    args = p.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,47}", args.tag) or args.jobs < 1:
        p.error("Choose a short run name and at least one worker")
    work = bench.ROOT / "Part3_Verification/work/host_patterns" / args.tag
    out = bench.HERE / "results" / args.tag
    if work.exists() or out.exists():
        p.error("Use a new tag to preserve previous runs")
    work.mkdir(parents=True)
    iv, vvp = (base.find_tool(name, args.iverilog_bin) for name in ("iverilog", "vvp"))
    version = base.run_command([iv, "-V"], work / "version.log", cwd=work, timeout=60)
    vectors = {64: work / "seed7", 512: work / "features30"}
    fixtures = {64: base.generate_fixture(vectors[64], 64, 7),
                512: bench.pinned_vectors(vectors[512])}
    # Correct the legacy fixture generator's 36-position issue schedule.
    fixtures[64]["issued_array_macs"] = fixtures[64]["dense_convolution_macs"]
    base.write_json(vectors[64] / "fixture.json", fixtures[64])
    cases = []
    rtl_hashes = None
    for channels in vectors:
        for period, offset in PATTERNS:
            folder = work / f"ch{channels}_p{period}_offset{offset}"
            bins, tb_hash, rtl = prepare(folder, period, offset, channels // 8, iv)
            if rtl_hashes is not None and rtl != rtl_hashes:
                raise ValueError("RTL changed between issue patterns")
            rtl_hashes = rtl
            for cores in CORES:
                cases.append((channels, period, offset, cores, folder, bins[cores], tb_hash))

    def run(case):
        channels, period, offset, cores, folder, binary, tb_hash = case
        seed = 7 if channels == 64 else 0
        tiles = channels // 8
        r = bench.simulate(("local", channels, seed, cores), binary, vectors[channels],
                           folder, vvp, GAP, False)
        actual = r["metrics"]["totals"]
        model.check(actual, "local", cores, GAP, tiles, period=period, offset=offset)
        expected = model.predict(tiles, cores, GAP, "local", period=period, offset=offset)
        row = dict(channels=channels, period=period, offset=offset, cores=cores,
                   injected_idle=actual["host_gap_cycles"],
                   wait_done=actual["wait_done_cycles"], backpressure=actual["host_backpressure_cycles"],
                   rtl_cycles=actual["cycles"], model_cycles=expected.cycles)
        evidence = dict(row=row, tb_sha256=tb_hash, checks=r["checks"], counters=actual,
                        log_sha256=base.sha256(bench.ROOT / r["directory"] / "simulation.log"))
        return row, evidence

    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        runs = list(pool.map(run, cases))
    for channels in vectors:
        base.verify_fixture(vectors[channels], fixtures[channels])
    out.mkdir(parents=True)
    with (out / "patterns.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(runs[0][0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(row for row, _ in runs)
    base.write_json(out / "evidence.json", {
        "scope": __doc__, "simulator": version.splitlines()[0],
        "timer": "includes injected gaps before the first ALLOC through final RELEASE reset",
        "host_gap": GAP, "input": "Cout64 synthetic seed 7, Cout512 features.30 sample 0",
        "fixture": {k: v["files"] for k, v in fixtures.items()}, "rtl_sha256": rtl_hashes,
        "sources": {p.name: base.sha256(p) for p in (Path(__file__), Path(model.__file__),
                    Path(bench.__file__), Path(bench.bc.__file__), Path(base.__file__))},
        "csv_sha256": base.sha256(out / "patterns.csv"), "runs": [r for _, r in runs],
    })
    print(f"PASS {len(runs)} runs. Evidence in {out}. Logs in {work}")


if __name__ == "__main__":
    main()
