"""Program the AX7020 over JTAG (volatile) with an output-stationary build and
read the self-test through VIO, in the order of os_common.run_order: the
automatic in-place case-0 run, cases 1..N-1 in place, cases 0..N-1 tap-wise,
then case 0 in place again.

Every row must match os_common.expected_row for the build's ROM images (base:
all PASS with the schedule's core_tb.v checks and cycles; corrupt: the corrupted
slot FAILs with the predicted mismatch count and first_fail), and BUILD_ID
must match the build. Logs and summary.json go to evidence/<tag>/; Vivado's
own log stays in work/<tag>/. Only the PL is configured.
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import os_common as c  # noqa: E402

BIT, LTX = "os_board_top.bit", "os_board_top.ltx"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--build-tag", required=True, help="evidence/<build-tag>/summary.json of a full build")
    ap.add_argument("--cable", default="*210512180081*", help="hw_target glob (AX7020 on-board Digilent JTAG)")
    ap.add_argument("--vivado-bin", default=r"F:\Vivado\Vivado\2018.3\bin")
    ap.add_argument("--tag", required=True, help="short tag for evidence/<tag>/ and work/<tag>/")
    args = ap.parse_args()

    bev = c.EVIDENCE / args.build_tag
    build = json.loads((bev / "summary.json").read_text(encoding="utf-8"))
    if not build.get("ok") or build.get("mode") != "full":
        sys.exit(f"build {args.build_tag} is not a successful full build")
    manifest = json.loads((bev / "mem_manifest.json").read_text(encoding="utf-8"))
    files = {}
    for name in (BIT, LTX):
        p = c.ROOT / build["artifacts"][name]["path"]
        if not p.exists() or c.sha256(p) != build["artifacts"][name]["sha256"]:
            sys.exit(f"{p} is missing or does not match the recorded build hash")
        files[name] = p
    ev, work = c.EVIDENCE / args.tag, c.WORK / args.tag
    if work.exists() or ev.exists():
        sys.exit(f"tag {args.tag} already used; pick a new --tag")
    work.mkdir(parents=True)
    order = c.run_order(len(manifest["cases"]))
    runs = " ".join(f"{tw}:{k}" for tw, k in order[1:])
    result = work / "hw_result.txt"
    code, text = c.run([c.tool(args.vivado_bin, "vivado.bat"), "-mode", "batch", "-notrace", "-nojournal",
                        "-log", work / "vivado_hw.log", "-source", c.ascii_path(c.AX / "scripts/hw_run.tcl"),
                        "-tclargs", c.ascii_path(files[BIT]), c.ascii_path(files[LTX]), c.ascii_path(result),
                        args.cable, runs],
                       ev / "vivado_hw_console.log", cwd=work, timeout=900)
    if result.exists():
        (ev / result.name).write_bytes(result.read_bytes())
    rows = c.parse_results(result.read_text(encoding="utf-8")) if result.exists() else []
    errors = [f"vivado exit {code}"] if code else []
    if "AX_HW_SCRIPT_DONE" not in text:
        errors.append("no AX_HW_SCRIPT_DONE marker")
    if len(rows) != len(order):
        errors.append(f"expected {len(order)} AX_HW_RESULT rows, got {len(rows)}")
    got = [(int(r["tw"]), int(r["case"])) for r in rows]
    if got != order[:len(rows)]:
        errors.append(f"run order {got} != {order}")
    errors += c.check_rows(rows, manifest)
    for r in rows:
        if r.get("build_id", "").upper() != build["build_id"].upper():
            errors.append(f"BUILD_ID read {r.get('build_id')} != {build['build_id']}")
            break
    summary = {"tag": args.tag, "build_tag": args.build_tag, "variant": build["variant"],
               "build_id": build["build_id"], "core_clock_mhz": build["core_clock_mhz"],
               "bit_sha256": build["artifacts"][BIT]["sha256"], "source_commit": build["source"]["commit"],
               "cable_pattern": args.cable, "case_names": [x["name"] for x in manifest["cases"]],
               "order": order, "rows": rows, "errors": errors, "ok": not errors}
    (ev / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    for r in rows:
        print(" ".join(f"{k}={v}" for k, v in r.items()))
    print(f"AX_HW_{'OK' if not errors else 'BAD'} tag={args.tag} {'; '.join(errors)}")
    sys.exit(0 if not errors else 1)


if __name__ == "__main__":
    main()
