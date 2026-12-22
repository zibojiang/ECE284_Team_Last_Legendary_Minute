# Alpha2 regression `verify-20261222T060604Z-993fa9`

- Simulator: `Icarus Verilog version 10.1 (stable) (v10_1_1)` (`F:/iverilog/bin/iverilog.exe`), flow: `iverilog -o compiled -c filelist ; vvp compiled [+plusargs] (from sim/, default flags)`
- git: `{'head': '40d1b16d5afad458a2336c89ead4cba66ece7449', 'dirty': True}`
- Result: **ALL_EXPECTED** (70 cases)

Independent golden self-check (raw 324 / acc 16 / relu 16 / v2025 = v2026 data):

- sample-00000: {'raw_324': True, 'acc_16': True, 'relu_16': True, 'v2025_same_data': True}
- sample-00001: {'raw_324': True, 'acc_16': True, 'relu_16': True, 'v2025_same_data': True}
- sample-00002: {'raw_324': True, 'acc_16': True, 'relu_16': True, 'v2025_same_data': True}

| case | expect | got | errors | checks | total | stages1to5 | stage6 | stage7 | note |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| pos_baseline_0_v2026_ta | PASS | PASS | 0 | 64 | 8385 | 7951 | 225 | 80 |  |
| pos_alpha2_0_v2026_ta | PASS | PASS | 0 | 64 | 1050 | 616 | 225 | 80 |  |
| pos_baseline_0_v2026_inter | PASS | PASS | 0 | 420 | 9681 | 7951 | 224 | 80 |  |
| pos_alpha2_0_v2026_inter | PASS | PASS | 0 | 420 | 2346 | 616 | 224 | 80 |  |
| pos_baseline_0_v2025_ta | PASS | PASS | 0 | 64 | 8385 | 7951 | 225 | 80 |  |
| pos_alpha2_0_v2025_ta | PASS | PASS | 0 | 64 | 1050 | 616 | 225 | 80 |  |
| pos_baseline_0_v2025_inter | PASS | PASS | 0 | 420 | 9681 | 7951 | 224 | 80 |  |
| pos_alpha2_0_v2025_inter | PASS | PASS | 0 | 420 | 2346 | 616 | 224 | 80 |  |
| pos_alpha2_skip1_0_v2026_inter | PASS | PASS | 0 | 240 | 1446 | 436 | 224 | 80 |  |
| pos_alpha2_skip1_0_v2025_ta | PASS | PASS | 0 | 64 | 870 | 436 | 225 | 80 |  |
| pos_alpha2_skip2_0_v2026_inter | PASS | PASS | 0 | 196 | 1182 | 392 | 180 | 80 |  |
| pos_alpha2_skip2_0_v2025_ta | PASS | PASS | 0 | 64 | 782 | 392 | 181 | 80 |  |
| pos_compat_0_v2026_inter | PASS | PASS | 0 | 420 | 9033 | 7303 | 224 | 80 |  |
| pos_baseline_1_v2026_ta | PASS | PASS | 0 | 64 | 8385 | 7951 | 225 | 80 |  |
| pos_alpha2_1_v2026_ta | PASS | PASS | 0 | 64 | 1050 | 616 | 225 | 80 |  |
| pos_baseline_1_v2026_inter | PASS | PASS | 0 | 420 | 9681 | 7951 | 224 | 80 |  |
| pos_alpha2_1_v2026_inter | PASS | PASS | 0 | 420 | 2346 | 616 | 224 | 80 |  |
| pos_baseline_1_v2025_ta | PASS | PASS | 0 | 64 | 8385 | 7951 | 225 | 80 |  |
| pos_alpha2_1_v2025_ta | PASS | PASS | 0 | 64 | 1050 | 616 | 225 | 80 |  |
| pos_baseline_1_v2025_inter | PASS | PASS | 0 | 420 | 9681 | 7951 | 224 | 80 |  |
| pos_alpha2_1_v2025_inter | PASS | PASS | 0 | 420 | 2346 | 616 | 224 | 80 |  |
| pos_alpha2_skip1_1_v2026_inter | PASS | PASS | 0 | 240 | 1446 | 436 | 224 | 80 |  |
| pos_alpha2_skip1_1_v2025_ta | PASS | PASS | 0 | 64 | 870 | 436 | 225 | 80 |  |
| pos_alpha2_skip2_1_v2026_inter | PASS | PASS | 0 | 196 | 1182 | 392 | 180 | 80 |  |
| pos_alpha2_skip2_1_v2025_ta | PASS | PASS | 0 | 64 | 782 | 392 | 181 | 80 |  |
| pos_compat_1_v2026_inter | PASS | PASS | 0 | 420 | 9033 | 7303 | 224 | 80 |  |
| pos_baseline_2_v2026_ta | PASS | PASS | 0 | 64 | 8385 | 7951 | 225 | 80 |  |
| pos_alpha2_2_v2026_ta | PASS | PASS | 0 | 64 | 1050 | 616 | 225 | 80 |  |
| pos_baseline_2_v2026_inter | PASS | PASS | 0 | 420 | 9681 | 7951 | 224 | 80 |  |
| pos_alpha2_2_v2026_inter | PASS | PASS | 0 | 420 | 2346 | 616 | 224 | 80 |  |
| pos_baseline_2_v2025_ta | PASS | PASS | 0 | 64 | 8385 | 7951 | 225 | 80 |  |
| pos_alpha2_2_v2025_ta | PASS | PASS | 0 | 64 | 1050 | 616 | 225 | 80 |  |
| pos_baseline_2_v2025_inter | PASS | PASS | 0 | 420 | 9681 | 7951 | 224 | 80 |  |
| pos_alpha2_2_v2025_inter | PASS | PASS | 0 | 420 | 2346 | 616 | 224 | 80 |  |
| pos_alpha2_skip1_2_v2026_inter | PASS | PASS | 0 | 240 | 1446 | 436 | 224 | 80 |  |
| pos_alpha2_skip1_2_v2025_ta | PASS | PASS | 0 | 64 | 870 | 436 | 225 | 80 |  |
| pos_alpha2_skip2_2_v2026_inter | PASS | PASS | 0 | 196 | 1182 | 392 | 180 | 80 |  |
| pos_alpha2_skip2_2_v2025_ta | PASS | PASS | 0 | 64 | 782 | 392 | 181 | 80 |  |
| pos_compat_2_v2026_inter | PASS | PASS | 0 | 420 | 9033 | 7303 | 224 | 80 |  |
| neg_bad_psum_line8_lsb | FAIL | FAIL | 4 | 64 | 1050 | 616 | 225 | 80 |  |
| neg_bad_weight_line41_bit31 | FAIL | FAIL | 20 | 64 | 1050 | 616 | 225 | 80 | independent golden: corruption changes 5 of 128 final output values |
| neg_bad_weight_kij8_line1_bit31_v2025 | FAIL | FAIL | 4 | 64 | 1050 | 616 | 225 | 80 | independent golden: corruption changes 1 of 128 final output values |
| neg_bad_activation_line15_bit31 | FAIL | FAIL | 36 | 64 | 1050 | 616 | 225 | 80 | independent golden: corruption changes 43 of 128 final output values |
| neg_truncated_psum | FAIL | FAIL | 5 | 64 | 1050 | 616 | 225 | 80 |  |
| neg_bad_psum_kij_line100_inter | FAIL | FAIL | 1 | 420 | 2346 | 616 | 224 | 80 |  |
| neg_skip2_bad_activation_line15_bit31 | FAIL | FAIL | 36 | 64 | 782 | 392 | 181 | 80 | independent golden: corruption changes 43 of 128 final output values |
| mut_M1_deskew_lane3_short | FAIL | FAIL | 214 | 420 | 2346 | 616 | 224 | 80 | RTL mutation in a scratch copy |
| mut_M2_input_skew_short | FAIL | FAIL | 240 | 420 | 2346 | 616 | 224 | 80 | RTL mutation in a scratch copy |
| mut_M3_ofifo_valid_ignores_pending_pop | FAIL | FAIL | 259 | 420 | 2331 | 601 | 224 | 80 | RTL mutation in a scratch copy |
| mut_M4_new_vector_clears_pes | FAIL | FAIL | 421 | 420 | 2056 | 326 | 224 | 80 | RTL mutation in a scratch copy |
| mut_M5_deskew_lane6_wrong_column | FAIL | FAIL | 230 | 420 | 2346 | 616 | 224 | 80 | RTL mutation in a scratch copy |
| mut_M6_ofifo_head_does_not_advance | FAIL | FAIL | 213 | 420 | 2346 | 616 | 224 | 80 | RTL mutation in a scratch copy |
| mut_M7_two_entry_fifo_no_push_when_full | FAIL | FAIL | 412 | 420 | 2057 | 327 | 224 | 80 | RTL mutation in a scratch copy |
| mut_S1_no_drain_gate_before_load | PASS | PASS | 0 | 420 | 2338 | 608 | 224 | 80 | schedule mutation of the pipelined TB (scratch copy): informational: the 16-cycle kernel xmem write + L0 load before the loads already exceeds the 15-cycle array drain, so the gate (wait for the last pop of kij-1) is redundant in this schedule; it costs 8 cycles |
| mut_S2_load_while_vectors_in_flight | FAIL | FAIL | 143 | 420 | 2346 | 616 | 224 | 80 | schedule mutation of the pipelined TB (scratch copy): 8 extra loads during the last 8 vectors of each kij; L0 still holds the same kernel, so after 8 shifts the weights are unchanged and only the in-flight hazard can corrupt results |
| perf_baseline_0 | PASS | PASS | 0 | 64 | 8385 | 7951 | 225 | 80 |  |
| perf_alpha2_0 | PASS | PASS | 0 | 64 | 1050 | 616 | 225 | 80 |  |
| perf_alpha2_skip1_0 | PASS | PASS | 0 | 64 | 870 | 436 | 225 | 80 |  |
| perf_alpha2_skip2_0 | PASS | PASS | 0 | 64 | 782 | 392 | 181 | 80 |  |
| perf_compat_0 | PASS | PASS | 0 | 64 | 7737 | 7303 | 225 | 80 |  |
| perf_baseline_1 | PASS | PASS | 0 | 64 | 8385 | 7951 | 225 | 80 |  |
| perf_alpha2_1 | PASS | PASS | 0 | 64 | 1050 | 616 | 225 | 80 |  |
| perf_alpha2_skip1_1 | PASS | PASS | 0 | 64 | 870 | 436 | 225 | 80 |  |
| perf_alpha2_skip2_1 | PASS | PASS | 0 | 64 | 782 | 392 | 181 | 80 |  |
| perf_compat_1 | PASS | PASS | 0 | 64 | 7737 | 7303 | 225 | 80 |  |
| perf_baseline_2 | PASS | PASS | 0 | 64 | 8385 | 7951 | 225 | 80 |  |
| perf_alpha2_2 | PASS | PASS | 0 | 64 | 1050 | 616 | 225 | 80 |  |
| perf_alpha2_skip1_2 | PASS | PASS | 0 | 64 | 870 | 436 | 225 | 80 |  |
| perf_alpha2_skip2_2 | PASS | PASS | 0 | 64 | 782 | 392 | 181 | 80 |  |
| perf_compat_2 | PASS | PASS | 0 | 64 | 7737 | 7303 | 225 | 80 |  |

