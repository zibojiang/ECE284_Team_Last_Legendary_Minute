# Part8 · 视频帧差分输入处理（课程新版说明的 Part 2，团队新增）

新版课程说明（根目录 `ECE 284 Project Description.docx`，2026-11-22）新增的必做部分，占 20%。团队的实现由 Chandler Chen 完成，来自组内仓库分支 `part2-differential` @ `e426b92`。本仓库原来没有这一部分。

本目录保留原 Part8 的说明。实际源码、输入帧和测试已整合到 [Part2_RTL/designs/differential](../../Part2_RTL/designs/differential/README.md)，原始证据仍可在 archive/Team_Repo 对照。原 Part8 标签指课程新版说明里的 "Part 2"；当前项目顶层按 Part1–Part5 的功能排列。

## 做法

- 输入是课程提供的四个连续 8-bit 帧 X0–X3，形状 [8,16,16]。W 是 Part 1 训练出的 `features.27` 层（8→8，3×3）。
- 参考帧：Y0 = 16 × (W × X0_high) + (W × X0_low)。高、低半字节各走一遍阵列，在 SFU 里移位相加，结果存入专用的 Y0 psum bank。
- 差分帧：dXi = clamp(Xi − X0, −8, 7)，每帧只走一遍阵列；Yi = Y0 + W × dXi 在 SFU 里重建。
- 权重保持在 PE 中：kernel 位置作为外层循环，每个位置装载一次权重后连续处理 5 个平面。四帧共 9 次权重装载，常规做法是 36 次。
- RTL 改动：PE 增加有符号 / 无符号 activation 的模式位，SFU 增加移位相加和与 Y0 相加，`core` 增加 Y0 psum bank，`corelet` 增加 3 个输入。dXi 由 testbench（模拟主机）生成。

## 与本项目基线的关系

课程要求 Part 2 从 Part 1 的 RTL 扩展。团队的实现扩展的是团队的基线 RTL（psum 32 bit），不同于 `Part2_RTL/rtl/` 的原基线 A；现在以独立变体纳入 `Part2_RTL/designs/differential/`。两处已知的差距：

- 本仓库的 `ws_pe` 只有编译期参数 `ACT_UNSIGNED`，没有运行时的模式位。
- 本仓库的 psum 是 16 bit，而差分处理最坏情况需要 18 位有符号数（72 × 7 × 255 = 128,520）。

下面的频率和功耗要与团队基线的 67.91 MHz / 184.76 mW / 6,200 LE 比较，不能与 Part5 的 98.16 MHz 比较。

## 结果

| 项目 | 结果 |
|---|---|
| 硬件 Y0 | 与期望完全一致：2,048 / 2,048 个值，文件逐字节相同 |
| 硬件 Y1–Y3 | 与期望的重建文件完全一致。课程帧上没有 delta 饱和，对完整 8-bit 参考的误差为 0 |
| 遍数与周期（四帧） | 8 遍降为 5 遍；调度周期 118,896 → 75,402，少 36.6%；权重装载 36 → 9 |
| 比对量 | 差分方法每个用例 22,528 项，常规方法 26,624 项，零不匹配 |
| 饱和分析（合成帧） | delta 超出 4-bit 范围后误差迅速增大：59.72% 的 delta 饱和时 SQNR 27.18 dB，93.99% 饱和时 2.59 dB |
| Quartus | 65.88 MHz（Slow 1200mV 100C），190.80 mW，6,593 LE |

课程对 Yi 的误差容限在团队完成时还没有公布；课程帧上误差为 0。

## 位置

- 输入帧：[differential_input_batch](../../Part2_RTL/designs/differential/differential_input_batch/)。
- RTL：[Part2_RTL/designs/differential/hardware/rtl](../../Part2_RTL/designs/differential/hardware/rtl/)，改动在 `pe/mac.v`、`pe/mac_tile.v`、`array/mac_array.v`、`sfu/sfu.v`、`corelet.v` 和 `core.v`。
- testbench 与向量脚本：[differential_tb.v](../../Part2_RTL/designs/differential/hardware/tb/differential_tb.v)、[prepare_differential_vectors.py](../../Part2_RTL/designs/differential/hardware/tb/prepare_differential_vectors.py)。
- 设计说明：[differential.md](../../archive/Team_Repo/differential/docs/design/differential.md)。
- 结果与分析：[differential_report.md](../../archive/Team_Repo/differential/docs/results/differential_report.md)，硬件输出和仿真日志在 [docs/results/differential](../../archive/Team_Repo/differential/docs/results/differential/)。
- Quartus 运行与报告：[Part4_FPGA/team/alpha/quartus/differential](../../Part4_FPGA/team/alpha/quartus/differential/)。

## 本机复跑

2026-12-02 在 `archive/Team_Repo/differential` 下用 Icarus Verilog 10.1 复跑：

- differential 方法：`PASS: differential_tb method=differential cases=2 checked_lanes=45056 mismatches=0 cycles=167700`
- conventional 方法：`PASS: differential_tb method=conventional cases=2 checked_lanes=53248 mismatches=0 cycles=257760`

两份日志与团队提交的日志逐行相同，16 个硬件输出文件全部与期望文件一致。记录在 [Team_Repo/rerun-20261202](../../archive/Team_Repo/rerun-20261202/)，具体命令和两处需要绕开的限制见 [Team_Repo/README](../../archive/Team_Repo/README.md#本机复跑记录2026-12-02)。Quartus 没有复跑。
