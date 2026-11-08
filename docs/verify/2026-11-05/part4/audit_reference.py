"""Independent read-only Part4 vector audit; all writes stay alongside this probe."""
from pathlib import Path
import contextlib
import hashlib
import io
import json
import shutil
import subprocess
import sys
from unittest import mock

import numpy as np

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[3]
sys.path.insert(0, str(ROOT))
from Part4_Verification.scripts import run_template_tb as runner
from Part4_Verification.scripts.verify_course_vgg import preflight
from Part3_TB.make_submission import verdict as submission_verdict


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def equal(got, want, label):
    assert np.array_equal(got, want), f"{label}: mismatch"


def data_lines(path, bits, count):
    lines = [line.strip() for line in Path(path).read_text(encoding="ascii").splitlines()
             if line.strip() and not line.strip().startswith("#")]
    assert len(lines) == count, f"{path}: count {len(lines)} != {count}"
    assert all(len(line) == bits and set(line) <= {"0", "1"} for line in lines), str(path)
    return lines


def decode(path, lane_bits, count, signed):
    lines = data_lines(path, lane_bits * 8, count)
    output = []
    for line in lines:
        word = int(line, 2)
        row = []
        for lane in range(8):
            value = (word >> (lane * lane_bits)) & ((1 << lane_bits) - 1)
            if signed and value >= 1 << (lane_bits - 1):
                value -= 1 << lane_bits
            row.append(value)
        output.append(row)
    return np.array(output, dtype=np.int64)


