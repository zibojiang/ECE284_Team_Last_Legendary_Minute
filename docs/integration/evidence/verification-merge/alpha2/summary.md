# Alpha2 regression `verify-20261205T035113Z-357bc5`

- Simulator: `Icarus Verilog version 10.1 (stable) (v10_1_1)` (`F:\iverilog\bin\iverilog.exe`), flow: `iverilog -o compiled -c filelist ; vvp compiled [+plusargs] (from sim/, default flags)`
- git: `{'head': 'c364fe893585db359588a32dd99376e0502e8a50', 'dirty': True}`
- Result: **ALL_EXPECTED** (25 cases)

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
| neg_bad_psum_line8_lsb | FAIL | FAIL | 4 | 64 | 1050 | 616 | 225 | 80 |  |
| neg_bad_weight_line41_bit31 | FAIL | FAIL | 20 | 64 | 1050 | 616 | 225 | 80 | independent golden: corruption changes 5 of 128 final output values |
| neg_bad_weight_kij8_line1_bit31_v2025 | FAIL | FAIL | 4 | 64 | 1050 | 616 | 225 | 80 | independent golden: corruption changes 1 of 128 final output values |
| neg_bad_activation_line15_bit31 | FAIL | FAIL | 36 | 64 | 1050 | 616 | 225 | 80 | independent golden: corruption changes 43 of 128 final output values |
| neg_truncated_psum | FAIL | FAIL | 5 | 64 | 1050 | 616 | 225 | 80 |  |
| neg_bad_psum_kij_line100_inter | FAIL | FAIL | 1 | 420 | 2346 | 616 | 224 | 80 |  |
| neg_skip2_bad_activation_line15_bit31 | FAIL | FAIL | 36 | 64 | 782 | 392 | 181 | 80 | independent golden: corruption changes 43 of 128 final output values |
| perf_baseline_0 | PASS | PASS | 0 | 64 | 8385 | 7951 | 225 | 80 |  |
| perf_alpha2_0 | PASS | PASS | 0 | 64 | 1050 | 616 | 225 | 80 |  |
| perf_alpha2_skip1_0 | PASS | PASS | 0 | 64 | 870 | 436 | 225 | 80 |  |
| perf_alpha2_skip2_0 | PASS | PASS | 0 | 64 | 782 | 392 | 181 | 80 |  |
| perf_compat_0 | PASS | PASS | 0 | 64 | 7737 | 7303 | 225 | 80 |  |

Source SHA256:

- `Part2_RTL\rtl\core.v` 43644fb6d957acd5bc16a7406868edc626ef634881163de92b2cb9f15e6219bd
- `Part2_RTL\rtl\corelet.v` 03d366b5e542033c9b4f48793a0a62a5612a48873adfb676fa27522fe824bbce
- `Part2_RTL\rtl\l0.v` 1f7aca45eaedc56c7f96d9c08d4caf40aa37a48cb154be6bf91ea542aeb56587
- `Part2_RTL\rtl\ofifo.v` 9b99101450a835124a4ecceaf8e91a7854b92b37df46599b6f6a77fd748494db
- `Part2_RTL\rtl\sfu.v` 2ef548aff5781bacfcab0210295bf18d3b2008bb64befb97289bac25d524cb97
- `Part2_RTL\rtl\sram.v` ab38b5135d5c641bdf06878c4720e697bfb2e538e1568aaf9daff21ee6402da5
- `Part2_RTL\rtl\sram_32b_w2048.v` bbb4d499b22c08f470498b1ee23ac6092eaa37a2032f772bde497047271d4aad
- `Part2_RTL\rtl\ws_array.v` 511ed868dcab5a1991c15e614f2e6e0325193b74442c278d2450d6b34c375694
- `Part2_RTL\rtl\ws_pe.v` 4d711b33ff69d441bd54160855405c5ddd1b466484d41e7db7719671ad248ab9
- `Part3_Verification\core_tb.v` 11a15ca2f592bfb7a81fd16712bb14f2cfb73edc0f9c486a9396ca30975cbe47
- `Part6_Alpha\Alpha2_PipelinedArray\rtl\corelet.v` 57b9e42ba29f9db1dac593f92ff044847283f380f024e86f7f5fea451efae5ca
- `Part6_Alpha\Alpha2_PipelinedArray\rtl\ofifo_stream.v` 7d3b21f4d8f1e3c5a8919850bb88df57dc478e91bdbc38db2ccaf5c0b99b0ceb
- `Part6_Alpha\Alpha2_PipelinedArray\rtl\ws_array_stream.v` 9cb7e34596e88d367d6a112bd01457f855b471508b2f6a9a55c50babf9fe14f5
- `Part6_Alpha\Alpha2_PipelinedArray\tb\core_tb_pipelined.v` 6af2be792ed386ac6ac30323975588455e034cc7034786402b1a0272a65c2c26
- `Part6_Alpha\Alpha2_PipelinedArray\tb\stage_profiler.v` 3d5aff1f38926c6ca8336a987cc677f3dba17eef58297ba1a16877b160f9a1c6
