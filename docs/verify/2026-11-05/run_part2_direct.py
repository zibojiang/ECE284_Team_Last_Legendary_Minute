"""Independent audit of current HDL, after recording the stock CRLF hash-gate failure.

No production guard is disabled or source rewritten. Native SRAM is separately
compared after CRLF normalization; actual on-disk RTL is passed to the compiler.
"""
from pathlib import Path
import sys, json, hashlib
from datetime import datetime, timezone
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from Part3_TB.sim_tools import read_filelist, locate_tools, run_tool, VerificationFailure
from Part2_RTL.run_checks import run_tb, expected_failure
from Part2_RTL.scripts.prepare_part1_vectors import prepare
from Part4_Verification.scripts.verify_course_numeric import simulate as numeric
from Part4_Verification.scripts.verify_course_vgg import simulate as layer

def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()

def main():
    run = HERE / "work/part2-direct"
    run.mkdir(parents=True, exist_ok=False)
    report = HERE / "part2"
    report.mkdir(exist_ok=True)
    result = {"scope": "Independent direct HDL run, stock run_checks remains failed at raw SRAM SHA gate", "started_utc": datetime.now(timezone.utc).isoformat(), "commands": [], "tests": {}, "negative_checks": []}
    tools = locate_tools("F:/Vivado/Vivado/2018.3/bin")
    fbase = ROOT / "Part2_RTL/filelists"
    cmdcore = read_filelist(fbase / "cmd_core.f", ROOT)
    cmdlet = read_filelist(fbase / "cmd_corelet.f", ROOT)
    core = read_filelist(fbase / "core.f", ROOT)
    corelet = read_filelist(fbase / "corelet.f", ROOT)
    benches = [ROOT / p for p in ("Part2_RTL/tb/tb_hw7_sram.sv", "Part2_RTL/tb/tb_part2_integration.sv", "Part3_TB/tb/tb_course_numeric.sv", "Part3_TB/tb/tb_course_vgg.sv")]
    sources = sorted(set(cmdcore + cmdlet + core + corelet + benches))
    before = {str(p.relative_to(ROOT)): sha(p) for p in sources}
    result["source_before"] = before
    try:
        sram = ROOT / "Part2_RTL/rtl/sram_32b_w2048.v"
        original = ROOT / "ece284fa25-main/hardware/wk7/hw1/verilog/sram_32b_w2048.v"
        lf_sha = hashlib.sha256(sram.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
        expected = "fb969e80d9706b63d518501d04ade58ef3e4aa59771eafe1b6f6205e00aa4669"
        result["sram_line_endings"] = {"actual_raw": sha(sram), "normalized_lf": lf_sha, "reference_raw": sha(original), "expected": expected}
        assert lf_sha == expected == sha(original)
        commands = result["commands"]
        run_tool([tools["xvlog"], "--sv", *cmdcore, *benches], run, "compile.log", 120, commands)
        for top, snap in (("tb_hw7_sram", "sram_sim"), ("tb_part2_integration", "core_sim"), ("tb_course_numeric", "numeric_sim"), ("tb_course_vgg", "course_vgg_sim")):
            run_tool([tools["xelab"], "work."+top, "-s", snap, "--mt", "off", "--debug", "typical"], run, "elaborate-"+top+".log", 180, commands)
        for label, src, top in (("cmd_corelet_only", cmdlet, "cmd_corelet"), ("course_core", core, "core"), ("course_corelet_only", corelet, "corelet")):
            folder = run / label
            folder.mkdir()
            run_tool([tools["xvlog"], *src], folder, "compile.log", 120, commands)
            run_tool([tools["xelab"], "work."+top, "-s", label+"_sim", "--mt", "off"], folder, "elaborate.log", 180, commands)
            result["tests"][label] = "COMPILE_ELABORATE_PASS"
        print("PASS actual current course/corelet + cmd core/benches compiled", flush=True)
        result["tests"]["sram"] = run_tb(run, tools, commands, "sram_sim", "sram", "PART2_SRAM_PASS")
        result["tests"]["cmd_core"] = run_tb(run, tools, commands, "core_sim", "core", "PART2_CORE_PASS")
        result["tests"]["numeric"] = numeric(run, tools, commands, 120)
        print("PASS SRAM, cmd integration and arithmetic", flush=True)
        vectors = prepare(HERE / "part1", run / "vectors")
        result["fresh_part1_vectors"] = vectors
        result["tests"]["full_layers"] = []
        for sample in vectors["samples"]:
            for variant in ("personal_reference", "optimized_candidate"):
                label = f"fresh{sample['index']}-{variant}"
                r = layer(run, tools, commands, Path(sample["directory"]), sample, label, variant=variant)
                result["tests"]["full_layers"].append(r)
                print("PASS", label, r["raw_values"], r["relu_values"], flush=True)
        for label, snap, required, forbidden in (("sram-negative", "sram_sim", ["PART2_SRAM_INJECTED_EXPECTED_ERROR", "PART2_SRAM_NARROW_MISMATCH"], "PART2_SRAM_PASS"), ("core-negative", "core_sim", ["PART2_CORE_INJECTED_EXPECTED_ERROR", "PART2_CORE_VECTOR_MISMATCH"], "PART2_CORE_PASS")):
            result["negative_checks"].append(expected_failure(run, commands, lambda: run_tb(run, tools, commands, snap, label, forbidden, injected=True), label+".console.log", required, forbidden))
        result["status"] = "PASS"
    except Exception as e:
        result.update(status="FAIL", error=repr(e))
        print("FAIL", repr(e), flush=True)
    finally:
        after = {str(p.relative_to(ROOT)): sha(p) for p in sources}
        result.update(source_after=after, source_stable=before==after, finished_utc=datetime.now(timezone.utc).isoformat())
        if before != after: result["status"] = "FAIL_SOURCE_CHANGED"
        (report / "direct_hdl_result.json").write_text(json.dumps(result, indent=2)+"\n", encoding="utf-8")
    print("DIRECT_HDL_"+result["status"], flush=True)
    return 0 if result["status"] == "PASS" else 1

if __name__ == "__main__": raise SystemExit(main())