def numeric_audit():
    vectors = ROOT / "Part4_Verification/vectors/course-template-best"
    m = load_json(vectors / "manifest.json")
    checkpoint = ROOT / "Part1_VGGnet/artifacts/runs/vgg16_qat_w4a4_20261031_011045/best.pt"
    actual_sha = digest(checkpoint)
    assert actual_sha == m["checkpoint_sha256"]
    generator_hash_match = digest(ROOT / m["generator"]["path"]) == m["generator"]["sha256"]
    assert (m["psum_bw"], m["len_nij"], m["len_kij"], m["len_onij"]) == (16, 36, 9, 16)
    samples = []
    hashes_checked = 2
    for name, entry in m["samples"].items():
        source = ROOT / entry["source_folder"]
        native = load_json(source / "manifest.json")
        assert digest(source / "manifest.json") == entry["source_manifest_sha256"]
        assert native["checkpoint"]["sha256"] == actual_sha
        hashes_checked += 1
        for filename, meta in native["files"].items():
            assert digest(source / filename) == meta["sha256"], f"native SHA: {name}/{filename}"
            hashes_checked += 1
        for filename, expected_sha in entry["source_files_sha256"].items():
            assert digest(source / filename) == expected_sha
            hashes_checked += 1
        for filename, expected_sha in entry["files_sha256"].items():
            assert digest(vectors / name / filename) == expected_sha, f"template SHA: {name}/{filename}"
            hashes_checked += 1
        act = np.loadtxt(source / "input.txt", dtype=np.int64).reshape(8, 4, 4)
        weight = np.loadtxt(source / "weight.txt", dtype=np.int64).reshape(8, 8, 3, 3)
        assert act.min() >= 0 and act.max() <= 15 and weight.min() >= -8 and weight.max() <= 7
        padded = np.pad(act, ((0, 0), (1, 1), (1, 1)))
        # Independent matrix-product reference, no repository golden/generator calls.
        per_kernel = np.empty((9, 36, 8), dtype=np.int64)
        for kernel in range(9):
            ky, kx = divmod(kernel, 3)
            per_kernel[kernel] = padded.reshape(8, 36).T @ weight[:, :, ky, kx].T
        per_output_kernel = np.empty((9, 8, 4, 4), dtype=np.int64)
        addresses = []
        for y in range(4):
            for x in range(4):
                for kernel in range(9):
                    ky, kx = divmod(kernel, 3)
                    nij = (y + ky) * 6 + x + kx
                    addresses.append(kernel * 36 + nij)
                    per_output_kernel[kernel, :, y, x] = per_kernel[kernel, nij]
        acc = per_output_kernel.sum(axis=0)
        relu = np.maximum(acc, 0)
        equal(np.loadtxt(source / "psum_raw.txt", dtype=np.int64).reshape(8, 4, 4), acc, "native raw")
        equal(np.loadtxt(source / "psum.txt", dtype=np.int64).reshape(8, 4, 4), relu, "native ReLU")
        equal(np.loadtxt(source / "kernel_psum.txt", dtype=np.int64).reshape(9, 8, 4, 4), per_output_kernel, "native per-kernel")
        schemes = {}
        for scheme in ("v2026", "v2025"):
            d = vectors / name / scheme
            act_name, final_name = ("input.txt", "psum.txt") if scheme == "v2026" else ("activation_tile0.txt", "out.txt")
            equal(decode(d / act_name, 4, 36, False), padded.reshape(8, 36).T, "binary activation")
            expected_weights = weight.transpose(2, 3, 0, 1).reshape(72, 8)
            if scheme == "v2026":
                decoded_weights = decode(d / "weight.txt", 4, 72, True)
            else:
                decoded_weights = np.concatenate([decode(d / f"weight_itile0_otile0_kij{k}.txt", 4, 8, True) for k in range(9)])
            equal(decoded_weights, expected_weights, "binary weight")
            equal(decode(d / "psum_kij.txt", 16, 324, True), per_kernel.reshape(324, 8), "binary per-kernel raw")
            equal(decode(d / "psum_acc.txt", 16, 16, True), acc.reshape(8, 16).T, "binary accumulated")
            equal(decode(d / final_name, 16, 16, True), relu.reshape(8, 16).T, "binary ReLU")
            equal([int(line, 2) for line in data_lines(d / "acc_address.txt", 11, 144)], addresses, "accumulator addresses")
            assert runner.oracle_consistent(d) is True
            schemes[scheme] = {"status": "PASS", "activation_values": 288, "weight_values": 576,
                               "raw_values": 2592, "acc_values": 128, "relu_values": 128, "addresses": 144}
        sa = native["quantization"]["activation"]["scale"]
        sw = native["quantization"]["weight"]["scale"]
        recovered = relu.astype(np.float64)[None] * sa * sw
        saved_recovery = np.load(source / "psum_recovered.npy", allow_pickle=False)
        hooked = np.load(source / "next_input.npy", allow_pickle=False)
        equal(recovered, saved_recovery, "saved recovered float64")
        maximum_error = float(np.max(np.abs(recovered - hooked.astype(np.float64))))
        assert maximum_error < 1e-5
        assert maximum_error == native["verification"]["maximum_absolute_error"]
        samples.append({"sample": name, "label": native["sample"]["label"], "split": native["sample"]["split"],
                        "activation_range": [int(act.min()), int(act.max())],
                        "weight_range": [int(weight.min()), int(weight.max())],
                        "raw_range": [int(acc.min()), int(acc.max())],
                        "maximum_absolute_prehook_recovery_error": maximum_error,
                        "native_checks": {"raw": 128, "relu": 128, "per_kernel": 1152}, "schemes": schemes})
    old = preflight(ROOT / "Part4_Verification/vectors/vgg-one-epoch/manifest.json")
    return {"status": "PASS", "checkpoint": str(checkpoint.relative_to(ROOT)), "checkpoint_sha256": actual_sha,
            "generator_sha256_matches": generator_hash_match,
            "generator_sha256_recorded": m["generator"]["sha256"],
            "generator_sha256_current": digest(ROOT / m["generator"]["path"]),
            "hash_comparisons": hashes_checked, "samples": samples,
            "historical_command_bus_manifest_preflight": "PASS",
            "historical_checkpoint_sha256": old["model_metadata"]["checkpoint_output"]["sha256"],
            "scope": "Current native exports, saved hook tensors, binary templates and actual checkpoint hash; no fresh model forward or RTL simulation in this probe."}


