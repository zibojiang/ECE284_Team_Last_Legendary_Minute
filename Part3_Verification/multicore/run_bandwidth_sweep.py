"""Paired VGG16 features.30 host-issue sensitivity experiment.

Run from the repository root with Python 3.10+ and Icarus on PATH.
Each gap inserts idle clocks before every host transaction, including control
and result reads. This measures a shared issue port, not physical DDR bandwidth.
"""

import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
from pathlib import Path
import re
import uuid

import run_local_accum as bench

base = bench.base
CORES = (1, 2, 4)
GAPS = (0, 1, 2, 3, 4, 8)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--tag", default="issue-" + uuid.uuid4().hex[:8])
    p.add_argument("--jobs", type=int, default=4)
    p.add_argument("--iverilog-bin")
    args = p.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,47}", args.tag) or args.jobs < 1:
        p.error("Use a short alphanumeric run name and at least one worker")
    work = bench.ROOT / "Part3_Verification/work/host_issue" / args.tag
    out = bench.HERE / "results" / args.tag
    if work.exists() or out.exists():
        p.error("Use a new tag to preserve previous runs")
    work.mkdir(parents=True)
    iv, vvp = (base.find_tool(tool, args.iverilog_bin) for tool in ("iverilog", "vvp"))
    version = base.run_command([iv, "-V"], work / "version.log", cwd=work, timeout=60)
    vectors = work / "sample0"
    fixture = bench.pinned_vectors(vectors)
    rtl, _ = bench.stage(work)
    tb = work / "personal/broadcast_perf_tb.v"
    paths = {tb, *rtl["local"], *rtl["fused"], Path(__file__).resolve(),
             Path(bench.__file__), Path(bench.bc.__file__), Path(bench.bc.fused.__file__),
             Path(base.__file__)}
    hashes = {base.relative(path): base.sha256(path) for path in sorted(paths)}
    jobs = [(variant, 512, 0, cores) for cores in CORES for variant in bench.VARIANTS]
    binaries = {j: bench.compile_tb(work, rtl[j[0]], j[0], j[3], 64, iv) for j in jobs}
    for gap in GAPS:
        (work / f"gap{gap}").mkdir()

    def run(case):
        gap, job = case
        data = bench.simulate(job, binaries[job], vectors, work / f"gap{gap}", vvp, gap, False)
        return gap, job, data

    records = {g: {} for g in GAPS}
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        for gap, job, data in pool.map(run, [(g, j) for g in GAPS for j in jobs]):
            records[gap][job] = data
    base.verify_fixture(vectors, fixture)
    if any(base.sha256(bench.ROOT / k) != v for k, v in hashes.items()):
        raise ValueError("Experiment inputs changed while running")
    pairs = []
    for gap, rows in records.items():
        for pair in bench.compare(rows, {}, {}):
            tx = pair["host_transactions"]
            bound = (gap + 1) * tx
            if tx != 5860 or pair["issued_macs"] != 589824:
                raise ValueError("Unexpected workload or command count")
            if min(pair["local_resident"], pair["fused_resident"]) < bound:
                raise ValueError("A run is below the host issue lower bound")
            pairs.append(dict(gap=gap, cores=pair["cores"], transactions=tx,
                              issue_floor=bound, pmem_cycles=pair["fused_resident"],
                              local_cycles=pair["local_resident"],
                              pmem_over_local=round(pair["local_speedup"], 6),
                              local_vs_one_core=round(pair["scaling"], 6),
                              mismatches=pair["mismatches"]))
    out.mkdir(parents=True)
    with (out / "pairs.csv").open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(pairs[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(pairs)
    base.write_json(out / "evidence.json", {
        "scope": __doc__, "simulator": version.splitlines()[0],
        "timer": "first ALLOC through last RELEASE reset, resident inputs, stream host",
        "source_sha256": hashes, "fixture": fixture["files"],
        "pairs_sha256": base.sha256(out / "pairs.csv"),
        "runs": [dict(gap=gap, variant=j[0], cores=j[3],
                      counters=r["metrics"]["totals"], checks=r["checks"],
                      log_sha256=base.sha256(bench.ROOT / r["directory"] / "simulation.log"))
                 for gap, rows in records.items() for j, r in rows.items()]
    })
    print(f"PASS {len(pairs)} pairs. Evidence in {out}. Logs and readbacks in {work}")


if __name__ == "__main__":
    main()
