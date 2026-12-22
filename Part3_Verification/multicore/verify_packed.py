"""Rebuild vectors and verify the packed-weight evidence using only the standard library."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import run_packed as packed

base = packed.base
RESULTS = HERE / "results"


def require(ok, reason):
    if not ok:
        raise ValueError(str(reason))


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def route(directory, cores, expected):
    data = read(directory / "summary.json")
    require(data["cores"] == cores, directory)
    for name, sha in data["reports"].items():
        require(base.sha256(directory / name) == sha, directory / name)
    rtl = {Path(row["path"]).name: row["sha256"] for row in read(directory / "manifest.json")}
    require(rtl == expected, "OOC and RTL simulation used different sources")
    require(data["routing"]["nets with routing errors"] == 0 and not data["lutlp1"], directory)
    return data


def verify(tag, cases, raw, indexed=False, alternate=False):
    folder = RESULTS / tag
    summary = read(folder / "summary.json")
    require(summary["ok"] and summary["args"]["raw_output"] == raw, tag)
    require(summary["args"].get("indexed", False) == indexed and
            summary["args"].get("alternate", False) == alternate, tag)
    snapshot = {"packed-v1": RESULTS / "packed-v1/measured_runner.py.txt",
                "packed-raw-v1": RESULTS / "packed-v1/measured_runner.py.txt",
                "packed-bn-v1": RESULTS / "packed-bn-v1/measured_runner.py.txt"}.get(tag, HERE / "run_packed.py")
    require(base.sha256(snapshot) == summary["runner_sha256"], "runner hash")
    require(base.sha256(packed.TB) == summary["tb_sha256"], "testbench hash")
    for file in ("autonomous_multicore.v", "core.v"):
        source = packed.INDEX if indexed and file == "core.v" else packed.PACKED / file
        require(base.sha256(source) == summary["rtl"][file], file)
    require(base.sha256(packed.prev.RTL / "tile_sequencer.v") == summary["rtl"]["tile_sequencer.v"],
            "sequencer hash")
    require(sorted((r["channels"], r["cores"]) for r in summary["runs"]) == sorted(cases), "test coverage")
    compared = 0
    with TemporaryDirectory() as tmp:
        for ch in sorted({n for n, _ in cases}):
            vectors = Path(tmp) / str(ch)
            files = packed.vectors(vectors, ch, summary["args"]["seed"], alternate)
            require(files == summary["fixtures"][str(ch)], "wrong input, weight or oracle")
            require((files["0/input.hex"] == files["1/input.hex"]) == (ch == 512 and not alternate), "input reuse")
            for run in summary["runs"]:
                if run["channels"] != ch:
                    continue
                output = folder / f"cout{ch}_c{run['cores']}"
                require(base.relative(output) == run["directory"], "log directory")
                rows = packed.verify_case(output, vectors, ch, raw)
                require(rows == [run["cold"], run["warm"]], output)
                compared += 2 * 2 * ch * 16
                print(f"PASS {output.name}: {rows[0]['cycles']} / {rows[1]['cycles']} cycles")
    return summary, compared


def main():
    standard, count = verify("packed-v1", [(c, n) for c in (64, 512) for n in (4, 8)], False)
    raw, more = verify("packed-raw-v1", [(32, 4)], True)
    require(raw["rtl"] == standard["rtl"], "unmatched RTL")
    bn, bn_count = verify("packed-bn-v1", [(512, 4)], True, alternate=True)
    indexed, idx_count = verify("packed-idx", [(64, 8), (512, 8)], False, indexed=True)
    require(bn["rtl"] == standard["rtl"], "unmatched RAW_OUTPUT build")
    for row in indexed["runs"]:
        ref = next(s for s in standard["runs"] if s["channels"] == row["channels"] and s["cores"] == 8)
        require(all(row[stage] == ref[stage] for stage in ("cold", "warm")), "indexed results differ")
    print(f"PASS {count+more+bn_count+idx_count:,} lane comparisons")
    for n in (4, 8):
        data = route(RESULTS / "packed-ooc" / f"c{n}", n, standard["rtl"])
        times = data["timing_ns"]
        print(f"OOC {n} cores: period {times['period']} ns, WNS {times['wns']} ns, WHS {times['whs']} ns")
    for variant, measurement in (("c8-opt", standard), ("c8-idx", indexed)):
        data = route(RESULTS / "packed-ooc" / variant, 8, measurement["rtl"])
        for name in ("timing_ns", "timing80_ns"):
            if name in data:
                t = data[name]
                print(f"OOC {variant} period {t['period']} ns, WNS {t['wns']} ns, WHS {t['whs']} ns")


if __name__ == "__main__":
    main()
