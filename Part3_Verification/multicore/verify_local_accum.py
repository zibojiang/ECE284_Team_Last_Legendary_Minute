"""Verify the shipped local-accumulator measurements without running Icarus or Vivado."""
import csv
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import run_local_accum as bench
from run_features30_split import split_vectors

base = bench.base
results = bench.HERE / "results"


def require(condition, message):
    if not condition:
        raise ValueError(str(message))


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def verify_output(folder, row, vectors, policy="stream", gap=0, protocol=False):
    path = bench.ROOT / row["directory"]
    require(path.parent.resolve() == folder.resolve(), path)
    text = (path / "simulation.log").read_text(encoding="utf-8")
    require(text.rstrip().endswith("EXIT_CODE: 0"), path)
    tiles = row.get("channels", 64) // 8
    if row["variant"] == "direct":
        metrics = base.parse_metrics(text, 1, tiles)
    else:
        metrics = bench.bc.parse_metrics(text, row["cores"], tiles, policy, "resident",
                                         gap, protocol, local_accum=row["variant"] == "local")
    require(metrics == row["metrics"], path)
    for name in ("raw", "relu"):
        check = base.check_readback(path / f"{name}_readback.txt", vectors / f"{name}.hex", tiles)
        require(check == row["checks"][name], path)
    return metrics["totals"]["cycles"]


def main():
    sources = {}
    for variant in ("local", "fused"):
        path = results / "local-ooc" / variant
        for file, sha in read_json(path / "summary.json")["reports"].items():
            require(base.sha256(path / file) == sha, path / file)
        sources[variant] = sorted(f["sha256"] for f in read_json(path / "manifest.json"))
    controls = bench.load_controls()
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        vectors = {}
        for ch in (32, 64):
            for seed in (7, 23, 284):
                name = f"cout{ch}_seed{seed}"
                vectors[ch, seed] = work / name
                base.generate_fixture(work / name, ch, seed)
        vectors[512, 0] = work / "sample0"
        bench.pinned_vectors(vectors[512, 0])
        for tag, count in (("local-v1", 36), ("local-f30", 2), ("local-gap", 2), ("local-proto", 4)):
            folder = results / tag
            data = read_json(folder / "summary.json")
            require(data["ok"] and len(data["runs"]) == count, tag)
            for variant, digests in sources.items():
                require(sorted(data["sources"]["compiled"][variant].values()) == digests, variant)
            for file, digest in data["sources"]["control"]["personal_source_sha256"].items():
                require(base.sha256(bench.ROOT / file) == digest, file)
            for file in ("core.v", "tile_sequencer.v"):
                require(base.sha256(bench.RTL / file) in sources["local"], file)
            args = data["args"]
            rows, fixtures = {}, {}
            for row in data["runs"]:
                ch, seed = row["channels"], row["seed"]
                fixture = data["fixtures"][f"cout{ch}_seed{seed}"]
                fixtures[ch, seed] = fixture
                base.verify_fixture(vectors[ch, seed], fixture)
                verify_output(folder, row, vectors[ch, seed], data["policy"], args["host_gap"], args["protocol_check"])
                rows[row["variant"], ch, seed, row["cores"]] = row
            require(len(rows) == count, tag)
            if tag in ("local-v1", "local-f30"):
                pairs = bench.compare(rows, fixtures, controls if tag == "local-v1" else {})
                require(pairs == data["pairs"] and len(pairs) * 2 == count, tag)
                with (folder / "comparison.csv").open(encoding="utf-8", newline="") as stream:
                    require(list(csv.DictReader(stream)) == [{k: str(v) for k, v in p.items()} for p in pairs], tag)
            else:
                require(data["mode"] == "validation" and not data["pairs"], tag)
            print(f"PASS {tag} {count} simulations")
        folder = results / "local-split-v1"
        data = read_json(folder / "summary.json")
        require(data["ok"] and len(data["runs"]) == 16, folder)
        require(sorted(data["local_source"]["compiled"]["local"].values()) == sources["local"], folder)
        direct = controls["direct"][1]["source"]
        require(data["direct_source"]["testbench_sha256"] == direct["testbench_sha256"], folder)
        require(sorted(data["direct_source"]["compiled_rtl_sha256"].values()) ==
                sorted(direct["compiled_rtl_sha256"].values()), folder)
        for index in range(8):
            dest = work / f"part{index}"
            split_vectors(vectors[512, 0], dest, index)
            (dest / "acc_addr.hex").write_bytes((vectors[64, 7] / "acc_addr.hex").read_bytes())
            base.verify_fixture(dest, data["jobs"][index])
        cycles = {}
        for variant in ("direct", "local"):
            jobs = [r for r in data["runs"] if r["variant"] == variant]
            require(sorted(r["index"] for r in jobs) == list(range(8)), variant)
            cycles[variant] = sum(verify_output(folder, r, work / f"part{r['index']}") for r in jobs)
        require(data["cycles"] == cycles and data["speedup"] == cycles["direct"] / cycles["local"], folder)
        print(f"PASS {folder.name} 16 simulations, speedup {data['speedup']:.4f}x")


if __name__ == "__main__":
    main()
