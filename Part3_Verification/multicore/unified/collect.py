"""Check, archive, or recheck the hardware counters and both readback paths."""
import argparse
import csv
import hashlib
import io
import json
from pathlib import Path
import re
import shutil
import tempfile

if __package__:
    from . import run_unified as run
    from . import calendar_model
    from .model import LAYERS, predict
else:
    import run_unified as run
    import calendar_model
    from model import LAYERS, predict

base = run.base


def validate_run(directory, tag):
    record = json.loads((directory / "run.json").read_bytes())
    # The first two runs predate the separate long-burst suite switch.
    suite = record.get("suite", "quick" if record.get("quick") else "main")
    if (suite not in ("main", "long", "quick", "all", "edge", "clock") or record["tag"] != tag or
            record["jobs"] != run.cases(suite)):
        raise ValueError("Unexpected configuration or incomplete replay matrix")
    digests = run.sources()
    # Keep the exact launcher used to invoke vvp. Changes to result handling
    # need not invalidate the hardware, testbench or input data.
    launcher = (directory / "launcher.txt").read_bytes().replace(b"\r\n", b"\n")
    digests[base.relative(run.HERE / "run_unified.py")] = hashlib.sha256(launcher).hexdigest()
    if record["sources_lf_sha256"] != digests:
        raise ValueError("Sources, launcher snapshot or fixtures do not match this run")
    if not (directory / "build.log").read_text().endswith("EXIT_CODE: 0\n"):
        raise ValueError("Compilation did not succeed")
    if suite == "clock" and (directory / "calendar_tb.sv").read_bytes() != run.clock_testbench():
        raise ValueError("Wrong clock-gated testbench")
    return record["jobs"]


def decode(name, text, args):
    lines = text.strip().splitlines()
    code = re.fullmatch(r"EXIT_CODE: (-?\d+)", lines[-1])
    if not code:
        raise ValueError(f"Incomplete transcript for {name}")
    run.check_exit(name, text, int(code[1]))
    jobs = [line for line in lines if line.startswith("JOB ")]
    if name in ("bad1", "bad2"):
        if jobs:
            raise ValueError(f"Fault injection reached completion in {name}")
        return []
    case = name.split("-")[0]
    if case in run.CLOCK:
        modes = [2]
    elif case in run.EDGE:
        modes = [run.EDGE[case][0]]
    else:
        modes = range(len(LAYERS))
    if len(jobs) != len(modes) or json.loads(lines[0])[1:] != ["-N", "../sim.vvp", "+DATA=../data", *args]:
        raise ValueError(f"Wrong job count or simulator arguments for {name}")
    rows = []
    for mode, line in zip(modes, jobs):
        layer = LAYERS[mode]
        tokens = line.split()[1:]
        counters = {key: int(value) for key, value in (token.split("=") for token in tokens)}
        if name == "switch":
            cores, tiles, trace = 1 << mode, 4, "ideal"
        else:
            trace, n = name.split("-")
            cores, tiles = int(n), layer.tiles
        if trace in run.CLOCK:
            window, phase = run.CLOCK[trace]
            config = dict(window=window, phase=phase)
            model = predict(layer, cores, 0)
            del model["injected"]
            model.update(calendar_model.predict(layer, cores, window, phase))
        else:
            if trace in run.EDGE:
                g, p, o = 3, *run.EDGE[trace][1:]
            else:
                g, p, o = run.TRACES[trace]
            config = dict(gap=g, period=p, offset=o)
            model = predict(layer, cores, g, p, o, tiles)
        expected = dict(mode=mode, cores=cores, tiles=tiles, **model)
        if len(tokens) != len(counters) or counters != expected:
            raise ValueError(f"{name} {layer.name}: RTL {counters}, expected {expected}")
        rows.append(dict(case=name, layer=layer.name, **config,
                         **counters, model_cycles=model["cycles"]))
    return rows


def golden(mode, kind):
    folder = [run.CNN, *run.FFN][mode]
    return folder / ("relu.hex" if mode == 0 and kind == "host" else f"{kind}.hex")


def check_data(work):
    for mode, folder in enumerate([run.CNN, *run.FFN]):
        for src in folder.glob("*.hex"):
            staged = work / "data" / str(mode) / ("host.hex" if src.name == "relu.hex" else src.name)
            if staged.read_bytes() != src.read_bytes():
                raise ValueError(f"Changed input: {staged}")


def inspect(tag, verify):
    work = run.workdir(tag)
    archive = run.MC / "results" / tag
    directory = archive if verify else work
    run.verify_vectors()
    jobs = validate_run(directory, tag)
    if verify:
        saved = json.loads((archive / "evidence.json").read_bytes())
    else:
        check_data(work)
        if archive.exists():
            raise FileExistsError(f"Archive exists. Use --verify to check {archive}")
    tables, checks, reads = [], {}, {}
    files = ["run.json", "launcher.txt", "build.log"]
    if any(name.split("-")[0] in run.CLOCK for name in jobs):
        files.append("calendar_tb.sv")
    with tempfile.TemporaryDirectory() as scratch:
        for name, args in jobs.items():
            log = f"{name}/vvp.log"
            files.append(log)
            rows = decode(name, (directory / log).read_text(encoding="utf-8"), args)
            for row in rows:
                mode, tiles = row["mode"], row["tiles"]
                for kind in ("raw", "host"):
                    key = f"{name}/{kind}{mode}.txt"
                    want = golden(mode, kind)
                    if tiles != LAYERS[mode].tiles:
                        prefix = want.read_bytes().splitlines(keepends=True)[:tiles * 16]
                        want = Path(scratch) / "short.hex"
                        want.write_bytes(b"".join(prefix))
                    if verify:
                        digest = saved["checks"][key]["readback_sha256"]
                        if not re.fullmatch("[0-9a-f]{64}", digest):
                            raise ValueError("Invalid readback digest")
                        actual = archive / "readbacks" / f"{digest}.txt"
                    else:
                        actual = work / key
                    result = base.check_readback(actual, want, tiles)
                    checks[key] = result
                    reads[result["readback_sha256"]] = actual
                tables.append(row)
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=tables[0].keys(), lineterminator="\n")
    writer.writeheader()
    writer.writerows(tables)
    table = buf.getvalue().encode("ascii")
    evidence = dict(tag=tag, jobs=len(tables), checked_lanes=sum(r["lanes"] for r in checks.values()),
                    checks=checks, log_and_setup_sha256={key: base.sha256(directory / key) for key in files},
                    timings_sha256=hashlib.sha256(table).hexdigest())
    if verify:
        if saved != evidence or (archive / "timings.csv").read_bytes() != table:
            raise ValueError("Archive does not agree with the verified transcripts and readbacks")
    else:
        archive.mkdir()
        for key in files:
            (archive / key).parent.mkdir(exist_ok=True)
            shutil.copyfile(work / key, archive / key)
        (archive / "readbacks").mkdir()
        for digest, path in reads.items():
            shutil.copyfile(path, archive / "readbacks" / f"{digest}.txt")
        (archive / "timings.csv").write_bytes(table)
        base.write_json(archive / "evidence.json", evidence)
    print(f"{tag}: {len(tables)} RTL jobs, {evidence['checked_lanes']} lane checks, "
          "no output or counter mismatches")
    return tables


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tag", required=True)
    parser.add_argument("--verify", action="store_true", help="recheck a previously collected archive")
    args = parser.parse_args()
    inspect(args.tag, args.verify)
