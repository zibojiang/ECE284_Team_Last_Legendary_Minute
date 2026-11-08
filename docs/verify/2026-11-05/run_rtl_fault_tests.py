"""Replay existing seven RTL mutations in new private copies; never change design sources."""
from pathlib import Path
import hashlib, importlib.util, json, re, shutil, sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
OLD = ROOT / "docs/verify/2026-11-03/scripts"
sys.path.insert(0, str(OLD))
spec = importlib.util.spec_from_file_location("prior_audit_regress", OLD / "regress.py")
rg = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rg)
from Part3_TB.sim_tools import run_tool

def main():
    source = ROOT / "Part2_RTL/rtl"
    entries = [ROOT / l.strip() for l in (ROOT / "Part2_RTL/filelists/core.f").read_text().splitlines() if l.strip() and not l.startswith("#")]
    entries.append(ROOT / "Part3_TB/core_tb.v")
    before = {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in entries}
    work = HERE / "work/rtl-fault-tests"
    work.mkdir(parents=True, exist_ok=False)
    summary = {"scope": "Existing RTL mutation tests reexecuted on copies of current source", "source_before": before, "commands": [], "cases": []}
    try:
        for name, fname, old, new in rg.MUTATIONS:
            hw = work / name
            rtl, sim, data = hw / "verilog", hw / "sim", hw / "datafiles"
            for d in (rtl, sim, data): d.mkdir(parents=True)
            for p in entries: shutil.copy2(p, rtl / p.name)
            (sim / "filelist").write_text("\n".join("../verilog/"+p.name for p in entries)+"\n", encoding="ascii")
            rg.put(data, "sample-00000", "v2026")
            rg.apply_mutation(rtl, name, fname, old, new)
            run_tool(["F:/iverilog/bin/iverilog.exe", "-DCORE_TB_NO_VCD", "-o", "compiled", "-c", "filelist"], sim, "compile.log", 60, summary["commands"])
            for mode, args in (("default", []), ("intermediate", ["+check_intermediate"])):
                output = run_tool(["F:/iverilog/bin/vvp.exe", "compiled", *args], sim, mode+".log", 90, summary["commands"])
                marker = re.search(r"(?m)^CORE_TB_FAIL errors=(\d+)", output)
                okay = bool(marker and int(marker[1]) > 0 and "CORE_TB_PASS" not in output)
                summary["cases"].append({"mutation": name, "mode": mode, "detected": okay, "errors": int(marker[1]) if marker else None, "log": str(sim / (mode+".log"))})
                print(name, mode, "DETECTED" if okay else "UNEXPECTED", flush=True)
        summary["status"] = "PASS" if all(c["detected"] for c in summary["cases"]) and len(summary["cases"])==14 else "FAIL"
    except Exception as e:
        summary.update(status="FAIL", error=repr(e))
    finally:
        after = {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in entries}
        summary.update(source_after=after, source_stable=before==after)
        if before != after: summary["status"] = "FAIL_SOURCE_CHANGED"
        (HERE / "rtl_fault_tests.json").write_text(json.dumps(summary, indent=2)+"\n", encoding="utf-8")
    print("RTL_FAULT_TESTS_"+summary["status"], flush=True)
    return 0 if summary["status"] == "PASS" else 1

if __name__ == "__main__": raise SystemExit(main())
