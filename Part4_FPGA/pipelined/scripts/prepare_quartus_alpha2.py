"""Build a Quartus package for the pipelined corelet using the baseline FPGA flow.

Reuses Part4_FPGA/scripts/prepare_course_quartus.py (same compile.tcl, corelet.sdc, device
EP4CGX150DF31I7AD, 20 ns clock, virtual pins, per-bit 20% input toggle rate, <= 4 threads); the only
difference is the RTL source list: Part2_RTL/designs/pipelined/filelists/corelet.f. The top is still
`corelet` with the same ports, so ports.tcl / the SDC port lists match the baseline FPGA flow.

    python -B Part4_FPGA/pipelined/scripts/prepare_quartus_alpha2.py
    -> Part4_FPGA/pipelined/work/quartus/run-<utc>-<id>/   (git-ignored)
Then, inside the package (one compile at a time on the shared server):
    nohup /software/quartus-lite/quartus/bin/quartus_sh -t compile.tcl > compile.log 2>&1
    cp ../../../../../Part4_FPGA/config/reg2reg_sta.tcl . && /software/quartus-lite/quartus/bin/quartus_sta -t reg2reg_sta.tcl > reg2reg.log 2>&1
and summarize with the FPGA summarizer:
    python -B -m Part4_FPGA.scripts.summarize_quartus <package> --out-root Part4_FPGA/pipelined/results
"""
import argparse
import datetime as dt
from pathlib import Path
import sys
import uuid

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
from Part4_FPGA.scripts import prepare_course_quartus as fpga  # noqa: E402

FILELIST = ROOT / "Part2_RTL/designs/pipelined/filelists/corelet.f"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out-root", type=Path, default=HERE / "work/quartus")
    ap.add_argument("--check-only", action="store_true")
    a = ap.parse_args(argv)
    try:
        files, generated, summary = fpga.build(filelist=FILELIST)
    except ValueError as exc:
        print(f"PREPARE_FAIL {exc}")
        return 1
    summary["variant"] = "Pipelined array (filelist Part2_RTL/designs/pipelined/filelists/corelet.f)"
    c = summary["counts"]
    print(f"PREPARE_INPUTS_OK top={fpga.TOP} part={fpga.PART} rtl={len(files)} virtual={c['virtual_pin_bits']} "
          f"toggle20={c['toggle_20pct_input_bits']} inactive={c['inactive_input_bits']}")
    for f in files:
        print("  RTL", f.relative_to(ROOT))
    if a.check_only:
        return 0
    run_id = dt.datetime.now(dt.timezone.utc).strftime("run-%Y%m%dT%H%M%SZ-") + uuid.uuid4().hex[:6]
    out = a.out_root / run_id
    fpga.write_package(out, files, generated, summary)
    print(f"PREPARE_PACKAGE {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
