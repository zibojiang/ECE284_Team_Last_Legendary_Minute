# 早期设计和团队设计的结果（存档）

从 2026-12-22 起，本项目的说明只看流水线单核和多核，见 [README](../README.md)。本页收集其他设计的结果，只用于追溯，不再作为对比基准。部分和都是 32 位；更早的 16 位结果见 [PSUM16_ARCHIVE.md](PSUM16_ARCHIVE.md)。

## 初版 A：没有流水的单核

源码在 `Part2_RTL/rtl`。它等一个输入向量算完才送下一个。流水线版直接使用其中六个文件，所以这个目录要保留。

| 项目 | 结果 | 依据 |
| --- | --- | --- |
| 每层周期（阶段 1–7） | 8,256 | [70 例回归](../Part3_Verification/pipelined/results/verify-20261222T060604Z-993fa9/summary.md) |
| Fmax，Slow 1200mV 100C / −40C | 96.79 / 107.15 MHz | [Quartus，2026-12-22](../Part4_FPGA/results/run-20261222T205234Z-4ab797/summary.md) |
| 20 ns 约束下最差 setup / hold slack | 9.668 / 0.167 ns | 同上 |
| 寄存器到寄存器 Fmax，Slow 100C / Slow −40C / Fast −40C | 102.13 / 115.87 / 219.15 MHz | 同上 |
| 总功耗（动态 / 静态 / I/O） | 170.89 mW（41.93 / 118.92 / 10.04） | 同上 |
| LE / 寄存器 | 5,749 / 2,917 | 同上 |
| AX7020 上板 | 50 和 100 MHz 各 7 次自检通过，0 失配；golden 改坏的版本按预期失败 | [Part4 AX7020](../Part4_FPGA/ax7020/README.md) |
| 坏输入和 RTL 变异 | 47 次仿真全部符合预期（Icarus 10.2，不是在 ieng6 上跑的） | [结果](../Part3_Verification/evidence/fault-tests-32b-icarus102/summary.json) |

流水线版比它快 8.96 倍（同一层 8,256 → 921 拍），改动说明见 [Alpha2](part6/alpha2/README.md)。

仍然使用初版 A 的流程：

- 课程模板回归 [run.py](../Part3_Verification/run.py) 和课程提交包 [make_submission.py](../Part3_Verification/make_submission.py)。本项目不需要提交给助教，后者目前不用。
- `Part4_FPGA/scripts/prepare_course_quartus.py` 的默认综合对象，以及 AX7020 自检。

## 团队设计

这些设计建立在团队基线 B 上，频率和功耗与 B 比较。来源和作者见 [SOURCES.md](integration/SOURCES.md)。

| 设计 | Fmax，Slow 1200mV 100C | 总功耗 | LE |
| --- | --- | --- | --- |
| 团队基线 B 的 corelet | 67.91 MHz | 184.76 mW | 6,200 |
| [Output-stationary](part6/alpha4/README.md) | 69.96 MHz | 192.36 mW | 7,559 |
| [差分视频帧](part8/README.md) | 65.88 MHz | 190.80 mW | 6,593 |
| [原始多核，含 SRAM，1 / 2 / 4 核](part6/alpha5/README.md) | 62.09 / 58.99 / 55.01 MHz | 235.34 / 332.95 / 544.15 mW | 6,845 / 13,862 / 28,348 |

- **上板**：团队基线、output-stationary 和 2 核版在 AX7020 上以 50 和 100 MHz 通过，见 [Alpha3 的说明](part6/alpha3/README.md#team-designs-on-the-same-board-2026-11-30-and-2026-12-01)。
- **差分视频帧**：四帧从 8 遍降到 5 遍，调度周期 118,896 → 75,402。
- **原始多核**：主机逐拍发命令。同一个 64 输出通道的卷积，1 / 2 / 4 核为 18,224 / 17,136 / 16,592 拍，见[性能报告](../Part3_Verification/multicore/PERFORMANCE_REPORT.md)。
- **WS 和 OS 的单阵列比较**：同一个 32 输出通道的卷积，WS 为 4,916 拍，OS 两种调度为 3,244 和 5,996 拍，见[数据流报告](../Part3_Verification/dataflow/PERFORMANCE_REPORT.md)。

## 还没有按新口径改的文件

- [报告草稿](../Part5_Presentation_Report/README.md)：Step 2–5 写的是初版 A，团队章节也在里面。
- 根目录的进度报告和 Word 版报告草稿：仍是 16 位的数字。
