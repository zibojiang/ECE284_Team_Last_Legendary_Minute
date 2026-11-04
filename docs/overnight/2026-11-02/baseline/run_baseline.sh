#!/bin/sh
# Baseline run of the README checks (before any change), 2026-11-02.
cd "F:/projects/zynq_research/ECE284_Team_Last_Legendary_Minute"
PY=F:/Anaconda/python.exe
VIV='F:\Vivado\Vivado\2018.3\bin'
OUT=docs/overnight/2026-11-02/baseline
run() { name=$1; shift; echo "=== $name: $*" ; start=$(date +%s); "$@" > "$OUT/$name.log" 2>&1; rc=$?; echo "$name rc=$rc secs=$(( $(date +%s)-start ))" | tee -a "$OUT/status.txt"; }
: > "$OUT/status.txt"
run unittest $PY -B -m unittest discover -s Part4_Verification/tests -v
run part2_checks $PY -B Part2_RTL/run_checks.py --vivado-bin "$VIV"
run part3_vgg $PY -B Part3_TB/run.py --manifest Part4_Verification/vectors/vgg-one-epoch/manifest.json --vivado-bin "$VIV" --compare-padding-skip --check-performance --check-failure-paths
run part3_numeric $PY -B Part3_TB/run.py --numeric --vivado-bin "$VIV" --check-failure-paths
echo ALL_DONE >> "$OUT/status.txt"