def run_mock_probe(label, vectors, *, sim_returncode=0, sim_text="CORE_TB_PASS errors=0 checks=420\n", iverilog_rc=0):
    work = OUT / "runner-probes" / label
    transcript = io.StringIO()

    def fake_run(cmd, cwd, log, timeout=900):
        executable = str(cmd[0])
        if executable == "xsim":
            rc, text = sim_returncode, sim_text
        elif executable == "iverilog":
            rc, text = iverilog_rc, "mock compile failed\n" if iverilog_rc else "mock compile success\n"
        elif executable == "vvp":
            rc, text = 0, "CORE_TB_PASS errors=0 checks=420\n"
        else:
            rc, text = 0, "mock compile/version success\n"
        Path(log).write_text("AUDIT MOCK, NOT RTL SIMULATION\n" + text, encoding="utf-8")
        return rc, text

    with mock.patch.object(runner, "run", side_effect=fake_run), mock.patch.object(runner, "tool", side_effect=lambda b, n: n), \
         mock.patch.object(runner.shutil, "which", side_effect=lambda n: n), contextlib.redirect_stdout(transcript):
        code = runner.main(["--vectors", str(vectors), "--no-negative", "--no-evidence", "--work-root", str(work)])
    (OUT / f"probe-{label}.log").write_text(transcript.getvalue(), encoding="utf-8")
    summary_path = next(work.glob("run-*/summary.json"))
    summary = load_json(summary_path)
    return {"runner_exit": code, "summary_status": summary["status"], "compile": summary["compile"],
            "case_count": len(summary["cases"]), "first_case": summary["cases"][0],
            "summary": str(summary_path.relative_to(OUT)), "simulation": "MOCKED; tests runner acceptance only"}


def harness_audit():
    vectors = ROOT / "Part4_Verification/vectors/course-template-best"
    probes = {}
    probes["nonzero_simulator_exit_accepted"] = run_mock_probe("nonzero-sim", vectors, sim_returncode=37)
    probes["zero_checks_and_nonzero_error_pass_line_accepted"] = run_mock_probe(
        "invalid-completion", vectors, sim_text="CORE_TB_PASS errors=19 checks=0\n")
    probes["iverilog_compile_failure_ignored"] = run_mock_probe("iverilog-compile-fail", vectors, iverilog_rc=17)
    changed = OUT / "coherently-replaced-vectors"
    shutil.copytree(vectors, changed)
    # Keep the manifest, replace a sample's complete actual data with another sample's.
    for scheme in ("v2025", "v2026"):
        for file in (vectors / "sample-00001" / scheme).iterdir():
            shutil.copy2(file, changed / "sample-00000" / scheme / file.name)
    stale_meta = load_json(changed / "manifest.json")["samples"]["sample-00000"]["files_sha256"]
    mismatches = [f for f, sha in stale_meta.items() if digest(changed / "sample-00000" / f) != sha]
    assert mismatches
    probes["manifest_file_hashes_not_enforced"] = run_mock_probe("stale-manifest", changed)
    probes["manifest_file_hashes_not_enforced"]["actual_manifest_hash_mismatches"] = mismatches
    probes["substring_classifier"] = {text: runner.classify(text) for text in (
        "CORE_TB_PASS errors=7 checks=0", "NOT_CORE_TB_PASS", "CORE_TB_PASS errors=0 checks=420\nFatal: shutdown failed",
        "CORE_TB_PASS errors=0 checks=420\nCORE_TB_PASS errors=0 checks=420")}
    probes["submission_verdict"] = {text: submission_verdict(text) for text in (
        "CORE_TB_PASS errors=7 checks=0", "CORE_TB_PASS errors=0 checks=16\nFatal: shutdown failed")}
    return probes


if __name__ == "__main__":
    result = {"head": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
              "numeric": numeric_audit(), "runner_acceptance_probes": harness_audit()}
    (OUT / "audit-reference.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"numeric": result["numeric"], "harness_probe_summaries": {
        key: {k: value[k] for k in ("runner_exit", "summary_status", "case_count") if k in value}
        for key, value in result["runner_acceptance_probes"].items()}}, indent=2))
