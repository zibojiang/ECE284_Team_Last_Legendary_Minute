"""Compare single-request PyTorch timing with a clock-specific RTL projection."""
import argparse
import csv
import json
import math
from pathlib import Path
import statistics
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import verify_packed as evidence
from verify_packed import RESULTS, read, require, base


def latency(cycles, mhz, overhead):
    if not all(math.isfinite(v) for v in (cycles, mhz, overhead)) or cycles <= 0 or mhz <= 0 or overhead < 0:
        raise ValueError("Invalid cycle count, clock rate or overhead")
    return cycles / mhz + overhead


def select(host):
    """Pick the lowest median of each category. Keep device throughput separate."""
    groups = {}
    for row in host["runs"]:
        samples = row["samples_us"]
        require(len(samples) == row["n"] == host["args"]["samples"] * host["args"]["repeats"], "sample count")
        require(all(math.isfinite(x) and x > 0 for x in samples), "sample time")
        require(statistics.median(samples) == row["median_us"] and
                sorted(samples)[math.ceil(.95 * len(samples))-1] == row["p95_us"], "summary statistics")
        require(row["raw_lanes"] == row["relu_lanes"] == 8192 and row["mismatches"] == 0, "wrong values")
        metric = row["metric"]
        calls = host["args"]["event_group"] if metric == "resident_event" else 1
        require(row["calls_per_sample"] == calls, "incorrect timing unit")
        key = row["device"] + "_" + metric
        if key not in groups or row["median_us"] < groups[key]["median_us"]:
            groups[key] = {k: v for k, v in row.items() if k != "samples_us"}
    require(set(groups) == {"cpu_resident_wall", "cuda_resident_wall", "cuda_full_transfer_wall",
                            "cuda_io_wall", "cuda_resident_event"}, "missing timing category")
    return groups


def pooled(directories):
    """Pool equal-sized sessions for each configuration before selecting the fastest."""
    groups = [read(folder / "summary.json") for folder in directories]
    require(len({d["utc"] for d in groups}) == len(groups), "duplicate measurements")
    first = groups[0]
    for data in groups:
        select(data)
        for key in ("script_sha256", "manifest_sha256", "system", "files"):
            require(data[key] == first[key], key)
        require({k:v for k,v in data["args"].items() if k != "tag"} ==
                {k:v for k,v in first["args"].items() if k != "tag"}, "inconsistent timing settings")
    combined = []
    for rows in zip(*(d["runs"] for d in groups), strict=True):
        merged = rows[0].copy()
        for r in rows:
            require(all(r[k] == merged[k] for k in ("layout", "threads", "implementation", "metric", "device")),
                    "unmatched configurations")
        samples = [v for r in rows for v in r["samples_us"]]
        merged.update(n=len(samples), samples_us=samples, median_us=statistics.median(samples),
                      p95_us=sorted(samples)[math.ceil(.95 * len(samples))-1],
                      session_medians_us=[r["median_us"] for r in rows])
        combined.append(merged)
    args = dict(first["args"], repeats=first["args"]["repeats"] * len(groups))
    return dict(first, args=args, runs=combined)


def collect(host_dirs, packed_dir, eight_route="c8", indexed_dir=None):
    host = pooled(host_dirs)
    require(host["script_sha256"] == base.sha256(HERE / "bench_host.py"), "host runner changed")
    fixed = HERE / "vectors/features30_sample0"
    require(host["manifest_sha256"] == base.sha256(fixed / "manifest.json"), "sample manifest changed")
    packed = read(packed_dir / "summary.json")
    require(packed["ok"] and not packed["args"]["raw_output"], "require completed ReLU trials")
    old = read(RESULTS / "local-f30/summary.json")
    require(old["ok"] and old["mode"] == "performance", "reference incomplete")
    fixture = old["fixtures"]["cout512_seed0"]
    for name in ("input.hex", "weight.hex", "raw.hex", "relu.hex"):
        digest = base.sha256(fixed / name)
        require(digest == host["files"][name]["sha256"] == fixture["files"][name]["sha256"], name)
        for job in ("0", "1"):
            require(packed["fixtures"]["512"][job + "/" + name] == digest, name)
    local = next(row for row in old["runs"] if row["variant"] == "local" and row["cores"] == 4)
    routes = {"reference": read(RESULTS / "local-ooc/local/summary.json")}
    rows = [dict(design="reference", cores=4, mode="cold", cycles=local["metrics"]["totals"]["cycles"])]
    indexed = read(indexed_dir / "summary.json") if indexed_dir else None
    if indexed:
        require(indexed["ok"] and not indexed["args"]["raw_output"] and indexed["args"]["indexed"],
                "expected validated indexed core with ReLU output")
        require(indexed["fixtures"]["512"] == packed["fixtures"]["512"], "indexed fixture mismatch")
    for run in sorted(packed["runs"], key=lambda r: r["cores"]):
        if run["channels"] != 512:
            continue
        n = run["cores"]
        key = f"c{n}"
        build, root = packed, packed_dir
        if n == 8 and indexed:
            build, root = indexed, indexed_dir
            run = next(r for r in build["runs"] if r["channels"] == 512 and r["cores"] == 8)
        routes[key] = evidence.route(RESULTS / "packed-ooc" / (eight_route if n == 8 else key), n, build["rtl"])
        folder = root / f"cout512_c{n}"
        counts = evidence.packed.metrics((folder / "simulation.log").read_text(encoding="utf-8"), 64, False)
        for i, mode in enumerate(("cold", "warm")):
            metrics = run[mode]
            require(counts[i] == {k: v for k, v in metrics.items() if k != "checks"}, mode)
            for kind, name in (("raw", "raw.hex"), ("host", "relu.hex")):
                chk = base.check_readback(folder / str(i) / f"{kind}_readback.txt", fixed / name, 64)
                require(chk == metrics["checks"][kind], "readback changed")
            rows.append(dict(design=key, cores=n, mode=mode, cycles=metrics["cycles"]))
    require({r["cores"] for r in rows[1:]} == {4, 8} and len(rows) == 5, "need both core counts")
    timing = {k: item["timing80_ns"] if item.get("timing80_met") and item["timing_ns"]["wns"] < 0
              else item["timing_ns"] for k, item in routes.items()}
    return dict(host=select(host), hardware=rows, timing=timing, system=host["system"], eight_route=eight_route)


