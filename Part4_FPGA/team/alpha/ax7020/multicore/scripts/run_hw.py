"""Program the AX7020 over JTAG (volatile) with a multicore build and read the
self-test through VIO: the automatic case-0 run after configuration, then cases
1..N-1 and case 0 again (mc_common.run_order, the same order as run_sim.py).

Every row must match mc_common.expected_row for the build's ROM images (base: all
PASS with the testbench's cycles, commands, responses and lane checks; corrupt:
the corrupted slot FAILs with the predicted mismatch, first_fail and
first_cycle), and BUILD_ID must match the build.
Logs and summary.json go to evidence/<tag>/; Vivado's own log stays in work/<tag>/.
Only the PL is configured; flash, eMMC and SD are never written.
"""
import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mc_common as c  # noqa: E402

BIT, LTX = "mc_board_top.bit", "mc_board_top.ltx"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--build-tag", required=True, help="evidence/<build-tag>/summary.json of a full build")
    ap.add_argument("--cable", default="*210512180081*", help="hw_target glob (AX7020 on-board Digilent JTAG)")
    ap.add_argument("--cases", default=None,
                    help="slots started through VIO after the automatic run (default: 1..N-1, then 0)")
    ap.add_argument("--vivado-bin", default=r"F:\Vivado\Vivado\2018.3\bin")
    ap.add_argument("--tag", required=True, help="short tag for evidence/<tag>/ and work/<tag>/")
    args = ap.parse_args()

    bev = c.EVIDENCE / args.build_tag
    build = json.loads((bev / "summary.json").read_text(encoding="utf-8"))
    if not build.get("ok") or build.get("mode") != "full":
        sys.exit(f"build {args.build_tag} is not a successful full build")
    manifest = json.loads((bev / "mem_manifest.json").read_text(encoding="utf-8"))
    if args.cases is None:
        args.cases = " ".join(str(k) for k in c.run_order(len(manifest["cases"]))[1:])
    files = {}
    for name in (BIT, LTX):
        p = c.ROOT / build["artifacts"][name]["path"]
        if not p.exists() or c.sha256(p) != build["artifacts"][name]["sha256"]:
            sys.exit(f"{p} is missing or does not match the recorded build hash")
        files[name] = p
    ev = c.EVIDENCE / args.tag
    work = c.WORK / args.tag
    if work.exists() or ev.exists():
        sys.exit(f"tag {args.tag} already used; pick a new --tag")
    work.mkdir(parents=True)
    result = work / "hw_result.txt"
    code, text = c.run([c.tool(args.vivado_bin, "vivado.bat"), "-mode", "batch", "-notrace", "-nojournal",
                        "-log", work / "vivado_hw.log", "-source", c.ascii_path(c.AX / "scripts/hw_run.tcl"),
                        "-tclargs", c.ascii_path(files[BIT]), c.ascii_path(files[LTX]), c.ascii_path(result),
                        args.cable, args.cases],
                       ev / "vivado_hw_console.log", cwd=work, timeout=900)
    if result.exists():
        (ev / result.name).write_bytes(result.read_bytes())
    rows = c.parse_results(result.read_text(encoding="utf-8")) if result.exists() else []
    cases = [int(k) for k in args.cases.split()]
    errors = [f"vivado exit {code}"] if code else []
    if "AX_HW_SCRIPT_DONE" not in text:
        errors.append("no AX_HW_SCRIPT_DONE marker")
    if len(rows) != 1 + len(cases):
        errors.append(f"expected {1 + len(cases)} AX_HW_RESULT rows, got {len(rows)}")
    got_cases = [int(r["case"]) for r in rows]
    if got_cases != ([0] + cases)[:len(rows)]:
        errors.append(f"case order {got_cases} != {[0] + cases}")
    errors += c.check_rows(rows, manifest)
    for r in rows:
        if r.get("build_id", "").upper() != build["build_id"].upper():
            errors.append(f"BUILD_ID read {r.get('build_id')} != {build['build_id']}")
            break
    summary = {"tag": args.tag, "build_tag": args.build_tag, "variant": build["variant"],
               "build_id": build["build_id"], "core_clock_mhz": build["core_clock_mhz"],
               "bit_sha256": build["artifacts"][BIT]["sha256"], "cable_pattern": args.cable,
               "cases": cases, "case_names": [x["name"] for x in manifest["cases"]],
               "source": build["source"], "rows": rows, "errors": errors, "ok": not errors}
    (ev / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    for r in rows:
        print(" ".join(f"{k}={v}" for k, v in r.items()))
    print(f"AX_HW_{'OK' if not errors else 'BAD'} tag={args.tag} {'; '.join(errors)}")
    sys.exit(0 if not errors else 1)


if __name__ == "__main__":
    main()
