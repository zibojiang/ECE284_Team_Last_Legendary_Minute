"""Run the course-template testbench (Part3_Verification/core_tb.v) on template-format vectors.

For each sample x naming scheme: copy the data files into <run>/datafiles, run the compiled
XSim snapshot from <run>/sim (the TB reads ../datafiles/ like a submission), and require
CORE_TB_PASS with no MISMATCH/FILE_ERROR/WATCHDOG lines. Positive cases run with
+check_intermediate (raw psum, accumulated and ReLU checks); one TA-style case per scheme runs
without it. Negative cases (TA style, no plusargs) must print CORE_TB_FAIL: corrupted expected /
weight (two kij) / activation files (each single-bit flip is first confirmed visible by an
independent Python oracle), truncated expected file, another image's psum.txt dropped in,
and two ambiguous-name folders. A drop-in of another image under the course README names
(activation.txt, weight.txt, psum.txt) must PASS. The oracle must agree with every verdict.
Icarus Verilog is used too when `iverilog`/`vvp` are on PATH.

Writes work/template/run-*/ (git-ignored) and copies small logs + summary.json into
Part3_Verification/evidence/template-tb-<stamp>/.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import uuid

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
DEFAULT_VECTORS = ROOT / "Part3_Verification/vectors/course-template-psum32"
PSUM_BW = 32   # psum lane width of the vectors, core_tb.v and the RTL default
TB = ROOT / "Part3_Verification/core_tb.v"
FILELIST = ROOT / "Part2_RTL/filelists/core.f"
BAD_MARKERS = ("CORE_TB_FAIL", "MISMATCH", "FILE_ERROR", "WATCHDOG", "Data ERROR", "PARAMETER_ERROR")


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify_digest(path: Path, expected: str) -> dict:
    """Accept checkout line endings only; retain the actual byte hash as evidence."""
    raw = path.read_bytes()
    lf = raw.replace(b"\r\n", b"\n")
    candidates = {"raw": raw, "LF": lf, "CRLF": lf.replace(b"\n", b"\r\n")}
    matched = next((name for name, data in candidates.items()
                    if hashlib.sha256(data).hexdigest() == expected), None)
    if matched is None:
        raise ValueError(f"SHA256 mismatch: {path}")
    return {"raw_sha256": hashlib.sha256(raw).hexdigest(), "matched_as": matched}


def resolve_part1_source(recorded: str) -> Path:
    """Resolve the one renamed directory while retaining frozen manifest bytes."""
    path = Path(recorded)
    if path.parts and path.parts[0] == "Part1_VGGnet":
        path = Path("Part1_Models", *path.parts[1:])
    source = (ROOT / path).resolve()
    if not source.is_relative_to(ROOT):
        raise ValueError("Part1 source folder must be inside this repository")
    return source


def preflight(vectors: Path, selected=None) -> tuple[dict, list[str], dict]:
    """Tie the complete three-image fixture to its recorded Part1 integer exports."""
    from Part3_Verification.scripts.gen_template_vectors import EXPECTED_CHECKPOINT_SHA, golden, pack

    manifest = json.loads((vectors / "manifest.json").read_text(encoding="utf-8"))
    required = {f"sample-{i:05d}" for i in range(3)}
    if manifest.get("schema") != "course-template-vectors-v1" or set(manifest.get("samples", {})) != required:
        raise ValueError("Expected the complete three-sample course-template manifest")
    if (manifest.get("checkpoint_sha256") != EXPECTED_CHECKPOINT_SHA or
            [manifest.get(k) for k in ("psum_bw", "len_nij", "len_kij", "len_onij")] != [PSUM_BW, 36, 9, 16]):
        raise ValueError("Unexpected checkpoint or template geometry")
    samples = sorted(required) if selected is None else list(selected)
    if not samples or len(samples) != len(set(samples)) or not set(samples) <= required:
        raise ValueError("Sample selection must contain distinct manifest sample names")
    expected_files = {"v2026/" + n for n in
                      ("input.txt", "weight.txt", "psum.txt", "acc_address.txt", "psum_acc.txt", "psum_kij.txt")}
    expected_files |= {"v2025/" + n for n in
                       ("activation_tile0.txt", "out.txt", "acc_address.txt", "psum_acc.txt", "psum_kij.txt")}
    expected_files |= {f"v2025/weight_itile0_otile0_kij{k}.txt" for k in range(9)}
    audit = {"selected_samples": samples, "complete_sample_selection": set(samples) == required,
             "hash_policy": "raw or LF/CRLF-equivalent bytes; no other normalization", "files": {},
             "part1_crosscheck": {}}
    for name in sorted(required):
        item = manifest["samples"][name]
        if item.get("sample") != int(name[-5:]) or set(item.get("files_sha256", {})) != expected_files:
            raise ValueError(f"Incomplete or inconsistent sample manifest: {name}")
        actual_files = {p.relative_to(vectors / name).as_posix()
                        for scheme in ("v2026", "v2025") for p in (vectors / name / scheme).glob("*.txt")}
        if actual_files != expected_files:
            raise ValueError(f"Unexpected/missing vector files: {name}")
        for rel, digest in item["files_sha256"].items():
            audit["files"][f"{name}/{rel}"] = verify_digest(vectors / name / rel, digest)
        source = resolve_part1_source(item["source_folder"])
        native_path = source / "manifest.json"
        audit["files"][str(native_path.relative_to(ROOT))] = verify_digest(native_path, item["source_manifest_sha256"])
        native = json.loads(native_path.read_text(encoding="utf-8"))
        if native.get("checkpoint", {}).get("sha256") != EXPECTED_CHECKPOINT_SHA or native.get("target_layer") != "features.27":
            raise ValueError(f"Part1 checkpoint/layer mismatch: {name}")
        if native.get("sample", {}).get("index") != item["sample"]:
            raise ValueError(f"Part1 sample identity mismatch: {name}")
        values = {}
        counts = {"input.txt": 128, "weight.txt": 576, "psum.txt": 128,
                  "psum_raw.txt": 128, "kernel_psum.txt": 1152}
        if set(item.get("source_files_sha256", {})) != set(counts):
            raise ValueError(f"Incomplete Part1 source manifest: {name}")
        for filename, count in counts.items():
            expected = item["source_files_sha256"][filename]
            if native["files"][filename]["sha256"] != expected:
                raise ValueError(f"Part1 manifest disagrees with fixture: {name}/{filename}")
            audit["files"][str((source / filename).relative_to(ROOT))] = verify_digest(source / filename, expected)
            values[filename] = [int(v) for v in (source / filename).read_text(encoding="ascii").split()]
            if len(values[filename]) != count:
                raise ValueError(f"Part1 value count mismatch: {name}/{filename}")
        act, wgt = values["input.txt"], values["weight.txt"]
        if not all(0 <= a <= 15 for a in act) or not all(-8 <= w <= 7 for w in wgt):
            raise ValueError(f"Part1 values outside U4/S4 range: {name}")
        pad, raw, acc, relu, addresses = golden(act, wgt)
        for onij in range(16):
            for oc in range(8):
                if acc[onij][oc] != values["psum_raw.txt"][oc * 16 + onij] or relu[onij][oc] != values["psum.txt"][oc * 16 + onij]:
                    raise ValueError(f"Independent golden differs from Part1 outputs: {name}")
                for kij in range(9):
                    nij = (onij // 4 + kij // 3) * 6 + onij % 4 + kij % 3
                    if raw[kij][nij][oc] != values["kernel_psum.txt"][(kij * 8 + oc) * 16 + onij]:
                        raise ValueError(f"Independent per-kij golden differs from Part1: {name}")
        expected_payload = {
            "input.txt": [pack(row, 4, False) for row in pad],
            "weight.txt": [pack([wgt[(oc * 8 + ic) * 9 + kij] for ic in range(8)], 4, True)
                           for kij in range(9) for oc in range(8)],
            "psum.txt": [pack(row, PSUM_BW, True) for row in relu],
            "psum_acc.txt": [pack(row, PSUM_BW, True) for row in acc],
            "psum_kij.txt": [pack(row, PSUM_BW, True) for plane in raw for row in plane],
            "acc_address.txt": [format(a, "011b") for a in addresses],
        }
        for filename, payload in expected_payload.items():
            if _data_lines(vectors / name / "v2026" / filename) != payload:
                raise ValueError(f"Packed fixture differs from Part1-derived golden: {name}/{filename}")
            alias = {"input.txt": "activation_tile0.txt", "psum.txt": "out.txt"}.get(filename, filename)
            if filename == "weight.txt":
                for kij in range(9):
                    if _data_lines(vectors / name / "v2025" / f"weight_itile0_otile0_kij{kij}.txt") != payload[kij * 8:(kij + 1) * 8]:
                        raise ValueError(f"Per-kij weights differ from Part1: {name}/{kij}")
            elif _data_lines(vectors / name / "v2025" / alias) != payload:
                raise ValueError(f"Alternate-name fixture differs from Part1: {name}/{alias}")
        for scheme in ("v2026", "v2025"):
            if oracle_consistent(vectors / name / scheme) is not True:
                raise ValueError(f"Independent oracle rejects {name}/{scheme}")
        audit["part1_crosscheck"][name] = "PASS: input/weight, 128 accumulated, 128 ReLU, 1152 per-kij values"
    return manifest, samples, audit


def rtl_sources() -> list[Path]:
    lines = [l.strip() for l in FILELIST.read_text(encoding="utf-8").splitlines()]
    return [ROOT / l for l in lines if l and not l.startswith("#")]


def tool(bin_dir: Path | None, name: str) -> str:
    if bin_dir:
        for ext in (".bat", ".exe", ""):
            cand = bin_dir / (name + ext)
            if cand.exists():
                return str(cand)
    found = shutil.which(name)
    if not found:
        raise SystemExit(f"RUNNER_FAIL tool not found: {name}")
    return found


def run(cmd: list[str], cwd: Path, log: Path, timeout: int = 900) -> tuple[int, str]:
    proc = subprocess.run(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          timeout=timeout, text=True, errors="replace")
    log.write_text(" ".join(cmd) + "\n" + proc.stdout, encoding="utf-8")
    return proc.returncode, proc.stdout


def corrupt_line(path: Path, line_index: int, column: int) -> None:
    """Flip one bit character of the given data line (after the 3 header lines)."""
    lines = path.read_text(encoding="ascii").splitlines()
    target = 3 + line_index
    chars = list(lines[target])
    chars[column] = "1" if chars[column] == "0" else "0"
    lines[target] = "".join(chars)
    path.write_text("\n".join(lines) + "\n", encoding="ascii", newline="\n")


def truncate(path: Path, keep_data_lines: int) -> None:
    lines = path.read_text(encoding="ascii").splitlines()
    path.write_text("\n".join(lines[:3 + keep_data_lines]) + "\n", encoding="ascii", newline="\n")


# ---- independent oracle: is a data folder self-consistent? (any accepted naming) ----
def _data_lines(path: Path) -> list[str]:
    return [l.strip() for l in path.read_text(encoding="ascii").splitlines()
            if l.strip() and not l.strip().startswith("#")]


def _signed(v: int, bits: int) -> int:
    return v - (1 << bits) if v >> (bits - 1) else v


def oracle_consistent(d: Path, psum_bw: int = PSUM_BW) -> bool | None:
    """True if expected == ReLU(conv(activation, weight)) for the files the TB would pick;
    None if the folder is not a valid single-choice set (the TB must FAIL on it)."""
    acts = [d / n for n in ("input.txt", "activation.txt", "activation_tile0.txt") if (d / n).exists()]
    exps = [d / n for n in ("psum.txt", "out.txt") if (d / n).exists()]
    single, per_kij = (d / "weight.txt").exists(), (d / "weight_itile0_otile0_kij0.txt").exists()
    if len(acts) != 1 or len(exps) != 1 or single == per_kij:
        return None
    a_lines = _data_lines(acts[0])
    w_lines = _data_lines(d / "weight.txt") if single else \
        [l for k in range(9) for l in _data_lines(d / f"weight_itile0_otile0_kij{k}.txt")]
    e_lines = _data_lines(exps[0])
    if len(a_lines) != 36 or len(w_lines) != 72 or len(e_lines) != 16:
        return False
    act = [[int(l, 2) >> (4 * r) & 15 for r in range(8)] for l in a_lines]                      # [nij][ic]
    wgt = [[_signed(int(w_lines[8 * k + o], 2) >> (4 * r) & 15, 4) for r in range(8)]
           for k in range(9) for o in range(8)]                                               # [k*8+oc][ic]
    for onij in range(16):
        oi, oj = divmod(onij, 4)
        exp = [_signed(int(e_lines[onij], 2) >> (psum_bw * c) & ((1 << psum_bw) - 1), psum_bw) for c in range(8)]
        for oc in range(8):
            acc = sum(act[(oi + k // 3) * 6 + oj + k % 3][ic] * wgt[k * 8 + oc][ic] for k in range(9) for ic in range(8))
            want = max(_signed(acc & ((1 << psum_bw) - 1), psum_bw), 0)
            if exp[oc] != want:
                return False
    return True


def corrupt_visible(path: Path, data_dir: Path) -> str:
    """Flip single bits of `path` until the oracle confirms the folder became inconsistent."""
    original = path.read_text(encoding="ascii")
    lines = original.splitlines()
    data_idx = [i for i, l in enumerate(lines) if l.strip() and not l.startswith("#")]
    for i in data_idx:
        for col in range(len(lines[i])):
            trial = list(lines)
            trial[i] = lines[i][:col] + ("1" if lines[i][col] == "0" else "0") + lines[i][col + 1:]
            path.write_text("\n".join(trial) + "\n", encoding="ascii", newline="\n")
            if oracle_consistent(data_dir) is False:
                return f"{path.name}: data line {data_idx.index(i)} column {col}"
    path.write_text(original, encoding="ascii", newline="\n")
    raise SystemExit(f"RUNNER_FAIL no visible single-bit corruption found in {path}")


def classify(text: str, native_exit: int = 0) -> dict:
    pass_lines = re.findall(r"(?m)^CORE_TB_PASS errors=0 checks=([1-9][0-9]*)\b", text)
    fail_lines = re.findall(r"(?m)^CORE_TB_FAIL errors=[1-9][0-9]*\b[^\r\n]*", text)
    tool_error = bool(re.search(r"(?im)^\s*(?:ERROR:|FATAL:|Segmentation fault|Traceback)|PARAMETER_ERROR|WATCHDOG|reason=global_timeout", text))
    passed = native_exit == 0 and len(pass_lines) == 1 and not tool_error and not any(m in text for m in BAD_MARKERS)
    info = {"pass_marker": bool(pass_lines), "fail_marker": bool(fail_lines),
            "native_exit": native_exit, "tool_error": tool_error,
            "expected_failure": native_exit == 0 and len(fail_lines) == 1 and not pass_lines and not tool_error,
            "mismatch_lines": text.count("MISMATCH") + text.count("Data ERROR")}
    m = re.search(r"CORE_TB_PASS errors=0 checks=(\d+)", text)
    if m:
        info["checks"] = int(m.group(1))
    m = re.search(r"CORE_TB_FAIL errors=(\d+)", text)
    if m:
        info["errors"] = int(m.group(1))
    m = re.search(r"CORE_TB_CYCLES (.*)", text)
    if m:
        info["cycles"] = dict(kv.split("=") for kv in m.group(1).split())
    m = re.search(r"CORE_TB_INFO scheme=(\d+)", text)
    if m:
        info["scheme_detected"] = m.group(1)
    info["status"] = "PASS" if passed else "FAIL"
    return info


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--vectors", type=Path, default=DEFAULT_VECTORS)
    parser.add_argument("--vivado-bin", type=Path, default=os.environ.get("VIVADO_BIN"))
    parser.add_argument("--samples", nargs="*", help="sample folder names (default: all)")
    parser.add_argument("--no-negative", action="store_true")
    parser.add_argument("--work-root", type=Path, default=ROOT / "Part3_Verification/work/template")
    parser.add_argument("--evidence-root", type=Path, default=ROOT / "Part3_Verification/evidence")
    parser.add_argument("--no-evidence", action="store_true")
    args = parser.parse_args(argv)
    vectors = args.vectors.resolve()
    try:
        vec_manifest, samples, preflight_result = preflight(vectors, args.samples)
    except (ValueError, KeyError, OSError) as exc:
        raise SystemExit(f"RUNNER_FAIL preflight: {exc}") from exc
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:6]
    work = args.work_root.resolve() / ("run-" + stamp)
    sim, data, logs = work / "sim", work / "datafiles", work / "logs"
    for d in (sim, data, logs):
        d.mkdir(parents=True)
    if any(ord(ch) > 127 or ch == " " for ch in str(work)):
        raise SystemExit(f"RUNNER_FAIL work path must be ASCII without spaces: {work}")
    sources = rtl_sources() + [TB]
    summary = {"status": "RUNNING", "created_utc": stamp, "work": str(work),
               "vectors": vectors.relative_to(ROOT).as_posix() if vectors.is_relative_to(ROOT) else str(vectors),
               "vectors_manifest_sha256": sha256(vectors / "manifest.json"),
               "sources_sha256": {s.relative_to(ROOT).as_posix(): sha256(s) for s in sources},
               "runner_sha256": sha256(Path(__file__).resolve()), "preflight": preflight_result,
               "simulators": {}, "cases": []}

    # ---- XSim: Verilog-2001 compile (no --sv), elaborate once ----
    vbin = args.vivado_bin
    xvlog, xelab, xsim = (tool(vbin, n) for n in ("xvlog", "xelab", "xsim"))
    rc, out = run([xvlog, "--version"], sim, logs / "xsim_version.log")
    summary["simulators"]["xsim"] = out.strip().splitlines()[-1] if out.strip() else "unknown"
    rc, out = run([xvlog, "-d", "CORE_TB_NO_VCD", *[str(s) for s in sources]], sim, logs / "xvlog.log")
    if rc or "ERROR" in out:
        raise SystemExit(f"RUNNER_FAIL xvlog rc={rc}; see {logs / 'xvlog.log'}")
    rc, out = run([xelab, "work.core_tb", "-s", "core_tb_sim", "--mt", "off", "--debug", "off"], sim, logs / "xelab.log")
    if rc or "ERROR" in out:
        raise SystemExit(f"RUNNER_FAIL xelab rc={rc}; see {logs / 'xelab.log'}")
    summary["compile"] = {"xvlog": "PASS (Verilog-2001, no --sv)", "xelab": "PASS"}
    iverilog, vvp = shutil.which("iverilog"), shutil.which("vvp")
    summary["simulators"]["iverilog"] = "available" if (iverilog and vvp) else "NOT_INSTALLED (not run)"
    if iverilog and vvp:
        rc, out = run([iverilog, "-g2001", "-DCORE_TB_NO_VCD", "-o", "core_tb.vvp", *[str(s) for s in sources]],
                      sim, logs / "iverilog_compile.log")
        summary["compile"]["iverilog"] = "PASS" if rc == 0 else f"FAIL rc={rc}"
        if rc:
            raise SystemExit(f"RUNNER_FAIL iverilog rc={rc}; see {logs / 'iverilog_compile.log'}")

    def case(name: str, src: Path, mutate=None, plusargs: tuple[str, ...] = (), expect_pass: bool = True):
        shutil.rmtree(data)
        shutil.copytree(src, data)
        note = mutate(data) if mutate else None
        verdict = oracle_consistent(data)
        oracle_ok = (verdict is True) if expect_pass else (verdict is not True)
        results = {}
        rc, out = run([xsim, "core_tb_sim", "-R", *sum((["-testplusarg", p] for p in plusargs), [])],
                      sim, logs / f"{name}.xsim.log")
        results["xsim"] = classify(out, rc)
        if iverilog and vvp and summary["compile"].get("iverilog") == "PASS":
            rc, out = run([vvp, "core_tb.vvp", *["+" + p for p in plusargs]], sim, logs / f"{name}.vvp.log")
            results["iverilog"] = classify(out, rc)
        ok = oracle_ok and all(r["status"] == "PASS" if expect_pass else r["expected_failure"]
                               for r in results.values())
        record = {"case": name, "expect": "PASS" if expect_pass else "FAIL", "plusargs": list(plusargs),
                  "oracle_consistent": verdict, "mutation": note,
                  "result": "OK" if ok else "UNEXPECTED", "simulators": results}
        summary["cases"].append(record)
        tag = "OK " if ok else "BAD"
        detail = results["xsim"].get("checks", results["xsim"].get("errors"))
        print(f"{tag} {name}: expect={record['expect']} xsim={results['xsim']['status']} ({detail})", flush=True)
        return ok

    all_ok = True
    for sample in samples:
        for scheme in ("v2026", "v2025"):
            all_ok &= case(f"{sample}-{scheme}-full", vectors / sample / scheme, plusargs=("check_intermediate",))
    first = samples[0]
    last = next(s for s in sorted(vec_manifest["samples"], reverse=True) if s != first)
    for scheme, final, act, weights in (
            ("v2026", "psum.txt", "input.txt", ("weight.txt",)),
            ("v2025", "out.txt", "activation_tile0.txt", ("weight_itile0_otile0_kij4.txt", "weight_itile0_otile0_kij8.txt"))):
        src = vectors / first / scheme
        all_ok &= case(f"{first}-{scheme}-ta_default", src)
        if args.no_negative:
            continue
        # every corruption is first confirmed visible by the independent oracle
        all_ok &= case(f"{first}-{scheme}-bad_expected", src, expect_pass=False,
                       mutate=lambda d, f=final: corrupt_visible(d / f, d))
        for w in weights:
            all_ok &= case(f"{first}-{scheme}-bad_weight-{'all_kij' if w == 'weight.txt' else w.split('.')[0][-4:]}", src, expect_pass=False,
                           mutate=lambda d, f=w: corrupt_visible(d / f, d))
        all_ok &= case(f"{first}-{scheme}-bad_activation", src, expect_pass=False,
                       mutate=lambda d, f=act: corrupt_visible(d / f, d))
        all_ok &= case(f"{first}-{scheme}-truncated_expected", src, expect_pass=False,
                       mutate=lambda d, f=final: truncate(d / f, 10))
    if not args.no_negative:
        # Grader drop-in cases (course README names: activation.txt, weight.txt, psum.txt)
        def readme_names(d, s2=vectors / last / "v2026"):
            for f in ("input.txt", "weight.txt", "psum.txt"):
                (d / f).unlink()
            shutil.copy2(s2 / "input.txt", d / "activation.txt")
            shutil.copy2(s2 / "weight.txt", d / "weight.txt")
            shutil.copy2(s2 / "psum.txt", d / "psum.txt")
            return f"{last} files under README names replace ours"
        all_ok &= case(f"dropin-readme-names-{last}", vectors / first / "v2026", mutate=readme_names)
        # (all images share the same layer weights, so a weight-only swap is not a negative case)
        def psum_only(d, s2=vectors / last / "v2026"):
            shutil.copy2(s2 / "psum.txt", d / "psum.txt")
            return f"only psum.txt replaced by {last}'s (expected file of another image)"
        all_ok &= case("dropin-psum-of-other-image", vectors / first / "v2026", expect_pass=False, mutate=psum_only)
        def messy_format(d):
            for f in ("input.txt", "weight.txt", "psum.txt"):
                lines = [l for l in (d / f).read_text(encoding="ascii").splitlines() if not l.startswith("#")]
                out = ["# header with spaces, as a grader might write it", "#", ""]
                for i, l in enumerate(lines):
                    if f == "weight.txt" and i % 8 == 0:
                        out += [f"# kij {i // 8}", ""]
                    out.append(l)
                (d / f).write_bytes(("\r\n".join(out) + "\r\n").encode("ascii"))
            return "comment lines with spaces, per-kij comments, blank lines, CRLF"
        all_ok &= case("format-comments-blank-crlf", vectors / first / "v2026", mutate=messy_format)
        def ambiguous_act(d):
            shutil.copy2(d / "input.txt", d / "activation.txt")
            return "activation.txt added next to input.txt"
        all_ok &= case("ambiguous-activation", vectors / first / "v2026", expect_pass=False, mutate=ambiguous_act)
        def ambiguous_expected(d, s2=vectors / first / "v2025"):
            shutil.copy2(s2 / "out.txt", d / "out.txt")
            return "out.txt added next to psum.txt"
        all_ok &= case("ambiguous-expected", vectors / first / "v2026", expect_pass=False, mutate=ambiguous_expected)
    summary["status"] = "PASS" if all_ok else "FAIL"
    (work / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    if not args.no_evidence:
        evidence = args.evidence_root.resolve() / ("template-tb-" + stamp)
        evidence.mkdir(parents=True)
        shutil.copy2(work / "summary.json", evidence / "summary.json")
        shutil.copytree(logs, evidence / "logs")
        print(f"EVIDENCE {evidence}")
    print(f"TEMPLATE_TB_{summary['status']} cases={len(summary['cases'])} work={work}")
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
