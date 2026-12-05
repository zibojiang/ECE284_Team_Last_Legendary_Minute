"""Program the AX7020 over JTAG (volatile) with an Alpha3 build and read the
self-test through VIO: the automatic run after configuration plus each
sample x {check_intermediate 1, 0}. Results are checked against the build's
variant (base: all PASS with core_tb.v cycles/checks; corrupt: sample 0 FAIL with
the predicted mismatch count, samples 1/2 PASS). Logs go to evidence/<tag>/.
"""
import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import a3_common as c  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--build-tag", required=True, help="evidence/<build-tag>/summary.json of a full build")
    ap.add_argument("--cable", default="*210512180081*", help="hw_target glob (AX7020 on-board Digilent JTAG)")
    ap.add_argument("--runs", default="0:1 1:1 2:1 0:0 1:0 2:0")
    ap.add_argument("--vivado-bin", default=r"F:\Vivado\Vivado\2018.3\bin")
    ap.add_argument("--tag", default=None)
    args = ap.parse_args()

    build = json.loads((c.EVIDENCE / args.build_tag / "summary.json").read_text(encoding="utf-8"))
    if not build.get("ok") or build.get("mode") != "full":
        sys.exit(f"build {args.build_tag} is not a successful full build")
    bit = c.resolve_artifact_path(build["artifacts"]["a3_board_top.bit"]["path"])
    ltx = c.resolve_artifact_path(build["artifacts"]["a3_board_top.ltx"]["path"])
    for p, name in ((bit, "a3_board_top.bit"), (ltx, "a3_board_top.ltx")):
        if c.sha256(p) != build["artifacts"][name]["sha256"]:
            sys.exit(f"{p} does not match the recorded build hash")
    tag = args.tag or time.strftime(f"hw-%Y%m%dT%H%M%S-{args.build_tag}")
    ev = c.EVIDENCE / tag
    work = c.WORK / tag
    work.mkdir(parents=True, exist_ok=False)
    result = work / "hw_result.txt"
    code, text = c.run([c.tool(args.vivado_bin, "vivado.bat"), "-mode", "batch", "-notrace", "-nojournal",
                        "-log", work / "vivado_hw.log", "-source", c.ascii_path(c.A3 / "scripts/hw_run.tcl"),
                        "-tclargs", c.ascii_path(bit), c.ascii_path(ltx), c.ascii_path(result), args.cable, args.runs],
                       ev / "vivado_hw_console.log", cwd=work, timeout=900)
    for p in (result, work / "vivado_hw.log"):
        if p.exists():
            (ev / p.name).write_bytes(p.read_bytes())
    rows = c.parse_results(result.read_text(encoding="utf-8")) if result.exists() else []
    errors = [f"vivado exit {code}"] if code else []
    if "A3_HW_SCRIPT_DONE" not in text:
        errors.append("no A3_HW_SCRIPT_DONE marker")
    n_expected = 1 + len(args.runs.split())
    if len(rows) != n_expected:
        errors.append(f"expected {n_expected} A3_HW_RESULT rows, got {len(rows)}")
    errors += c.check_rows(rows, build["variant"])
    for r in rows:
        if r.get("build_id", "").upper().lstrip("0X") != build["build_id"].upper().lstrip("0X"):
            errors.append(f"BUILD_ID read {r.get('build_id')} != {build['build_id']}")
            break
    summary = {"tag": tag, "build_tag": args.build_tag, "variant": build["variant"], "build_id": build["build_id"],
               "core_clock_mhz": build["core_clock_mhz"], "bit_sha256": build["artifacts"]["a3_board_top.bit"]["sha256"],
               "cable_pattern": args.cable, "runs": args.runs, "rows": rows, "errors": errors, "ok": not errors}
    (ev / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    for r in rows:
        print(" ".join(f"{k}={v}" for k, v in r.items()))
    print(f"A3_HW_{'OK' if not errors else 'BAD'} tag={tag} {'; '.join(errors)}")
    sys.exit(0 if not errors else 1)


if __name__ == "__main__":
    main()
