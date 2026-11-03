cd sim
Icarus:  iverilog -g2001 -o compiled $(cat filelist) && vvp compiled
XSim:    xvlog $(cat filelist) && xelab work.core_tb -s core_tb_sim && xsim core_tb_sim -R
PASS line: CORE_TB_PASS ... ; failure: CORE_TB_FAIL errors=N
Optional: +check_intermediate (iverilog: vvp compiled +check_intermediate;
          xsim: -testplusarg check_intermediate) also checks every raw psum and accumulated value.
datafiles/ uses 2025 names; dropping input.txt/weight.txt/psum.txt (2026 names) in switches to them.