def compare(data, mhz, overhead, uncapped=False):
    rows = []
    for design in data["hardware"]:
        t = data["timing"][design["design"]]
        target = 1000 / t["period"]
        frequency = mhz if uncapped else min(mhz, target)
        us = latency(design["cycles"], frequency, overhead)
        valid = t["wns"] >= 0 and t["whs"] >= 0 and frequency <= target
        for label, baseline in data["host"].items():
            # Continuous stream throughput cannot be used as single-request latency.
            if label.endswith("_event"):
                continue
            rows.append(dict(**design, assumed_MHz=frequency, extra_us=overhead, ooc_target_met=valid,
                             projected_us=round(us, 6), metric=label, median_us=baseline["median_us"],
                             baseline_div_projected=round(baseline["median_us"] / us, 6),
                             headroom_us=round(baseline["median_us"] - us, 6)))
    return rows


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--host", type=Path, nargs="+", default=[RESULTS / f"host-f30-v{i}" for i in (1, 2, 3)])
    p.add_argument("--packed", type=Path, default=RESULTS / "packed-v1")
    p.add_argument("--eight-route", choices=["c8", "c8-opt", "c8-idx"], default="c8-idx")
    p.add_argument("--indexed", type=Path, default=RESULTS / "packed-idx")
    p.add_argument("--uncapped", action="store_true", help="allow hypothetical frequencies above the OOC target")
    p.add_argument("--mhz", type=float, default=100, help="upper limit, capped at each OOC target by default")
    p.add_argument("--extra-us", type=float, default=0, help="unmeasured additional FPGA host/board time")
    p.add_argument("--out", type=Path, help="create a fresh folder with JSON, CSV and interactive HTML")
    a = p.parse_args()
    data = collect(a.host, a.packed, a.eight_route, a.indexed if a.eight_route == "c8-idx" else None)
    data["mhz"], data["extra"] = a.mhz, a.extra_us
    data["uncapped"] = a.uncapped
    rows = compare(data, a.mhz, a.extra_us, a.uncapped)
    print("RTL projection only. Ratios >1 favor the accelerator at the assumed clock and overhead.")
    for row in rows:
        if row["metric"].endswith("resident_wall"):
            print(f"{row['design']:9} {row['mode']:4} {row['assumed_MHz']:5g} MHz {row['projected_us']:7.2f} us  "
                  f"{row['metric']:20} {row['baseline_div_projected']:.3f}x  OOC={row['ooc_target_met']}")
    if a.out:
        a.out.mkdir(parents=True, exist_ok=False)
        base.write_json(a.out / "estimates.json", data)
        with (a.out / "estimates.csv").open("w", encoding="utf-8", newline="") as fp:
            writer = csv.DictWriter(fp, fieldnames=rows[0])
            writer.writeheader()
            writer.writerows(rows)
        html = (HERE / "platforms.html.in").read_text(encoding="utf-8")
        payload = json.dumps(data, ensure_ascii=False, allow_nan=False).replace("<", r"\u003c")
        (a.out / "index.html").write_text(html.replace("__DATA__", payload), encoding="utf-8")


if __name__ == "__main__":
    main()
