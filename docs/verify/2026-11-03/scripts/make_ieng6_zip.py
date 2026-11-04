"""Build the ieng6 package (verify session 2026-11-03).

  python -B docs/verify/2026-11-03/scripts/make_ieng6_zip.py --hw <submission>/hardware --out <zip>

Zip layout (top folder ece284_part34/):
  hardware/verilog/*.v, hardware/sim/filelist, hardware/datafiles/ (sample 0, Part4 names), hardware/README.txt
  alt_datafiles/sample-00001, sample-00002            positive sets, Part4 names (input/weight/psum.txt)
  alt_datafiles/sample-00000_2025_names               positive set, 2025 template names
  alt_datafiles/neg_bad_psum                          sample 0, one bit of psum.txt flipped (data line 8, LSB)
  alt_datafiles/neg_other_image_psum                  sample 0 input/weight + sample 1 psum.txt
  RUN_ON_IENG6.md
The template header forbids distribution: copy only to your own ieng6 account.
"""
from __future__ import annotations

import argparse
import shutil
import tempfile
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
VEC = ROOT / "Part4_Verification/vectors/course-template-best"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--hw", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()
    with tempfile.TemporaryDirectory() as t:
        top = Path(t) / "ece284_part34"
        hw = top / "hardware"
        shutil.copytree(a.hw / "verilog", hw / "verilog")
        (hw / "sim").mkdir(parents=True)
        shutil.copy2(a.hw / "sim/filelist", hw / "sim/filelist")
        shutil.copy2(a.hw / "README.txt", hw / "README.txt")
        shutil.copytree(VEC / "sample-00000/v2026", hw / "datafiles")
        alt = top / "alt_datafiles"
        for s in ("sample-00001", "sample-00002"):
            shutil.copytree(VEC / s / "v2026", alt / s)
        shutil.copytree(VEC / "sample-00000/v2025", alt / "sample-00000_2025_names")
        bad = alt / "neg_bad_psum"
        shutil.copytree(VEC / "sample-00000/v2026", bad)
        lines = (bad / "psum.txt").read_text(encoding="ascii").split("\n")
        idx = [i for i, l in enumerate(lines) if l.strip() and not l.startswith("#")]
        i = idx[7]
        lines[i] = lines[i][:-1] + ("1" if lines[i][-1] == "0" else "0")
        (bad / "psum.txt").write_text("\n".join(lines), encoding="ascii", newline="")
        other = alt / "neg_other_image_psum"
        shutil.copytree(VEC / "sample-00000/v2026", other)
        shutil.copy2(VEC / "sample-00001/v2026/psum.txt", other / "psum.txt")
        shutil.copy2(HERE.parent / "ieng6/RUN_ON_IENG6.md", top / "RUN_ON_IENG6.md")
        a.out.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(a.out, "w", zipfile.ZIP_DEFLATED) as z:
            for f in sorted(top.rglob("*")):
                if f.is_file():
                    z.write(f, f.relative_to(top.parent).as_posix())
    print(f"IENG6_ZIP {a.out} entries={len(zipfile.ZipFile(a.out).namelist())}")


if __name__ == "__main__":
    main()
