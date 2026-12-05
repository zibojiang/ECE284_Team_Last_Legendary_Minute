"""Ancillary path-migration checks; does not invoke simulators or synthesis."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[5]
OUT = Path(__file__).resolve().parent
SAMPLES = [f"sample-{i:05d}" for i in range(3)]
SPECS = {"xin": (384, 32), "aad": (768, 11), "fin": (64, 128), "acc": (64, 128), "kij": (1024, 128)}
summary = {"scope": "ROM generation and input/import preflight only; no simulator or synthesis", "passed": False, "commands": []}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(name, relative_script, arguments):
    command = [sys.executable, "-B", str(ROOT / relative_script), *map(str, arguments)]
    completed = subprocess.run(command, cwd=OUT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                               text=True, timeout=120)
    (OUT / f"{name}.log").write_text(completed.stdout, encoding="utf-8")
    summary["commands"].append({"name": name, "command": command, "working_directory": str(OUT),
                                "returncode": completed.returncode, "log": f"{name}.log"})
    if completed.returncode:
        raise RuntimeError(f"{name} failed: {completed.stdout}")
    return completed.stdout


def source_words(path):
    return [int(line, 2) for line in path.read_text(encoding="ascii").splitlines()
            if line.strip() and not line.lstrip().startswith("#")]


def verify_roms():
    source = ROOT / "Part3_Verification/vectors/course-template-best"
    arrays, manifests = {}, {}
    expected = {name: [0] * count for name, (count, _) in SPECS.items()}
    fields = ("input", "weight", "acc_address", "psum", "psum_acc", "psum_kij")
    source_hashes = {}
    for index, sample in enumerate(SAMPLES):
        folder = source / sample / "v2026"
        values = {field: source_words(folder / f"{field}.txt") for field in fields}
        source_hashes[sample] = {field: digest(folder / f"{field}.txt") for field in fields}
        expected["xin"][index * 128:index * 128 + 108] = values["input"] + values["weight"]
        expected["aad"][index * 256:index * 256 + 144] = values["acc_address"]
        expected["fin"][index * 16:index * 16 + 16] = values["psum"]
        expected["acc"][index * 16:index * 16 + 16] = values["psum_acc"]
        expected["kij"][index * 324:index * 324 + 324] = values["psum_kij"]
    for variant in ("good", "corrupt"):
        directory = OUT / "alpha3" / variant
        manifest = json.loads((directory / "mem_manifest.json").read_text())
        assert manifest["vectors"] == "Part3_Verification/vectors/course-template-best"
        assert manifest["samples"] == SAMPLES
        assert manifest["source_sha256"] == source_hashes
        values = {}
        for name, (count, width) in SPECS.items():
            path = directory / f"{name}.mem"
            lines = path.read_text().splitlines()
            assert len(lines) == count, (variant, name, len(lines))
            assert all(len(line) == width and not set(line) - {"0", "1"} for line in lines)
            assert digest(path) == manifest["mem_sha256"][path.name]
            values[name] = [int(line, 2) for line in lines]
        manifests[variant], arrays[variant] = manifest, values
    assert arrays["good"] == expected
    assert manifests["good"]["corrupt"] == []
    expected_flips = [{"rom": "fin", "sample": 0, "index": 5, "bit": 0},
                      {"rom": "kij", "sample": 0, "index": 100, "bit": 0}]
    assert manifests["corrupt"]["corrupt"] == expected_flips
    observed = {}
    for name in SPECS:
        changed = [{"index": index, "xor": a ^ b} for index, (a, b) in
                   enumerate(zip(arrays["good"][name], arrays["corrupt"][name])) if a != b]
        if changed:
            observed[name] = changed
    assert observed == {"fin": [{"index": 5, "xor": 1}], "kij": [{"index": 100, "xor": 1}]}
    return {"passed": True, "samples": SAMPLES, "dimensions": {name: {"words": c, "width": w} for name, (c, w) in SPECS.items()},
            "all_rom_words_match_migrated_sources": True, "manifest_input_hashes_match": True,
            "manifest_output_hashes_match": True, "observed_corrupt_differences": observed}


def main():
    watched = ["Part3_Verification/run_design.py", "Part2_RTL/run_checks.py",
               "Part6_Alpha/Alpha3_AX7020_OnBoard/scripts/gen_mem.py",
               "Part6_Alpha/Alpha2_PipelinedArray/scripts/prepare_quartus_alpha2.py"]
    summary["source_sha256_before"] = {p: digest(ROOT / p) for p in watched}
    try:
        run("alpha3_good", watched[2], ["--out", OUT / "alpha3/good"])
        run("alpha3_corrupt", watched[2], ["--out", OUT / "alpha3/corrupt", "--corrupt"])
        summary["alpha3_roms"] = verify_roms()
        summary["team_designs"] = {}
        for design in ("team_baseline", "output_stationary", "multicore", "differential"):
            output = run(f"design_{design}", watched[0], ["--design", design, "--check-only"])
            result = json.loads(output[output.index("{"):])
            assert result["passed"] and result["design"] == design
            summary["team_designs"][design] = result
        output = run("alpha2_quartus_preflight", watched[3], ["--check-only"])
        assert "PREPARE_INPUTS_OK" in output and "rtl=6 virtual=453 toggle20=195" in output
        summary["alpha2_quartus_preflight"] = {"passed": True, "rtl_files": 6, "virtual_bits": 453, "toggle20_bits": 195}
        output = run("part2_help_import_smoke", watched[1], ["--help"])
        assert "--vectors" in output and "--vivado-bin" in output
        summary["part2_help_import_smoke"] = {"passed": True}
        summary["passed"] = True
    except (AssertionError, OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        summary["error"] = repr(error)
    finally:
        summary["source_sha256_after"] = {p: digest(ROOT / p) for p in watched}
        summary["sources_stable"] = summary["source_sha256_after"] == summary["source_sha256_before"]
        summary["passed"] = summary["passed"] and summary["sources_stable"]
        (OUT / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"passed": summary["passed"], "commands": len(summary["commands"]),
                      "sources_stable": summary["sources_stable"], "error": summary.get("error"),
                      "summary": str(OUT / "summary.json")}, indent=2))
    return 0 if summary["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
