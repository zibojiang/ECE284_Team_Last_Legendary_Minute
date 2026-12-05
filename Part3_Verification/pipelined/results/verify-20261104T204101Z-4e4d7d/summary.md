# Alpha2 regression `verify-20261104T204101Z-4e4d7d`

- Simulator: `Icarus Verilog version 10.2 (stable) ()` (`/usr/bin/iverilog`), flow: `iverilog -o compiled -c filelist ; vvp compiled [+plusargs] (from sim/, default flags)`
- git: `{'head': '8f93cff0b3ebcee520ccbb9c4a6ba712b2ea4fdb', 'dirty': True}`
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

- `Part2_RTL/rtl/core.v` 16b55184cf8de4da43d419060d20171604657e2da6511eb902ef4b1874bba91b
- `Part2_RTL/rtl/corelet.v` ccba2d3acfe0aca8bc5acf45831bb3abcee8943d549a10e14b395632ac9d3632
- `Part2_RTL/rtl/course_l0.v` e270c2009e1586f6f18b1647c07b776bba344c3606fdc12a39ca615e88db98cd
- `Part2_RTL/rtl/course_ofifo.v` ba0478d25b24da1faa0831dcc37d27d5567fe857b38cd18597ceb9dc2d5e0d9c
- `Part2_RTL/rtl/course_sfu.v` b37bf5f8f5924ea771ca7d80257ba1c65ccc065bb687c9bcf74a3391de69fe3d
- `Part2_RTL/rtl/course_sram.v` 8b9628f3a6ab7512d5d34f2733833ba0eeeb23ac42b76eae5f55cf88b324f4a5
- `Part2_RTL/rtl/course_ws_array.v` 6417f67513bb81ca95b1cb10b61f25ab030aba0c23defe18fcdd3959a9368f94
- `Part2_RTL/rtl/course_ws_pe.v` 364cf9c848ef94599cdb0da6c65f00289438f2c15026f68490fef5647c56372a
- `Part2_RTL/rtl/sram_32b_w2048.v` fb969e80d9706b63d518501d04ade58ef3e4aa59771eafe1b6f6205e00aa4669
- `Part3_TB/core_tb.v` 46ef09654fc3b1d40c9095d6a7bbb2ed0a40927cd261dbf1d1d280165bb8ca7c
- `Part6_Alpha/Alpha2_PipelinedArray/rtl/corelet.v` ca55f3f3e926a91c543935a3d33fbde97df422a7dbfd18f860d10d1f0b4ee760
- `Part6_Alpha/Alpha2_PipelinedArray/rtl/course_ofifo_stream.v` 2ce922d4b39f980a691441fb450e89bc4e8b2acc29046203ca6fe2efd736d087
- `Part6_Alpha/Alpha2_PipelinedArray/rtl/course_ws_array_stream.v` 547c877828b27756075bd5daac745c2773df1f2656d4449c99e82e9bcbd759dd
- `Part6_Alpha/Alpha2_PipelinedArray/tb/core_tb_pipelined.v` 7d39e9002922893cb626598c15999e5fbd215bd8f2859c43ead0c7a96a79f129
- `Part6_Alpha/Alpha2_PipelinedArray/tb/stage_profiler.v` 0a19e635661d55d8de8ea1ee4bf7cae07ddfbc2f748fe9ca1253384b6ff9ad70
