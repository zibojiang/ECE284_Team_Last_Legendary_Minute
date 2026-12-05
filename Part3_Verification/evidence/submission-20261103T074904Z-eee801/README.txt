cd sim
Icarus:  iverilog -g2001 -o compiled $(cat filelist) && vvp compiled
XSim:    xvlog $(cat filelist) && xelab work.core_tb -s core_tb_sim && xsim core_tb_sim -R
PASS line: CORE_TB_PASS ... ; failure: CORE_TB_FAIL errors=N
Optional: +check_intermediate (iverilog: vvp compiled +check_intermediate;
          xsim: -testplusarg check_intermediate) also checks every raw psum and accumulated value.
datafiles/: input.txt weight.txt psum.txt acc_address.txt. Replace files BY THE SAME NAME. Exactly one file
per role may exist (activation: input.txt|activation.txt|activation_tile0.txt; weight: weight.txt|
weight_itile0_otile0_kij0..8.txt; expected: psum.txt|out.txt), otherwise CORE_TB_FAIL reason=ambiguous_...
