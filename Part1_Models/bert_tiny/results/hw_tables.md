### Real sentences on the RTL

| Task | Sentence | Tokens | Ops bit-exact | Results compared | Mismatches | Clocks | Time at 67.91 / 50 MHz | Energy at 50 MHz | MAC/clock | Label | Integer model | From RTL outputs | Logit difference |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| sst2 | 2 | 24 | 22 / 22 | 63,874 | 0 | 459,469 | 6.77 / 9.19 ms | 1.70 mJ | 21.2 | 1 | 1 | 1 | 0.0 |
| sst2 | 6 | 8 | 22 / 22 | 20,866 | 0 | 220,101 | 3.24 / 4.40 ms | 0.81 mJ | 14.5 | 0 | 0 | 0 | 0.0 |
| sst2 | 9 | 40 | 22 / 22 | 108,930 | 0 | 713,845 | 10.51 / 14.28 ms | 2.64 mJ | 23.2 | 0 | 0 | 0 | 0.0 |
| sst2 | 104 | 55 | 22 / 22 | 153,030 | 0 | 963,701 | 14.19 / 19.27 ms | 3.56 mJ | 24.1 | 1 | 1 | 1 | 0.0 |
| sst2 | 130 | 16 | 22 / 22 | 42,114 | 0 | 338,601 | 4.99 / 6.77 ms | 1.25 mJ | 19.0 | 0 | 0 | 0 | 0.0 |
| sst2 | 203 | 4 | 22 / 22 | 10,434 | 0 | 162,549 | 2.39 / 3.25 ms | 0.60 mJ | 9.9 | 0 | 0 | 0 | 0.0 |
| ag_news | 1 | 64 | 22 / 22 | 180,356 | 0 | 1,132,466 | 16.68 / 22.65 ms | 4.18 mJ | 24.1 | 3 | 3 | 3 | 0.0 |
| ag_news | 38 | 50 | 22 / 22 | 138,132 | 0 | 881,740 | 12.98 / 17.63 ms | 3.26 mJ | 23.9 | 0 | 0 | 0 | 0.0 |
| ag_news | 440 | 56 | 22 / 22 | 156,036 | 0 | 979,263 | 14.42 / 19.59 ms | 3.62 mJ | 24.1 | 2 | 3 | 3 | 0.0 |
| ag_news | 2939 | 18 | 22 / 22 | 47,508 | 0 | 371,400 | 5.47 / 7.43 ms | 1.37 mJ | 19.7 | 2 | 3 | 3 | 0.0 |

Total: 10 sentences, 220 of 220 ops bit-exact, 921,280 results compared, 0 mismatches, 6,223,135 simulated clocks. RTL identical to origin/main: True; no local modification: True.

Time is the program length divided by the clock: 67.91 MHz is the slow-corner Fmax estimate of `corelet`, 50 MHz the clock of the power estimate (184.76 mW, vectorless). SRAM timing, the controller and the host-side steps between the 22 calls are not included.

### sst2: all 872 sentences of the val split (exact program lengths)

| Quantity | Mean | Median | Max |
|---|---|---|---|
| Tokens | 25.2 | 24 | 55 |
| Clocks per sentence | 482,881 | 469,154 | 963,701 |
| Time at 67.91 MHz | 7.11 ms | 6.91 ms | 14.19 ms |
| Time at 50 MHz | 9.66 ms | | 19.27 ms |
| Energy at 50 MHz, 184.76 mW | 1.78 mJ | | 3.56 mJ |

Array programs per second at 67.91 MHz: 141. Array MACs per clock: 21.4 (33% of the 64 MAC/clock peak). Functional model: 872 sentences, 58,871,124 values, 0 mismatches.

### ag_news: all 7600 sentences of the test split (exact program lengths)

| Quantity | Mean | Median | Max |
|---|---|---|---|
| Tokens | 50.0 | 50 | 64 |
| Clocks per sentence | 885,414 | 881,740 | 1,132,547 |
| Time at 67.91 MHz | 13.04 ms | 12.98 ms | 16.68 ms |
| Time at 50 MHz | 17.71 ms | | 22.65 ms |
| Energy at 50 MHz, 184.76 mW | 3.27 mJ | | 4.18 mJ |

Array programs per second at 67.91 MHz: 77. Array MACs per clock: 23.8 (37% of the 64 MAC/clock peak). Functional model: 760 sentences, 104,262,248 values, 0 mismatches.

