# 16 位部分和的历史结果（存档）

从 2026-12-22 起，本项目的基准统一用 32 位部分和。本页收集改位宽之前的数字，只用于追溯，不再作为对比基准。

当前结果见 [Part4 FPGA](../Part4_FPGA/README.md)、[Alpha2 流水线版](part6/alpha2/README.md)、[Alpha3 实板](part6/alpha3/README.md)和[以流水线单核为基准的加速比](../Part3_Verification/multicore/SPEEDUP_REPORT.md)。

两种位宽的周期数、检查数和预期失败的位置都相同，变化的只有频率、功耗、面积和时序裕量。

## Quartus

ieng6，Quartus Prime 19.1，EP4CGX150DF31I7AD，20% 输入活动率。包里有 453 个虚拟引脚，195 个输入位按 20% 翻转。

| 项目 | 初版 A（2026-11-03） | 流水线版初版，已被取代 | 流水线版（2026-11-04） |
| --- | --- | --- | --- |
| 运行 | [41eec2](../Part4_FPGA/results/run-20261104T041133Z-41eec2/summary.md) | [ccc3b7](../Part4_FPGA/pipelined/results/run-20261104T073111Z-ccc3b7/summary.md) | [ad9d09](../Part4_FPGA/pipelined/results/run-20261104T202839Z-ad9d09/summary.md) |
| Fmax，Slow 1200mV 100C | 98.16 MHz | 82.56 MHz | 99.03 MHz |
| Fmax，Slow 1200mV −40C | 108.61 MHz | 90.58 MHz | 106.59 MHz |
| 最差路径 | `read_ptr → pmem_d[118]` | `read_ptr[0] → pmem_d[85]` | `reset → PE(1,7) weight_out[1]` |
| 寄存器到寄存器 Fmax，Slow 100C / −40C / Fast −40C | 113.61 / 130.06 / 237.93 MHz | 102.08 / 115.47 / 206.02 MHz | 103.0 / 116.62 / 209.64 MHz |
| LE | 4,743 | 4,986 | 5,269 |
| 组合函数 | 4,517 | 4,581 | 5,138 |
| 寄存器 | 2,259 | 2,429 | 2,806 |
| Memory bits | 0 | 272 | 0 |
| 总功耗 | 163.87 mW | 169.76 mW | 168.44 mW |
| 动态 / 静态 / I/O | 34.96 / 118.87 / 10.04 mW | 40.83 / 118.89 / 10.04 mW | 39.51 / 118.89 / 10.04 mW |
| 每层 latency（推导，按各自 Fmax） | 84.11 µs | | 9.30 µs，跳过补零 6.59 µs |
| 每层能量（推导，50 MHz） | 27.06 µJ | | 3.10 µJ，跳过补零 2.20 µJ |

流水线版初版用循环缓冲 FIFO，`read_ptr → pmem_d` 上有一个 4:1 读多路选择器，频率因此降到 82.56 MHz，列对齐的延迟线还被映射到 M9K。改成移位 FIFO 并给延迟线加复位后，频率回到 99.03 MHz，memory bits 为 0。

## AX7020

Vivado 2018.3，布线后，资源包含自检工程（2026-11-04）：

| | 50 MHz | 100 MHz |
| --- | --- | --- |
| 建立 / 保持 WNS | 10.513 / 0.043 ns | 1.468 / 0.036 ns |
| LUT | 4,057 | 4,053 |
| FF | 4,213 | 4,213 |
| BRAM Tile | 16.5 | 16.5 |
| 总功耗估算 | 0.247 W | 0.278 W |
| 构建证据 | [build-base-50mhz](../Part4_FPGA/ax7020/evidence/build-base-50mhz/summary.json) | [build-base-100mhz](../Part4_FPGA/ax7020/evidence/build-base-100mhz/summary.json) |

base 版在两种频率下全部通过。corrupt 版在两种频率下都只在 sample 0 上失败，失配数为 5（完整检查）和 4（默认模式），与预期一致。100 MHz 时加速器核占 2,607 LUT、2,053 FF 和 10 个 RAMB36。

2026-11-08 另有一次手动 GUI 检查：50 MHz，sample 0 和 1，打开中间检查，均为 420 checks、9,681 cycles、0 mismatches。它不覆盖 sample 2、默认模式、100 MHz 和损坏的 golden。见 [GUI 实板记录](../Part4_FPGA/ax7020/evidence/gui-20261108-base50/summary.md)。

## 回归、报告和向量

- 流水线版 70 例回归：[2026-11-04](../Part3_Verification/pipelined/results/verify-20261104T204101Z-4e4d7d/summary.md)、[2026-12-04](../Part3_Verification/pipelined/results/verify-20261205T042550Z-414a48/summary.md)。
- 历史报告：[Alpha2](part6/alpha2/ALPHA2_REPORT.md)、[Alpha3](part6/alpha3/ALPHA3_REPORT.md)、[Part5](part5/2026-11-03/PART5_REPORT.md)、[Part3/4 独立验证](verify/2026-11-03/VERIFY_REPORT.md)。
- 向量：`Part3_Verification/vectors/course-template-best/`。

如果拿到 16 位格式的 psum 文件，编译时覆盖 testbench 参数即可，RTL 会一起切换：`iverilog -Pcore_tb.psum_bw=16 …`。
