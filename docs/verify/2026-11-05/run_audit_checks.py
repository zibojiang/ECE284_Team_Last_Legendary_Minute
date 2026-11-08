"""Bounded audit invocations; production RTL, models and testbench stay unchanged."""
from pathlib import Path
import argparse
import hashlib
import json
import subprocess
import sys
from datetime import datetime, timezone

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from Part3_TB.sim_tools import run_tool, VerificationFailure

def save(path, obj):
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

def snapshot():
    paths = subprocess.check_output(["git", "ls-files", "-z", "Part1_VGGnet", "Part2_RTL", "Part3_TB", "Part4_Verification"], cwd=ROOT).decode().split("\0")
    chosen = [ROOT / p for p in paths if p and Path(p).suffix in {".py", ".v", ".sv", ".f", ".ipynb"} and not any(x in Path(p).parts for x in ("evidence", "results", "work"))]
    return {p.relative_to(ROOT).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in chosen if p.is_file()}

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["template", "part2", "submission"])
    a = ap.parse_args()
    out = HERE / "commands"
    out.mkdir(parents=True, exist_ok=True)
    result_path = out / (a.mode + ".json")
    if result_path.exists():
        raise SystemExit("Existing audit result; use a new audit run rather than overwrite")
    vbin = "F:/Vivado/Vivado/2018.3/bin"
    commands = {
        "template": ["Part4_Verification/scripts/run_template_tb.py", "--vivado-bin", vbin, "--work-root", str(HERE / "work/template"), "--evidence-root", str(HERE / "template")],
        "part2": ["Part2_RTL/run_checks.py", "--vivado-bin", vbin],
        "submission": ["Part3_TB/make_submission.py", "--vivado-bin", vbin, "--out-root", str(HERE / "work/submission")],
    }
    cmd = [sys.executable, "-B", *commands[a.mode]]
    report = {"mode": a.mode, "started_utc": datetime.now(timezone.utc).isoformat(), "commands": [], "source_before": snapshot()}
    report["git_head"] = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    report["git_status_before"] = subprocess.check_output(["git", "status", "--short"], cwd=ROOT, text=True)
    if a.mode == "part2":
        report["latest_before"] = json.loads((ROOT / "Part2_RTL/results/latest.json").read_text())
    save(out / (a.mode + ".started.json"), report)
    print("START", a.mode, flush=True)
    try:
        text = run_tool(cmd, ROOT, str(out / (a.mode + ".log")), 1200, report["commands"])
        marker = {"template": "TEMPLATE_TB_PASS", "part2": "PART2_PASS exit=0", "submission": "SUBMISSION_PASS"}[a.mode]
        report["status"] = "PASS" if marker in text else "FAIL_MISSING_COMPLETION"
        print(text[-3500:], flush=True)
    except VerificationFailure as e:
        report.update(status="FAIL", error=str(e), kind=e.kind)
        print(str(e), flush=True)
    finally:
        report["finished_utc"] = datetime.now(timezone.utc).isoformat()
        report["source_after"] = snapshot()
        report["source_stable"] = report["source_before"] == report["source_after"]
        if not report["source_stable"]:
            report["status"] = "FAIL_SOURCE_CHANGED"
        save(result_path, report)
    print("AUDIT", a.mode, report["status"], flush=True)
    return 0 if report["status"] == "PASS" else 1

if __name__ == "__main__":
    raise SystemExit(main())
