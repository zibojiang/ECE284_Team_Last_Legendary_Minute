"""Part6 Alpha2: build a Quartus package for the Alpha2 corelet with the UNCHANGED Part5 flow.

Reuses Part4_FPGA/scripts/prepare_course_quartus.py (same compile.tcl, corelet.sdc, device
EP4CGX150DF31I7AD, 20 ns clock, virtual pins, per-bit 20% input toggle rate, <= 4 threads); the only
difference is the RTL source list: Part6_Alpha/Alpha2_PipelinedArray/filelists/corelet.f. The top is still
`corelet` with the same ports, so ports.tcl / the SDC port lists come out identical to Part5's.

    python -B Part6_Alpha/Alpha2_PipelinedArray/scripts/prepare_quartus_alpha2.py
    -> Part6_Alpha/Alpha2_PipelinedArray/work/quartus/run-<utc>-<id>/   (git-ignored)
Then, inside the package (one compile at a time on the shared server):
    nohup /software/quartus-lite/quartus/bin/quartus_sh -t compile.tcl > compile.log 2>&1
    cp ../../../../../Part4_FPGA/config/reg2reg_sta.tcl . && /software/quartus-lite/quartus/bin/quartus_sta -t reg2reg_sta.tcl > reg2reg.log 2>&1
and summarize with the Part5 summarizer:
    python -B -m Part4_FPGA.scripts.summarize_quartus <package> --out-root Part6_Alpha/Alpha2_PipelinedArray/results/quartus
"""
import argparse
import datetime as dt
from pathlib import Path
import sys
import uuid

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
from Part4_FPGA.scripts import prepare_course_quartus as p5  # noqa: E402

FILELIST = HERE / "filelists/corelet.f"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out-root", type=Path, default=HERE / "work/quartus")
    ap.add_argument("--check-only", action="store_true")
    a = ap.parse_args(argv)
    try:
        files, generated, summary = p5.build(filelist=FILELIST)
    except ValueError as exc:
        print(f"PREPARE_FAIL {exc}")
        return 1
    summary["variant"] = "Part6 Alpha2 pipelined array (filelist Part6_Alpha/Alpha2_PipelinedArray/filelists/corelet.f)"
    c = summary["counts"]
    print(f"PREPARE_INPUTS_OK top={p5.TOP} part={p5.PART} rtl={len(files)} virtual={c['virtual_pin_bits']} "
          f"toggle20={c['toggle_20pct_input_bits']} inactive={c['inactive_input_bits']}")
    for f in files:
        print("  RTL", f.relative_to(ROOT))
    if a.check_only:
        return 0
    run_id = dt.datetime.now(dt.timezone.utc).strftime("run-%Y%m%dT%H%M%SZ-") + uuid.uuid4().hex[:6]
    out = a.out_root / run_id
    p5.write_package(out, files, generated, summary)
    print(f"PREPARE_PACKAGE {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
