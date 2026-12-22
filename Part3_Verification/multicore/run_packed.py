"""Paired cold and warm RTL benchmark for 64-bit packed weight writes.

Four or eight cores process the same workload. The first timed job loads every
weight, the second reuses that exact assignment and reloads every input word.
For synthetic tests change the input in job 1. For the 512-channel host comparison
run the pinned features.30 sample 0 twice. No uncounted preload.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import re
import sys
import uuid

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import run_local_accum as prev

base = prev.base
ROOT = prev.ROOT
INDEX = prev.bc.fused.DESIGNS / "packed_weights/indexed/core.v"
PACKED = prev.bc.fused.DESIGNS / "packed_weights/rtl"
TB = HERE / "tb/packed_perf_tb.v"
SECOND = HERE / "vectors/features30_sample1"


def stage(work, indexed=False):
    source, _ = prev.stage(work)
    frozen = work / "packed"
    frozen.mkdir()
    for path in [INDEX if indexed else PACKED / "core.v", PACKED / "autonomous_multicore.v", TB]:
        (frozen / path.name).write_bytes(path.read_bytes())
    paths = [frozen / p.name if (frozen / p.name).exists() else p
             for p in source["local"] if p.name != "sram_32b_w2048.v"]
    if len(paths) != 11 or len(set(p.name for p in paths)) != 11:
        raise ValueError("Unexpected RTL source list")
    return paths, frozen / TB.name


def update_metadata(directory, weight_seed):
    # The shared generator targets the old 36-position schedule. Record
    # the actual selected weights and the new 16-position schedule.
    metadata = json.loads((directory / "fixture.json").read_text())
    metadata["weight_seed"] = weight_seed
    metadata["issued_array_macs"] = metadata["dense_convolution_macs"]
    metadata.pop("formatter_gather_crosscheck", None)
    for name, item in metadata["files"].items():
        item["sha256"] = base.sha256(directory / name)
    payload = json.dumps(metadata["files"], sort_keys=True).encode("ascii")
    metadata["fixture_sha256"] = hashlib.sha256(payload).hexdigest()
    base.write_json(directory / "fixture.json", metadata)


def vectors(folder, channels, seed, alternate=False):
    folder.mkdir()
    first = folder / "0"
    if channels == 512:
        prev.pinned_vectors(first)
        if alternate:
            meta = json.loads((SECOND / "manifest.json").read_text(encoding="utf-8"))
            (folder / "1").mkdir()
            for name in ("input.hex", "weight.hex", "raw.hex", "relu.hex"):
                (folder / "1" / name).write_bytes((SECOND / name).read_bytes())
            base.verify_fixture(folder / "1", meta)
        else:
            prev.pinned_vectors(folder / "1")
    else:
        base.generate_fixture(first, channels, seed)
        base.generate_fixture(folder / "1", channels, seed + 1)
        # Pair the new activations with the ORIGINAL weights. Recompute the
        # reference using an independent signed integer convolution.
        second = folder / "1"
        old = json.loads((first / "tensors.json").read_text())
        new = json.loads((second / "tensors.json").read_text())
        new["weight_oihw"] = old["weight_oihw"]
        raw = new["raw_chw"] = base.direct_convolution(new["activation_nchw_without_batch"], old["weight_oihw"])
        base.write_json(second / "tensors.json", new)
        (second / "weight.hex").write_bytes((first / "weight.hex").read_bytes())
        for stage_name in ("raw", "relu"):
            words = []
            for offset in range(0, channels, 8):
                for pixel in range(16):
                    values = [raw[offset + lane][pixel // 4][pixel % 4] for lane in range(8)]
                    if stage_name == "relu":
                        values = [max(0, v) for v in values]
                    words.append(f"{base.pack(values,32):064x}\n")
            (second / f"{stage_name}.hex").write_bytes("".join(words).encode("ascii"))
        for path in (first, second):
            update_metadata(path, seed)
    (folder / "weight.hex").write_bytes((first / "weight.hex").read_bytes())
    return fixture_hashes(folder)


def fixture_hashes(folder):
    names = ["weight.hex"] + [f"{job}/{name}.hex" for job in (0, 1)
                              for name in ("input", "weight", "raw", "relu")]
    table = {k: base.sha256(folder / k) for k in names}
    if table["weight.hex"] != table["1/weight.hex"] or table["weight.hex"] != table["0/weight.hex"]:
        raise ValueError("Warm inference requires exactly the cold weights")
    return table


def metrics(log, tiles, raw_output):
    if log.splitlines().count("PASS packed_perf_tb rejected=10") != 1 or re.search(r"^(FAIL|ERROR|WARNING)", log, re.M):
        raise ValueError("Missing PASS, protocol count mismatch or simulator diagnostic")
    rows = []
    for line in log.splitlines():
        if not line.startswith("PACKED_RESULT "):
            continue
        tokens = line.split()[1:]
        if not all(re.fullmatch(r"[a-z_]+=\d+", t) for t in tokens):
            raise ValueError("Invalid counter token")
        data = {k: int(v) for k, v in (t.split("=") for t in tokens)}
        job = len(rows)
        expected = dict(job=job, tiles=tiles, inputs=36, packets=0 if job else 36 * tiles,
                        transactions=36 + tiles * (19 if job else 55), reads=16 * tiles,
                        executes=144 * tiles, updates=144 * tiles, loads=72 * tiles,
                        xreads=216 * tiles, busy=234 * tiles, raw_output=int(raw_output))
        if (len(data) != len(tokens) or set(data) != set(expected) | {"cycles", "waits", "stalls"}
                or any(data[k] != v for k, v in expected.items())
                or data["cycles"] != data["transactions"] + data["stalls"] + data["waits"]):
            raise ValueError(f"Counter mismatch {line}")
        rows.append(data)
    if len(rows) != 2:
        raise ValueError("Expected exactly one cold result and one warm result")
    return rows


def verify_case(folder, data, channels, raw_output):
    text = (folder / "simulation.log").read_text(encoding="utf-8")
    if not text.rstrip().endswith("EXIT_CODE: 0"):
        raise ValueError("Unsuccessful simulation")
    rows = metrics(text, channels // 8, raw_output)
    cores = int(folder.name.rsplit("_c", 1)[1])
    compile_text = (folder / "compile.log").read_text(encoding="utf-8")
    args = json.loads(compile_text.splitlines()[0])
    executed = json.loads(text.splitlines()[0])
    if (not compile_text.rstrip().endswith("EXIT_CODE: 0") or
            f"-Ppacked_perf_tb.CORES={cores}" not in args or
            f"-Ppacked_perf_tb.TILES={channels // 8}" not in args or
            f"-Ppacked_perf_tb.RAW_OUTPUT={int(raw_output)}" not in args or
            args[args.index("-o") + 1] != executed[2] or
            not executed[2].endswith(folder.name + ".vvp")):
        raise ValueError("Simulation and build arguments disagree")
    for job, row in enumerate(rows):
        # One initial reset bubble, one pending response per release,
        # and two ownership transitions for every refilled tile.
        if row["stalls"] != 1 + channels // 8 + 2 * (channels // 8 - cores):
            raise ValueError("Unexpected allocation or release stalls")
        out = folder / str(job)
        row["checks"] = {kind: base.check_readback(out / f"{kind}_readback.txt",
                        data / str(job) / f"{target}.hex", channels // 8)
                        for kind, target in [("raw", "raw"), ("host", "raw" if raw_output else "relu")]}
    return rows


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--channels", type=base.int_list, default=[64, 512])
    p.add_argument("--cores", type=base.int_list, default=[4, 8])
    p.add_argument("--seed", type=int, default=7, help="synthetic only")
    p.add_argument("--alternate", action="store_true", help="use sample 1 for the warm 512-channel job")
    p.add_argument("--indexed", action="store_true", help="separate the accumulator and host address paths")
    p.add_argument("--raw-output", action="store_true", help="host reads signed raw values for subsequent BN")
    p.add_argument("--jobs", type=int, default=2)
    p.add_argument("--tag", default="packed-" + uuid.uuid4().hex[:8])
    p.add_argument("--iverilog-bin")
    a = p.parse_args()
    if a.alternate and a.channels != [512]:
        p.error("--alternate requires --channels 512")
    if (set(a.channels) - {32, 64, 512} or set(a.cores) - {4, 8} or min(a.channels) < 8 * max(a.cores)
            or a.jobs < 1 or not re.fullmatch(r"[a-zA-Z0-9][\w.-]{0,48}", a.tag)):
        p.error("Use complete waves of 4 or 8 cores, 32/64/512 outputs, positive jobs and a unique tag")
    work = ROOT / "Part3_Verification/work/packed_weights" / a.tag
    result = HERE / "results" / a.tag
    if work.exists() or result.exists():
        p.error("Choose a fresh tag")
    work.mkdir(parents=True)
    result.mkdir(parents=True)
    iv, vvp = (base.find_tool(tool, a.iverilog_bin) for tool in ("iverilog", "vvp"))
    version = base.run_command([iv, "-V"], work / "version.log", cwd=work, timeout=60).splitlines()[0]
    paths, tb = stage(work, a.indexed)
    hashes = {p.name: base.sha256(p) for p in paths}
    entries = {ch: vectors(work / str(ch), ch, a.seed, a.alternate) for ch in a.channels}

    def run(case):
        ch, cores = case
        top = "packed_perf_tb"
        name = f"cout{ch}_c{cores}"
        dst = result / name
        for job in ("0", "1"):
            (dst / job).mkdir(parents=True)
        exe = work / (name + ".vvp")
        log = base.run_command([iv, "-g2012", "-Wall", "-s", top, f"-P{top}.TILES={ch//8}",
                                f"-P{top}.CORES={cores}", f"-P{top}.RAW_OUTPUT={int(a.raw_output)}",
                                "-o", exe, *paths, tb], dst / "compile.log", cwd=work, timeout=120)
        if log.strip():
            raise ValueError(log)
        data = work / str(ch)
        base.run_command([vvp, "-N", exe, "+INPUTS=" + data.as_posix(), "+OUTPUTS=" + dst.as_posix()],
                         dst / "simulation.log", cwd=dst, timeout=2400)
        rows = verify_case(dst, data, ch, a.raw_output)
        if fixture_hashes(data) != entries[ch]:
            raise ValueError("Fixture changed")
        print(f"PASS {name} cold={rows[0]['cycles']} warm={rows[1]['cycles']} zero mismatches", flush=True)
        return dict(channels=ch, cores=cores, directory=base.relative(dst), cold=rows[0], warm=rows[1])

    with ThreadPoolExecutor(max_workers=a.jobs) as pool:
        runs = list(pool.map(run, [(ch, n) for ch in a.channels for n in a.cores]))
    if hashes != {p.name: base.sha256(p) for p in paths} or base.sha256(tb) != base.sha256(TB):
        raise ValueError("Changed sources")
    base.write_json(result / "summary.json", dict(ok=True, args=vars(a), version=version, rtl=hashes,
                    runner_sha256=base.sha256(Path(__file__)), tb_sha256=base.sha256(tb), fixtures=entries,
                    scope="ALLOC to RELEASE drain. Cold loads all weights, warm reuses them. Both reload input.",
                    runs=runs))


if __name__ == "__main__":
    main()
