# Running the Part3/Part4 package on ieng6

Package: `ece284_part34_ieng6.zip` (built 2026-11-03 from branch `verify/part34-2026-11-03`).
The core_tb.v header says "do not spread this code". Copy the package only to your own ieng6 account.

Expected outputs below come from runs on 2026-11-03 with Icarus 10.1.1 (Windows) and XSim 2018.3; both
gave identical transcripts. ieng6 may have a different Icarus version, so record what you see.

## 1. Copy and unpack

On your PC (Git Bash or PowerShell, in the folder that holds the zip):

```sh
scp ece284_part34_ieng6.zip <your_user>@ieng6.ucsd.edu:~/
```

On ieng6:

```sh
mkdir -p ~/ece284_verify && cd ~/ece284_verify
unzip -o ~/ece284_part34_ieng6.zip
cd ece284_part34/hardware/sim
iverilog -V 2>&1 | head -1          # record the version (graders used 10.2 in 2025)
cp -r ../datafiles ../datafiles_orig  # pristine copy of sample 0
```

If `iverilog` is not found, follow the course's ieng6 setup instructions first.

## 2. Course flow, exactly as last year's graders ran it (from `sim/`)

```sh
iverilog -o compiled -c filelist
vvp compiled | tee run_sample0.log
grep -E "CORE_TB_(PASS|FAIL|CYCLES)" run_sample0.log
```

Expected: `iverilog` prints nothing (no warnings, no errors). The vvp output includes 16 lines
`N-th output featuremap Data matched! :D ...` and ends with:

```text
CORE_TB_CYCLES total=8385 stages1to5=7951 raw_check=0 stage6=225 stage7=80 readback=129
############ No error detected ##############
########### Project Completed !! ############
CORE_TB_PASS errors=0 checks=64 activation=input.txt weight=weight.txt expected=psum.txt expected_final=relu check_intermediate=0
```

Optional full check of all 324 raw psums and 16 accumulated values:

```sh
vvp compiled +check_intermediate | grep -E "CORE_TB_"
# expect: CORE_TB_CYCLES total=9681 ... and CORE_TB_PASS errors=0 checks=420 ...
```

## 3. Swap in another image (no recompile; the TB reads `../datafiles/` at run time)

Replace whole folder:

```sh
rm -rf ../datafiles && cp -r ../../alt_datafiles/sample-00001 ../datafiles
vvp compiled | grep -E "CORE_TB_"     # expect CORE_TB_PASS errors=0 checks=64, same CYCLES line
```

TA-style drop-in (overwrite the three files by the same names):

```sh
rm -rf ../datafiles && cp -r ../datafiles_orig ../datafiles
cp ../../alt_datafiles/sample-00002/input.txt ../../alt_datafiles/sample-00002/weight.txt \
   ../../alt_datafiles/sample-00002/psum.txt ../datafiles/
vvp compiled | grep -E "CORE_TB_"     # expect CORE_TB_PASS errors=0 checks=64
```

2025 template file names (`activation_tile0.txt`, `weight_itile0_otile0_kij0..8.txt`, `out.txt`):

```sh
rm -rf ../datafiles && cp -r ../../alt_datafiles/sample-00000_2025_names ../datafiles
vvp compiled | grep -E "CORE_TB_"     # expect CORE_TB_PASS errors=0 checks=64 activation=activation_tile0.txt ...
```

## 4. Negative cases (must FAIL)

One bit of psum.txt flipped (data line 8, LSB):

```sh
rm -rf ../datafiles && cp -r ../../alt_datafiles/neg_bad_psum ../datafiles
vvp compiled | grep -E "CORE_TB_|Data ERROR"
# expect " 8-th output featuremap Data ERROR!!" and "CORE_TB_FAIL errors=4 checks=64"
```

Another image's psum.txt (sample 1) with sample 0 input/weight:

```sh
rm -rf ../datafiles && cp -r ../../alt_datafiles/neg_other_image_psum ../datafiles
vvp compiled | grep -E "CORE_TB_"     # expect CORE_TB_FAIL errors=64 checks=64
```

Missing expected file:

```sh
rm -rf ../datafiles && cp -r ../datafiles_orig ../datafiles && rm ../datafiles/psum.txt
vvp compiled | grep -E "CORE_TB_"
# expect "CORE_TB_FAIL errors=1 reason=missing_expected_file (...)" and an immediate exit (no hang)
```

Restore sample 0 at the end:

```sh
rm -rf ../datafiles && cp -r ../datafiles_orig ../datafiles
```

## 5. What to send back

The output of `iverilog -V | head -1`, plus the `CORE_TB_` lines of each run above. Any difference
from the expected lines (especially a different `CORE_TB_CYCLES` line, or a warning from `iverilog`)
is worth investigating before submission.