Source SHA256:

- `Part2_RTL\designs\pipelined\rtl\corelet.v` 5082965ff0b39148e0501315e59fb0bb74cc478d847f3c30752888c83296026e
- `Part2_RTL\designs\pipelined\rtl\ofifo_stream.v` 0779d93f141597062091a90d3b524c8e35ca6f8e810e4d7d8cf8d9018e0062b9
- `Part2_RTL\designs\pipelined\rtl\ws_array_stream.v` 9cb7e34596e88d367d6a112bd01457f855b471508b2f6a9a55c50babf9fe14f5
- `Part2_RTL\rtl\core.v` 61d52fb585271d23e239f060e5c66f06c07bb067efcaaea84e90cebec5c7e4bd
- `Part2_RTL\rtl\corelet.v` 8eb00c2c132607c4995e7990750aade6f2aaef74f0f8aaf0992e0926d167a78d
- `Part2_RTL\rtl\l0.v` 1f7aca45eaedc56c7f96d9c08d4caf40aa37a48cb154be6bf91ea542aeb56587
- `Part2_RTL\rtl\ofifo.v` 9b99101450a835124a4ecceaf8e91a7854b92b37df46599b6f6a77fd748494db
- `Part2_RTL\rtl\sfu.v` 2ef548aff5781bacfcab0210295bf18d3b2008bb64befb97289bac25d524cb97
- `Part2_RTL\rtl\sram.v` ab38b5135d5c641bdf06878c4720e697bfb2e538e1568aaf9daff21ee6402da5
- `Part2_RTL\rtl\sram_32b_w2048.v` bbb4d499b22c08f470498b1ee23ac6092eaa37a2032f772bde497047271d4aad
- `Part2_RTL\rtl\ws_array.v` 511ed868dcab5a1991c15e614f2e6e0325193b74442c278d2450d6b34c375694
- `Part2_RTL\rtl\ws_pe.v` 4d711b33ff69d441bd54160855405c5ddd1b466484d41e7db7719671ad248ab9
- `Part3_Verification\core_tb.v` 9acb8f7fb64d06a4d460ccaca1ac9e7a32dc679356a510bbb51ecfd37a92db46
- `Part3_Verification\pipelined\tb\core_tb_pipelined.v` daf96bdaf9556ee1504bd54e399a31af043f49067f8ef65bdcc22af75a701ed3
- `Part3_Verification\pipelined\tb\stage_profiler.v` 3d5aff1f38926c6ca8336a987cc677f3dba17eef58297ba1a16877b160f9a1c6
