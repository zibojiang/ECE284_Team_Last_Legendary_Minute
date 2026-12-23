"""File-level cases and seven RTL mutations for design A in Part2_RTL/rtl (32-bit psums), run with the course commands.

Each case rebuilds datafiles/ in a scratch submission folder and runs, from sim/, `iverilog -o compiled -c filelist`
(once, no flags) and `vvp compiled [+check_intermediate]`. 15 valid inputs must pass; 18 damaged, missing or
ambiguous inputs must fail. Each mutation edits one scratch copy of the RTL and must fail with and without
intermediate checks. The real sources are only read. This is the current-source version of
docs/verify/2026-11-03/scripts/regress.py, which targets the old module names and the retired 16-bit vectors.

    python -B Part3_Verification/scripts/run_fault_tests.py --tag my-faults
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from Part3_Verification.scripts.run_template_tb import BAD_MARKERS, DEFAULT_VECTORS, FILELIST, PSUM_BW, TB

S0, S1, S2 = (f"sample-{i:05d}" for i in range(3))
MUTATIONS = {   # name: (file, [(old, new), ...]); every pattern must occur exactly once
    "weight_bit_flipped_in_one_pe": ("ws_array.v", [
        (".weight_in(w[r][c]),", ".weight_in((r==2 && c==7) ? (w[r][c] ^ 4'sd1) : w[r][c]),")]),
    "output_columns_0_1_swapped": ("corelet.v", [
        ("ofifo_rd ? fifo_front[32*lane +: psum_bw] : sfp_lane;",
         "ofifo_rd ? fifo_front[32*(lane==0 ? 1 : (lane==1 ? 0 : lane)) +: psum_bw] : sfp_lane;")]),
    "accumulation_drops_kernel_offset_4": ("corelet.v", [
        ("reg [psum_bw*col-1:0] sfp;", "reg [psum_bw*col-1:0] sfp;\n    reg [3:0] acc_cnt;"),
        ("sfp <= {psum_bw*col{1'b0}};", "sfp <= {psum_bw*col{1'b0}};\n            acc_cnt <= 4'd0;"),
        ("if (acc) sfp <= sfp_next;",
         "if (acc && acc_cnt != 4'd4) sfp <= sfp_next;\n            if (acc) acc_cnt <= acc_cnt + 4'd1;")]),
    "relu_disabled": ("corelet.v", [("inst_relu ? relu_result[32*lane +: psum_bw] : sum_lane;", "sum_lane;")]),
    "store_back_zeroed": ("corelet.v", [
        ("ofifo_rd ? fifo_front[32*lane +: psum_bw] : sfp_lane;",
         "ofifo_rd ? fifo_front[32*lane +: psum_bw] : {psum_bw{1'b0}};")]),
    "activations_signed": ("core.v", [("parameter integer ACT_UNSIGNED = 1", "parameter integer ACT_UNSIGNED = 0")]),
    "ofifo_read_pointer_stuck": ("ofifo.v", [
        ("if (pop && !empty) read_ptr <= ~read_ptr;", "// mutated: read_ptr never advances")]),
}


def data_rows(text):
    return [i for i, line in enumerate(text) if line.strip() and not line.lstrip().startswith("#")]


def edit(path, change):
    """Apply change(lines, indices of the data lines) and write the file back with LF endings."""
    lines = path.read_text(encoding="ascii").splitlines()
    path.write_text("\n".join(change(lines, data_rows(lines))) + "\n", encoding="ascii", newline="\n")


def flip(path, row, bit):
    def change(lines, data):
        text = lines[data[row]]
        at = len(text) - 1 - bit
        lines[data[row]] = text[:at] + ("1" if text[at] == "0" else "0") + text[at + 1:]
        return lines
    edit(path, change)


def put(folder, sample, scheme="v2026", rename=None):
    for path in (DEFAULT_VECTORS / sample / scheme).iterdir():
        shutil.copy2(path, folder / (rename or {}).get(path.name, path.name))


def copy(folder, source, name):
    shutil.copy2(DEFAULT_VECTORS / source, folder / name)


def cases():
    """name -> (expected verdict, setup(datafiles), check_intermediate)"""
    def base(*steps, sample=S0, scheme="v2026", rename=None):
        def setup(folder):
            put(folder, sample, scheme, rename)
            for step in steps:
                step(folder)
        return setup

    def rewrite_all(change):
        return lambda d: [path.write_bytes(change(path.read_bytes())) for path in d.iterdir()]

    crlf = rewrite_all(lambda raw: raw.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
    bare = lambda d: [edit(path, lambda lines, data: [lines[i] for i in data]) for path in d.iterdir()]
    result = {}
    for sample in (S0, S1, S2):
        result[f"ok_{sample[-1]}"] = ("PASS", base(sample=sample), False)
        result[f"ok_{sample[-1]}_intermediate"] = ("PASS", base(sample=sample), True)
        result[f"ok_{sample[-1]}_2025_names"] = ("PASS", base(sample=sample, scheme="v2025"), False)
    result.update({
        "ok_0_2025_names_intermediate": ("PASS", base(scheme="v2025"), True),
        "ok_1_activation_txt": ("PASS", base(sample=S1, rename={"input.txt": "activation.txt"}), False),
        "ok_0_crlf": ("PASS", base(crlf), True),
        "ok_0_2025_names_crlf": ("PASS", base(crlf, scheme="v2025"), False),
        "ok_0_no_headers": ("PASS", base(bare), True),
        "ok_0_expected_before_relu": ("PASS", base(lambda d: shutil.copy2(d / "psum_acc.txt", d / "psum.txt")), False),
        "bad_psum_bit": ("FAIL", base(lambda d: flip(d / "psum.txt", 7, 0)), False),
        "bad_out_bit_2025_names": ("FAIL", base(lambda d: flip(d / "out.txt", 12, 40), scheme="v2025"), False),
        "bad_weight_bit": ("FAIL", base(lambda d: flip(d / "weight.txt", 40, 31)), False),
        "bad_activation_bit": ("FAIL", base(lambda d: flip(d / "input.txt", 14, 31)), False),
        "psum_truncated": ("FAIL", base(lambda d: edit(d / "psum.txt", lambda lines, data: lines[:data[-1]])), False),
        "psum_extra_line": ("FAIL", base(lambda d: edit(d / "psum.txt", lambda lines, data: lines + [lines[data[-1]]])), False),
        "psum_of_other_image": ("FAIL", base(lambda d: copy(d, f"{S1}/v2026/psum.txt", "psum.txt")), False),
        "out_of_other_image_2025_names": ("FAIL", base(lambda d: copy(d, f"{S2}/v2025/out.txt", "out.txt"), scheme="v2025"), False),
        "psum_not_binary": ("FAIL", base(lambda d: edit(d / "psum.txt", lambda lines, data: [
            "0102" + line[4:] if i == data[3] else line for i, line in enumerate(lines)])), False),
        "missing_kij5_2025_names": ("FAIL", base(lambda d: (d / "weight_itile0_otile0_kij5.txt").unlink(), scheme="v2025"), False),
        "missing_everything": ("FAIL", lambda d: None, False),
        "ambiguous_activation": ("FAIL", base(lambda d: shutil.copy2(d / "input.txt", d / "activation.txt")), False),
        "ambiguous_expected": ("FAIL", base(lambda d: copy(d, f"{S0}/v2025/out.txt", "out.txt")), False),
        "missing_psum_kij_intermediate": ("FAIL", base(lambda d: (d / "psum_kij.txt").unlink()), True)})
    for name in ("psum", "input", "weight", "acc_address"):
        result[f"missing_{name}"] = ("FAIL", base(lambda d, name=name: (d / f"{name}.txt").unlink()), False)
    return result


def run(command, cwd):
    done = subprocess.run([str(part) for part in command], cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          text=True, encoding="utf-8", errors="replace", timeout=300)
    return done.returncode, done.stdout


def verdict(text):
    passed = "CORE_TB_PASS errors=0" in text and not any(marker in text for marker in BAD_MARKERS)
    marker = re.search(r"CORE_TB_(?:PASS|FAIL) errors=(\d+)(?: checks=(\d+))?", text)
    return {"verdict": "PASS" if passed else "FAIL", "errors": int(marker[1]) if marker else None,
            "checks": int(marker[2]) if marker and marker[2] else None}


def shorten(text, keep=15):
    """Mismatch lists print two 256-bit words per error; the counts are already in summary.json."""
    lines = text.rstrip().splitlines()
    if len(lines) > 2 * keep:
        lines[keep:-keep] = [f"... {len(lines) - 2 * keep} lines omitted ..."]
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--tag", required=True)
    parser.add_argument("--jobs", type=int, default=2)
    parser.add_argument("--iverilog", default=shutil.which("iverilog") or "F:/iverilog/bin/iverilog.exe")
    parser.add_argument("--vvp", default=shutil.which("vvp") or "F:/iverilog/bin/vvp.exe")
    args = parser.parse_args(argv)
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,56}", args.tag) or args.jobs < 1:
        parser.error("Use a simple tag and at least one worker")
    work, evidence = (ROOT / "Part3_Verification" / kind / f"fault-tests-{args.tag}" for kind in ("work", "evidence"))
    if work.exists() or evidence.exists():
        parser.error("Choose a new tag to preserve existing results")
    rtl = [ROOT / line.strip() for line in FILELIST.read_text(encoding="utf-8").splitlines()
           if line.strip() and not line.startswith("#")] + [TB]
    digests = {path.relative_to(ROOT).as_posix(): hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
               for path in rtl}

    def folder(name, mutation=None):
        """A complete submission-style copy; returns its sim/ directory and the compiler output."""
        root = work / name
        for part in ("verilog", "sim", "datafiles"):
            (root / part).mkdir(parents=True)
        for path in rtl:
            shutil.copy2(path, root / "verilog" / path.name)
        if mutation:
            target, edits = root / "verilog" / mutation[0], mutation[1]
            text = target.read_text(encoding="utf-8")
            for old, new in edits:
                if text.count(old) != 1:
                    raise ValueError(f"{name}: pattern occurs {text.count(old)} times in {mutation[0]}: {old}")
                text = text.replace(old, new)
            target.write_text(text, encoding="utf-8", newline="\n")
        (root / "sim/filelist").write_text("".join(f"../verilog/{path.name}\n" for path in rtl), encoding="ascii", newline="\n")
        code, output = run([args.iverilog, "-o", "compiled", "-c", "filelist"], root / "sim")
        if code:
            raise RuntimeError(f"{name} does not compile:\n{output}")
        return root / "sim", output

    compiled, compiler_output = folder("unchanged")

    def simulate(job):
        name, expected, setup, intermediate, mutation = job
        if mutation:
            sim, _ = folder(name, mutation)
        else:
            sim = work / name / "sim"
            (work / name / "datafiles").mkdir(parents=True)
            sim.mkdir()
            shutil.copy2(compiled / "compiled", sim / "compiled")
        setup(sim.parent / "datafiles")
        plusargs = ["+check_intermediate"] if intermediate else []
        _, text = run([args.vvp, "compiled", *plusargs], sim)
        row = {"expected": expected, "plusargs": plusargs, **verdict(text)}
        return name, {**row, "ok": row["verdict"] == expected}, text

    jobs = [(name, *case, None) for name, case in cases().items()]
    for name, mutation in MUTATIONS.items():
        for intermediate in (False, True):
            jobs.append((f"mutant_{name}{'_intermediate' if intermediate else ''}", "FAIL",
                         lambda d: put(d, S0), intermediate, mutation))
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        done = list(pool.map(simulate, jobs))
    evidence.mkdir(parents=True)
    (evidence / "transcripts.txt").write_text(
        "".join(f"=== {name} ===\n{shorten(text)}\n" for name, _, text in done), encoding="utf-8", newline="\n")
    results = {name: row for name, row, _ in done}
    summary = {"ok": all(row["ok"] for row in results.values()), "psum_bits": PSUM_BW,
               "simulator": run([args.iverilog, "-V"], work)[1].splitlines()[0],
               "commands": ["iverilog -o compiled -c filelist", "vvp compiled [+check_intermediate]"],
               "compiler_output": compiler_output, "valid_inputs": sum(row["expected"] == "PASS" for row in results.values()),
               "damaged_inputs": sum(row["expected"] == "FAIL" and not name.startswith("mutant_") for name, row in results.items()),
               "mutants": len(MUTATIONS), "sources_lf_sha256": digests, "results": results}
    (evidence / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8", newline="\n")
    for name, row in results.items():
        print(f"{'OK ' if row['ok'] else 'BAD'} {name:56s} {row['verdict']} errors={row['errors']} checks={row['checks']}")
    print(f"FAULT_TESTS_{'PASS' if summary['ok'] else 'FAIL'} {len(results)} simulations, {evidence.relative_to(ROOT).as_posix()}")
    return 0 if summary["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
