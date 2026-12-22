"""Paired 8x8 W4A4 benchmark. Keep the workload, wrapper, traffic and timer fixed.

For each configuration run the previous fused sequencer + PMEM and the new
in-place reduction core. Both broadcast the same input once, then reuse it.
The 32/64-channel fixtures also have archived direct-command and fused controls.
Use --features30 to run the pinned 512-channel convolution as a separate pair.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import csv
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sys
import uuid

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import run_broadcast as bc

base = bc.base
ROOT = base.ROOT
RTL = bc.fused.DESIGNS / "local_accum/rtl"
FIXED = HERE / "vectors/features30_sample0"
VARIANTS = ("fused", "local")


def stage(work):
    """Only the sequencer and core change. Local sums replace both PMEM banks."""
    original, info = bc.stage_sources(work, "broadcast")
    new = work / "local"
    new.mkdir()
    replacements = {}
    for name in ("core.v", "tile_sequencer.v"):
        path = RTL / name
        (new / name).write_bytes(path.read_bytes())
        replacements[name] = new / name
    local = [replacements.get(p.name, p) for p in original if p.name != "sram_128b_w2048.v"]
    if len(local) != 12 or any(path not in local for path in replacements.values()):
        raise ValueError("Unexpected compilation list")
    sources = {"fused": original, "local": local}
    hashes = {k: {base.relative(p): base.sha256(p) for p in files} for k, files in sources.items()}
    return sources, {"compiled": hashes, "control": info, "runner_sha256": base.sha256(Path(__file__))}


def compile_tb(work, rtl, variant, cores, tiles, iverilog):
    top = bc.TOP
    target = work / f"{variant}_t{tiles}_c{cores}.vvp"
    spec = bc.LOCAL_SPEC if variant == "local" else bc.SPEC
    params = {"NUM_CORES": cores, "TILES": tiles, "LOCAL_ACCUM": int(variant == "local"),
              "ISSUE_CYCLES_PER_TILE": spec["issue_cycles_per_tile"], "POSITIONS_PER_TAP": 16}
    args = [f"-P{top}.{k}={v}" for k, v in params.items()]
    text = base.run_command([iverilog, "-g2012", "-Wall", "-s", top, *args, "-o", target,
                             *rtl, work / "personal/broadcast_perf_tb.v"],
                            target.with_suffix(".log"), cwd=work, timeout=120)
    if text.strip():
        raise ValueError(f"Unexpected compile message in {target.with_suffix('.log')}")
    return target


def simulate(job, executable, vectors, folder, vvp, gap, protocol):
    variant, channels, seed, cores = job
    tag = f"{variant}_cout{channels}_seed{seed}_c{cores}"
    dst = folder / tag
    dst.mkdir()
    policy = "barrier" if protocol else "stream"
    log = base.run_command([vvp, "-N", executable, "+VECTOR_DIR=" + vectors.as_posix(),
                            "+OUTPUT_DIR=" + dst.as_posix(), "+INPUT_MODE=2",
                            f"+HOST_POLICY={bc.HOST_POLICIES[policy]}", f"+HOST_GAP={gap}",
                            f"+PROTOCOL_CHECK={int(protocol)}"], dst / "simulation.log",
                           cwd=dst, timeout=1800)
    metrics = bc.parse_metrics(log, cores, channels // 8, policy, "resident", gap,
                               protocol, local_accum=variant == "local")
    checks = {s: base.check_readback(dst / f"{s}_readback.txt", vectors / f"{s}.hex", channels // 8)
              for s in ("raw", "relu")}
    print(f"PASS {tag} cycles={metrics['totals']['cycles']} mismatches=0", flush=True)
    return {"variant": variant, "channels": channels, "seed": seed, "cores": cores,
            "metrics": metrics, "checks": checks, "directory": base.relative(dst)}


def pinned_vectors(dest):
    manifest = json.loads((FIXED / "manifest.json").read_text(encoding="utf-8"))
    dest.mkdir()
    for name, count in (("input", 36), ("weight", 4608), ("raw", 1024), ("relu", 1024)):
        filename = name + ".hex"
        target = dest / filename
        target.write_bytes((FIXED / filename).read_bytes())
        width = 8 if name in ("input", "weight") else 64
        words = target.read_text(encoding="ascii").splitlines()
        if len(words) != count or any(not re.fullmatch(f"[0-9a-fA-F]{{{width}}}", w) for w in words):
            raise ValueError(f"Malformed {target}")
    base.verify_fixture(dest, manifest)
    return manifest


def load_controls():
    controls = {}
    for name, path in [("direct", bc.fused.DEFAULT_LEGACY), ("fused_stream", bc.DEFAULT_FUSED["stream"])]:
        summary, runs = bc.fused.load_reference(path, name == "fused_stream")
        if name == "fused_stream" and (summary["sequencer"], summary["host_policy"]) != ("fused", "stream"):
            raise ValueError("Incorrect fused reference")
        controls[name] = (path, summary, runs)
    return controls


def control_cycles(controls, kind, fixture, channels, seed, cores):
    """Reparse archived counters. Check the fixture and all canonical integer outputs."""
    _, _, runs = controls[kind]
    row = runs[channels, seed, cores]
    if row["fixture_sha256"] != fixture["fixture_sha256"] or row.get("ok") is not True:
        raise ValueError(f"Mismatched reference fixture in {kind}")
    folder = ROOT / row["directory"]
    text = (folder / "simulation.log").read_text(encoding="utf-8")
    tiles = channels // 8
    parsed = (base.parse_metrics(text, cores, tiles) if kind == "direct" else
              bc.fused.parse_metrics(text, cores, tiles, "fused", "stream"))
    if parsed != row["metrics"]:
        raise ValueError(f"Inconsistent archived metrics for {kind}")
    for stage in ("raw", "relu"):
        ref = row["correctness"][stage]
        expected = fixture["files"][f"{stage}.hex"]["sha256"]
        if ref["reordered_sha256"] != expected or ref["mismatches"] or ref["lanes"] != tiles * 128:
            raise ValueError(f"Reference outputs differ for {kind}")
    return parsed["totals"]["cycles"]


def compare(rows, fixtures, controls):
    paired = []
    for variant, channels, seed, cores in sorted(rows):
        if variant != "local":
            continue
        local = rows["local", channels, seed, cores]
        fused = rows["fused", channels, seed, cores]
        a, b = fused["metrics"]["totals"], local["metrics"]["totals"]
        fixed = (*bc.HOST_OPS, "host_transactions", "input_words_delivered", "weight_words_delivered",
                 "xmem_reads", "weight_loads", "execute_commands", "ofifo_pops", "responses")
        if any(a[key] != b[key] for key in fixed):
            raise ValueError("Controller pair did not perform equal work")
        if any(fused["checks"][s]["reordered_sha256"] != local["checks"][s]["reordered_sha256"]
               for s in ("raw", "relu")):
            raise ValueError("Output disagreement in pair")
        cycles = b["cycles"]
        result = {"channels": channels, "seed": seed, "cores": cores, "fused_resident": a["cycles"],
                  "local_resident": cycles, "host_transactions": b["host_transactions"],
                  "local_speedup": a["cycles"] / cycles, "cycle_reduction": 1 - cycles / a["cycles"],
                  "issued_macs": b["execute_commands"] * 64, "mismatches": 0}
        if ("local", channels, seed, 1) in rows:
            one = rows["local", channels, seed, 1]["metrics"]["totals"]["cycles"]
            result.update(scaling=one / cycles, parallel_efficiency=one / (cores * cycles))
        if controls:
            fixture = fixtures[channels, seed]
            for label, kind, n in [("direct_1core", "direct", 1), ("direct_same_cores", "direct", cores),
                                   ("fused_stream", "fused_stream", cores)]:
                before = control_cycles(controls, kind, fixture, channels, seed, n)
                result[label] = before
                result["vs_" + label] = before / cycles
        paired.append(result)
    return paired


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--tag", default=datetime.now(timezone.utc).strftime("local-%Y%m%d-") + uuid.uuid4().hex[:6])
    p.add_argument("--cores", type=base.int_list, default=[1, 2, 4])
    p.add_argument("--channels", type=base.int_list)
    p.add_argument("--seeds", type=base.int_list)
    p.add_argument("--features30", action="store_true", help="pinned sample 0, 512 channels, no direct reference")
    p.add_argument("--host-gap", type=int, default=0)
    p.add_argument("--protocol-check", action="store_true", help="wave barrier plus invalid requests, validation only")
    p.add_argument("--jobs", type=int, default=2)
    p.add_argument("--iverilog-bin")
    args = p.parse_args(argv)
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,56}", args.tag):
        p.error("Invalid run tag")
    if args.features30 and (args.channels or args.seeds):
        p.error("The real fixture fixes channels and sample")
    if (set(args.cores) - {1, 2, 4} or set(args.channels or []) - {32, 64} or
            set(args.seeds or []) - {7, 23, 284} or not 0 <= args.host_gap <= 16 or args.jobs < 1):
        p.error("Use 1/2/4 cores, 32/64 channels, seeds 7/23/284, gap 0..16, jobs >= 1")
    if args.protocol_check and args.host_gap:
        p.error("Test overlap probes without extra gaps")
    channels = [512] if args.features30 else (args.channels or [32, 64])
    seeds = [0] if args.features30 else (args.seeds or [7, 23, 284])
    validation = args.protocol_check or bool(args.host_gap)
    work = ROOT / "Part3_Verification/work/local_accum" / args.tag
    evidence = HERE / "results" / args.tag
    if work.exists() or evidence.exists():
        p.error("Choose a new tag to preserve existing results")
    work.mkdir(parents=True)
    evidence.mkdir(parents=True)
    info = {"ok": False, "args": vars(args), "mode": "validation" if validation else "performance",
            "scope": "RTL cycles from first ALLOC through last RELEASE reset. Raw diagnostic and ReLU host output.",
            "policy": "barrier" if args.protocol_check else "stream", "input_mode": "resident",
            "input": "features.30 sample 0 before BN" if args.features30 else "synthetic",
            "work": base.relative(work), "fixtures": {}, "runs": [], "pairs": []}
    try:
        iverilog, vvp = (base.find_tool(n, args.iverilog_bin) for n in ("iverilog", "vvp"))
        info["version"] = base.run_command([iverilog, "-V"], work / "version.log", cwd=work, timeout=60).splitlines()[0]
        sources, info["sources"] = stage(work)
        controls = {} if validation or args.features30 else load_controls()
        if controls:
            info["references"] = {k: {"path": base.relative(v[0]), "sha256": base.sha256(v[0])}
                                  for k, v in controls.items()}
            bc.check_unchanged_sources(info["sources"]["control"], "broadcast", controls["direct"][1],
                                       [controls["fused_stream"][1]])
        fixtures, paths, exes, jobs = {}, {}, {}, []
        for ch in channels:
            for seed in seeds:
                name = f"cout{ch}_seed{seed}"
                dest = work / name
                paths[ch, seed] = dest
                fixture = pinned_vectors(dest) if args.features30 else base.generate_fixture(dest, ch, seed)
                # The shared legacy formatter describes its old 36-position schedule.
                # Actual issue counts come from each simulation's execute strobes.
                fixture.pop("issued_array_macs", None)
                base.write_json(dest / "fixture.json", fixture)
                fixtures[ch, seed] = info["fixtures"][name] = fixture
                if controls:
                    for n in set(args.cores) | {1}:
                        control_cycles(controls, "direct", fixture, ch, seed, n)
                        control_cycles(controls, "fused_stream", fixture, ch, seed, n)
                for n in args.cores:
                    for variant in VARIANTS:
                        key = variant, ch, n
                        if key not in exes:
                            exes[key] = compile_tb(work, sources[variant], variant, n, ch // 8, iverilog)
                        jobs.append((variant, ch, seed, n))
        base.write_json(evidence / "summary.json", info)
        rows = {}
        with ThreadPoolExecutor(max_workers=args.jobs) as pool:
            futures = {pool.submit(simulate, j, exes[j[0], j[1], j[3]], paths[j[1], j[2]], evidence,
                                   vvp, args.host_gap, args.protocol_check): j for j in jobs}
            for f in as_completed(futures):
                row = f.result()
                rows[futures[f]] = row
                info["runs"].append(row)
                base.write_json(evidence / "summary.json", info)
        for key, fixture in fixtures.items():
            base.verify_fixture(paths[key], fixture)
        for variant in VARIANTS:
            if any(base.sha256(ROOT / k) != v for k, v in info["sources"]["compiled"][variant].items()):
                raise ValueError("Staged RTL changed during simulation")
            for ch in channels:
                for n in args.cores:
                    if len({rows[variant, ch, s, n]["metrics"]["totals"]["cycles"] for s in seeds}) != 1:
                        raise ValueError("Data-dependent cycle count")
        info["runs"] = [rows[j] for j in jobs]
        if not validation:
            info["pairs"] = compare(rows, fixtures, controls)
            with (evidence / "comparison.csv").open("w", encoding="utf-8", newline="") as stream:
                writer = csv.DictWriter(stream, fieldnames=info["pairs"][0])
                writer.writeheader()
                writer.writerows(info["pairs"])
        info["ok"] = len(rows) == len(jobs)
    except Exception as exc:
        info["error"] = str(exc)
        raise
    finally:
        base.write_json(evidence / "summary.json", info)
    print(f"PASS {len(rows)} runs at {base.relative(evidence)}")


if __name__ == "__main__":
    main()
