"""Evaluate the trained features.30 fixture in eight matched 64-output jobs.

Retain the original direct-command testbench, which accepts only 4 or 8 tiles.
Simulate the optimized DUT with the same job boundaries and a fresh input load
per job. The sum of measured cycles is serial even when simulators run in parallel.
"""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import argparse
import json
import re
import uuid

import run_local_accum as local

base = local.base
HERE = local.HERE
ROOT = local.ROOT


def split_vectors(source, dest, index):
    """Contiguous output channels are already adjacent, in 8-channel blocks."""
    dest.mkdir()
    files = {}
    for name, stride in (("input", 36), ("weight", 576), ("raw", 128), ("relu", 128)):
        path = dest / (name + ".hex")
        words = (source / path.name).read_bytes().splitlines(keepends=True)
        start = 0 if name == "input" else index * stride
        selected = words[start:start + stride]
        if len(selected) != stride:
            raise ValueError(f"Incomplete job {index} {name}")
        path.write_bytes(b"".join(selected))
        files[path.name] = {"words": stride, "sha256": base.sha256(path)}
    return {"files": files, "first_channel": index * 64, "last_channel": index * 64 + 63}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tag", default="local-split-" + uuid.uuid4().hex[:6])
    parser.add_argument("--jobs", type=int, default=2)
    parser.add_argument("--iverilog-bin")
    args = parser.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,56}", args.tag) or args.jobs < 1:
        parser.error("Use a safe tag and at least one worker")
    work = ROOT / "Part3_Verification/work/local_accum" / args.tag
    out = HERE / "results" / args.tag
    if work.exists() or out.exists():
        parser.error("Choose a new tag")
    out.mkdir(parents=True)
    work.mkdir(parents=True)
    original, changed = work / "direct", work / "new"
    original.mkdir()
    changed.mkdir()
    iv, vvp = (base.find_tool(name, args.iverilog_bin) for name in ("iverilog", "vvp"))
    version = base.run_command([iv, "-V"], work / "version.log", cwd=work, timeout=60).splitlines()[0]
    direct, reference = base.stage_sources(original)
    sources, new = local.stage(changed)
    archive = local.bc.fused.DEFAULT_LEGACY
    baseline = json.loads(archive.read_text(encoding="utf-8"))["source"]
    for key in ("testbench_sha256", "runner_sha256"):
        if reference[key] != baseline[key]:
            raise ValueError(f"Direct control {key} differs from the archived benchmark")
    if sorted(reference["compiled_rtl_sha256"].values()) != sorted(baseline["compiled_rtl_sha256"].values()):
        raise ValueError("Direct RTL differs from the archived benchmark")
    executable = work / "direct.vvp"
    text = base.run_command([iv, "-g2012", "-Wall", "-s", "multicore_perf_tb",
                             "-Pmulticore_perf_tb.NUM_CORES=1", "-Pmulticore_perf_tb.TILES=8",
                             "-o", executable, *direct, base.TB], work / "compile.log", cwd=work, timeout=120)
    if text.strip():
        raise ValueError("Unexpected compiler message in compile.log")
    optimized = local.compile_tb(changed, sources["local"], "local", 4, 8, iv)
    fixture = local.pinned_vectors(work / "all")
    parts = [split_vectors(work / "all", work / f"job{i}", i) for i in range(8)]
    # The direct controller reads a shape-only 3x3 gather table. Take just
    # that table from its original formatter. All operand data come from sample 0.
    shape = base.generate_fixture(work / "layout", 64, 7)
    for i, part in enumerate(parts):
        (work / f"job{i}/acc_addr.hex").write_bytes((work / "layout/acc_addr.hex").read_bytes())
        part["files"]["acc_addr.hex"] = shape["files"]["acc_addr.hex"]
        base.verify_fixture(work / f"job{i}", part)
    for name in ("weight.hex", "raw.hex", "relu.hex"):
        if b"".join((work / f"job{i}" / name).read_bytes() for i in range(8)) != (work / "all" / name).read_bytes():
            raise ValueError(f"Channel partition failed for {name}")

    def run(task):
        variant, index = task
        vectors = work / f"job{index}"
        dst = out / f"{variant}_job{index}"
        dst.mkdir()
        is_direct = variant == "direct"
        command = [vvp, "-N", executable if is_direct else optimized,
                   "+VECTOR_DIR=" + vectors.as_posix(), "+OUTPUT_DIR=" + dst.as_posix()]
        if not is_direct:
            command.extend(["+INPUT_MODE=2", "+HOST_POLICY=1", "+HOST_GAP=0", "+PROTOCOL_CHECK=0"])
        text = base.run_command(command, dst / "simulation.log", cwd=dst, timeout=1800)
        metrics = (base.parse_metrics(text, 1, 8) if is_direct else
                   local.bc.parse_metrics(text, 4, 8, "stream", "resident", local_accum=True))
        checks = {s: base.check_readback(dst / f"{s}_readback.txt", vectors / f"{s}.hex", 8)
                  for s in ("raw", "relu")}
        base.verify_fixture(vectors, parts[index])
        print(f"PASS {variant} job {index} cycles={metrics['totals']['cycles']}", flush=True)
        return dict(variant=variant, index=index, cores=1 if is_direct else 4,
                    directory=base.relative(dst), metrics=metrics, checks=checks)

    variants = ("direct", "local")
    tasks = [(v, i) for v in variants for i in range(8)]
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        rows = list(pool.map(run, tasks))
    base.verify_fixture(work / "all", fixture)
    totals = {v: sum(r["metrics"]["totals"]["cycles"] for r in rows if r["variant"] == v) for v in variants}
    info = dict(ok=True, scope="features.30 sample 0, eight separate Cout=64 jobs on both DUTs, serial sum",
                version=version, fixture=fixture, jobs=parts, runs=rows, direct_source=reference,
                local_source=new, direct_archive_sha256=base.sha256(archive), runner_sha256=base.sha256(Path(__file__)),
                cycles=totals, speedup=totals["direct"] / totals["local"])
    base.write_json(out / "summary.json", info)
    print(f"PASS cycles={totals} speedup={info['speedup']:.4f}x")


if __name__ == "__main__":
    main()
