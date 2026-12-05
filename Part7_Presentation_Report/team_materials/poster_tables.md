# Evaluation and results, in poster form

Numbers for the poster, one block per part. Sources are listed at the end.

## Part 1 - Convolution mapping (vanilla baseline)

| Software | | Hardware | |
|---|---|---|---|
| Accuracy (CIFAR-10 test, W4A4 VGG16) | 91.57% | Max frequency (slow corner, 100C) | 67.91 MHz |
| psum_recovered error | 2.39e-7 | Core dynamic power (20% activity, 50 MHz) | 55.71 mW |
| Sparsity in weights (`features.27`) | 11.1% | GOPS (peak, 64 MAC x 2 x Fmax) | 8.69 |
| | | GOPS/W (core dynamic) | 156.03 |

## Part 2 - Differential processing of consecutive frames

| Hardware | |
|---|---|
| Max frequency (slow corner, 100C) | 65.88 MHz |
| Core dynamic power (20% activity, 50 MHz) | 61.70 mW |
| GOPS (peak, 64 MAC x 2 x Fmax) | 8.43 |
| GOPS/W (core dynamic) | 136.67 |
| Clocks for 4 frames, conventional to differential | 128,880 to 83,850 (-34.9%) |

## +alpha - Output-stationary and multicore (Quartus)

| Design | Fmax (slow corner) | Core dynamic power | GOPS (peak) | GOPS/W |
|---|---|---|---|---|
| Output-stationary | 69.96 MHz | 63.25 mW | 8.95 | 141.58 |
| Multicore, 1 core | 62.09 MHz | 106.13 mW | 7.95 | 74.88 |
| Multicore, 2 cores | 58.99 MHz | 203.19 mW | 15.10 | 74.32 |
| Multicore, 4 cores | 55.01 MHz | 413.29 mW | 28.17 | 68.15 |

## +alpha 4 - NLP (BERT-tiny on the unmodified array)

| Software | | Hardware | |
|---|---|---|---|
| SST-2 accuracy, W4A4 (FP32) | 82.45% (83.03%) | RTL change | none |
| AG News accuracy, W4A4 (FP32) | 93.03% (92.87%) | RTL bit-exact, 10 real sentences | 220 / 220 calls, 921,280 values, 0 mismatches |
| MACs on the array | 100% (22 matrix products) | Clocks per sentence (SST-2 mean) | 482,881 |
| MACs per sentence (SST-2 mean) | 10.3 million | Time at 67.91 MHz (at 50 MHz) | 7.11 ms (9.66 ms) |
| | | Energy per sentence (50 MHz, 184.76 mW) | 1.78 mJ |

## +alpha 5 - On the real board (ALINX AX7020)

| Design | Result |
|---|---|
| Baseline core | PASS at 50 and 100 MHz, 2,976 checks, 3,430 cycles, 0 mismatches |
| Output-stationary | PASS at 50 and 100 MHz, both schedules |
| Multicore (2 cores) | PASS at 50 and 100 MHz, 8,544 checked lanes |

## Notes

- GOPS = 64 MAC x 2 x Fmax (x number of cores for the multicore rows); GOPS/W
  divides by the core dynamic power. Both are derived here from the Quartus
  numbers; they are not in the Quartus reports.
- All power figures are vectorless Quartus estimates at 50 MHz with 20% input
  toggle, not measurements. The multicore rows include the SRAMs; the other
  designs are the SRAM-free `corelet`, so their GOPS/W are not comparable with
  the multicore rows.
- Sparsity is the share of zero weights among the 576 weights of the trained
  layer, counted in the generated vector files of the board test.
- Part 2 clock counts are quoted from the committed simulation logs of the
  differential branch.

Sources: `README.md` and `CHANGELOG.md` (Part 1 software, Part 5 timing and
power), [quartus/README.md](quartus/README.md) (comparison table),
[quartus/multicore/README.md](quartus/multicore/README.md),
[quartus/differential/README.md](quartus/differential/README.md),
[ax7020/](ax7020/) (board runs), [nlp/README.md](nlp/README.md) (NLP).
