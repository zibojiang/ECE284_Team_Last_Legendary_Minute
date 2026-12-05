# Alpha4 · Output-stationary core（团队新增）

团队新增的 +alpha，作者 Chandler Chen，来自组内仓库分支 `output_stationary` @ `246b858`。它把 Step 2–4 的阵列从 weight-stationary 换成 output-stationary：部分和留在 PE 里，activation 和 weight 都流动。

本目录保留课程编号说明。实际源码、filelist 和测试位于 [Part2_RTL/designs/output_stationary](../../../Part2_RTL/designs/output_stationary/README.md)，统一入口为 `Part3_Verification/run_design.py --design output_stationary`。原始团队快照继续用于归档对照。

## 原理

- 阵列的行对应一个输出像素，列对应一个输出通道，PE (r,c) 持有该像素、该通道的完整部分和。
- 一个 token 是卷积和中的一项，即一个（kernel 位置，输入通道）组合。activation 向量经 L0 从西边进入，weight 向量经新增的 IFIFO 从北边进入；PE 累加 activation[r] × weight[c]，再把 activation 向东、weight 向南传递。
- 3×3、8 输入通道的层，每 8 个输出像素需要 72 个 token。4×4 的输出分成两组，共 144 个 token。
- token 送完后，`psum_shift` 把累加结果逐行向南移入 OFIFO，8 次移位卸出一组并清空阵列。

## 与本项目基线的关系

这个设计建立在团队的基线 RTL 上（`mac`、`fifo_sync`、`l0`、`ofifo`、`sfu`，psum 32 bit），不同于 `Part2_RTL/rtl/` 的原基线 A。它新增 `os_mac_array.v`、`os_mac_tile.v` 和 `ififo.v`，并修改了团队的 `corelet.v`、`core.v` 和 `core_tb.v`。

下面的频率和功耗要与团队基线的 67.91 MHz / 184.76 mW / 6,200 LE 比较，不能与 Part5 的 98.16 MHz 或 Alpha2 的周期数直接比较。现在作为独立变体保存在 `Part2_RTL/designs/output_stationary/`，原基线 A 不变。

## 结果

| 项目 | 结果 | 证据 |
|---|---|---|
| 仿真（真实训练层） | 128 个最终输出全部一致；in-place 调度 1,056 周期，tap-wise 调度 2,320 周期 | [仿真报告](../../../archive/Team_Repo/output_stationary/docs/results/part3_part4_simulation_report.md) |
| Quartus（与 Part5 相同的器件和流程） | 69.96 MHz（Slow 1200mV 100C），192.36 mW，7,559 LE，5,120 memory bits | [Quartus 说明](../../../Part4_FPGA/team/alpha/quartus/output_stationary/README.md) |
| AX7020 上板 | 50 和 100 MHz 均通过，覆盖两种调度、7 个生成用例和真实 VGG16 层；损坏 ROM 的对照按预期失败；setup WNS 8.629 / 1.670 ns | [上板说明](../../../Part4_FPGA/team/alpha/ax7020/output_stationary/README.md) |

## 位置

- RTL：[Part2_RTL/designs/output_stationary/hardware/rtl](../../../Part2_RTL/designs/output_stationary/hardware/rtl/)，其中 `array/os_mac_array.v`、`pe/os_mac_tile.v`、`buffers/ififo.v` 是新增的。
- testbench、向量和 runner：[Part2_RTL/designs/output_stationary/hardware/tb](../../../Part2_RTL/designs/output_stationary/hardware/tb/)。
- 设计说明：[part2_rtl.md](../../../archive/Team_Repo/output_stationary/docs/design/part2_rtl.md)。
- Quartus 运行与报告：[Part4_FPGA/team/alpha/quartus/output_stationary](../../../Part4_FPGA/team/alpha/quartus/output_stationary/)。
- 上板脚本、RTL 和证据：[Part4_FPGA/team/alpha/ax7020/output_stationary](../../../Part4_FPGA/team/alpha/ax7020/output_stationary/)。

## 本机复跑

2026-12-02 在 `archive/Team_Repo/output_stationary` 下运行 `python -B hardware/tb/run_sim.py`（Icarus Verilog 10.1），23 个步骤全部通过：in-place 调度 7 个用例 1,792 项比对，tap-wise 调度 10,752 项比对，均零不匹配。记录在 [output_stationary.results.json](../../../archive/Team_Repo/rerun-20261202/output_stationary.results.json)，运行时的限制见 [Team_Repo/README](../../../archive/Team_Repo/README.md#在这里运行时的限制)。Quartus 和上板没有复跑。
