"""Isolated read-only-source probes for the current Part3 testbench.

Only writes beneath this audit directory. No repository source edits.
"""
from pathlib import Path
import hashlib
import importlib.util
import json
import shutil
import subprocess

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
SOURCE = ROOT / "Part4_Verification/vectors/course-template-best/sample-00000/v2026"
SOURCES = [ROOT / line.strip() for line in (ROOT / "Part2_RTL/filelists/core.f").read_text().splitlines()
           if line.strip() and not line.startswith("#")]
SOURCES.append(ROOT / "Part3_TB/core_tb.v")


def execute(command, cwd, name):
    result = subprocess.run(command, cwd=cwd, capture_output=True, text=True, timeout=60)
    output = result.stdout + result.stderr
    (HERE / f"{name}.log").write_text(output, encoding="utf-8")
    return result.returncode, output


def main():
    build = HERE / "probe_build"
    build.mkdir(exist_ok=True)
    compiled = build / "core_tb.vvp"
    command = [shutil.which("iverilog"), "-g2001", "-DCORE_TB_NO_VCD", "-s", "core_tb", "-o", str(compiled)]
    command += [str(p) for p in SOURCES]
    rc, output = execute(command, build, "parser_compile")
    result = {
        "source_sha256": {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in SOURCES},
        "compile_command": command, "compile_exit": rc, "cases": [],
    }
    assert rc == 0, output
    cases = ("baseline", "flipped_expected_bit", "oversized_expected_line", "trailing_nonbinary_expected_line", "extra_activation_line")
    for name in cases:
        case = HERE / "parser_cases" / name
        sim = case / "sim"
        sim.mkdir(parents=True, exist_ok=True)
        data = case / "datafiles"
        shutil.copytree(SOURCE, data, dirs_exist_ok=True)
        expected = data / "psum.txt"
        lines = expected.read_text(encoding="ascii").splitlines()
        indexes = [i for i, line in enumerate(lines) if line.strip() and not line.lstrip().startswith("#")]
        if name == "flipped_expected_bit":
            i = indexes[0]
            lines[i] = lines[i][:-1] + ("1" if lines[i][-1] == "0" else "0")
        elif name == "oversized_expected_line":
            lines[indexes[0]] = "1" + lines[indexes[0]]
        elif name == "trailing_nonbinary_expected_line":
            lines.append("this_is_not_a_binary_vector")
        elif name == "extra_activation_line":
            with (data / "input.txt").open("a", encoding="ascii") as handle:
                handle.write("1" * 32 + "\n")
        expected.write_text("\n".join(lines) + "\n", encoding="ascii")
        command = [shutil.which("vvp"), str(compiled)]
        rc, output = execute(command, sim, name)
        record = {"case": name, "native_exit": rc, "pass_marker": "CORE_TB_PASS" in output,
                  "fail_marker": "CORE_TB_FAIL" in output, "file_error": "FILE_ERROR" in output,
                  "markers": [line for line in output.splitlines() if line.startswith(("CORE_TB_", "FILE_ERROR"))]}
        result["cases"].append(record)
        print(json.dumps(record))
    (HERE / "parser_probes.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
