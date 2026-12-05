# Alpha5 · 可扩展多核（团队新增）

团队新增的 +alpha，对应课程建议里的 "scalable design, e.g., multi-core for tiled layer processing"。RTL 作者 yiming-lu，来自组内仓库分支 `alpha-scalable-multicore`（设计提交 `3df6c1d`）；扩展 testbench 作者 wuwlwuwl，来自分支 `multicore-testbench` @ `0dd7d0a`。

本目录保留课程编号说明。实际源码、filelist 和测试位于 [Part2_RTL/designs/multicore](../../../Part2_RTL/designs/multicore/README.md)，统一入口为 `Part3_Verification/run_design.py --design multicore`。原始团队快照继续用于归档对照。

## 原理

- `scalable_core` 例化 `NUM_CORES` 个完整且未修改的 `core`。每个 core 有自己的 XMEM、PMEM、L0、OFIFO、SFU 和 8×8 阵列，所以不同输出通道的 tile 可以各自保留权重并同时执行，不会争用存储。
- 主机用三种操作驱动它：
  1. 分配一个逻辑 `tile_id`，由 round-robin 分配器指定一个空闲 core。
  2. 发送带 `tile_id` 标签的 34 位课程控制指令。wrapper 查出该 tile 所属的 core 并只驱动它，其他 core 收到空闲指令。
  3. 工作排空后释放 tile。core 还有未完成的工作时，释放会被反压。
- PMEM 读结果带着 `tile_id` 标签从共享输出返回，上层按逻辑 tile 把结果归位。

## 与本项目基线的关系

`scalable_core` 例化的是团队基线的 `core`（psum 32 bit），不同于 `Part2_RTL/rtl/` 的原基线 A core。它是纯新增的 wrapper，没有修改团队基线的任何文件，现作为独立变体保存在 `Part2_RTL/designs/multicore/`，原基线 A 不变。

Quartus 的数字包含每个 core 的 SRAM 和 tile 路由，适合在不同核数之间比较，不能与 Part5 的 corelet 结果直接比较。

## 结果

| 项目 | 结果 | 证据 |
|---|---|---|
| 仿真（RTL 分支自带的回归） | 1–4 核均可编译；2 核 2 tile 的功能仿真 280 项检查通过 | [结果记录](../../../archive/Team_Repo/multicore/docs/results/scalable_alpha_validation.json) |
| 仿真（扩展 testbench，组内记录） | 2 核 3 tile 分 2 波：7,544 周期、1,500 个带标签响应，raw 和 ReLU 各 384 个输出全部一致。真实训练层拆到 2 核：4,939 周期，128 个输出全部一致 | [tiled 卷积](../../../archive/Team_Repo/multicore_tb/docs/results/scalable_alpha_validation.json)、[真实层](../../../archive/Team_Repo/multicore_tb/docs/results/scalable_part4_golden_validation.json) |
| Quartus（含 SRAM，1 / 2 / 4 核） | 62.09 / 58.99 / 55.01 MHz（Slow 1200mV 100C）；235.34 / 332.95 / 544.15 mW；6,845 / 13,862 / 28,348 LE | [Quartus 说明](../../../Part4_FPGA/team/alpha/quartus/multicore/README.md) |
| AX7020 上板（2 核） | 50 和 100 MHz 均通过，4 个 testbench 用例，包含拆到 2 核的真实训练层；损坏 ROM 的对照按预期失败；setup WNS 7.261 / 0.701 ns | [上板说明](../../../Part4_FPGA/team/alpha/ax7020/multicore/README.md) |

上板和 Quartus 用的是 `scalable_core.v` 的板级版本：原文件有一条组合环路（Vivado DRC LUTLP-1），板级脚本用一处改动把由释放触发的 core 复位改为寄存输出。组内分支本身没有改动，见[上板说明里的 board fix](../../../Part4_FPGA/team/alpha/ax7020/multicore/README.md#the-board-fix)。

## 位置

- RTL 和自带回归：[Part2_RTL/designs/multicore/hardware](../../../Part2_RTL/designs/multicore/hardware/)，即 `rtl/scalable_core.v`、`tb/scalable_core_tb.v`、`tb/run_scalable.py`、`filelists/scalable_core.f`。
- 设计说明：[scalable_alpha.md](../../../archive/Team_Repo/multicore/docs/design/scalable_alpha.md)。
- 扩展 testbench 和向量脚本：[Part2 多核扩展 TB](../../../Part2_RTL/designs/multicore/supplemental/hardware/tb/)，即 `scalable_core_tb.v` 和 `scalable_vectors.py`；说明在 [scalable_alpha.md](../../../archive/Team_Repo/multicore_tb/docs/design/scalable_alpha.md)。
- Quartus 运行与报告：[Part4_FPGA/team/alpha/quartus/multicore](../../../Part4_FPGA/team/alpha/quartus/multicore/)。
- 上板脚本、RTL 和证据：[Part4_FPGA/team/alpha/ax7020/multicore](../../../Part4_FPGA/team/alpha/ax7020/multicore/)。

## 本机复跑

2026-12-02 在 `archive/Team_Repo/multicore` 下运行 `python -B hardware/tb/run_scalable.py`（Icarus Verilog 10.1），6 个步骤全部通过。记录在 [multicore.results.json](../../../archive/Team_Repo/rerun-20261202/multicore.results.json)。

扩展 testbench 没有复跑：`multicore_tb` 分支没有 `scalable_core.v`，它的说明里提到的 `run_scalable.py --part4-golden` 选项也不在任何分支里。RTL 与这套 testbench 的组合由上板自检的仿真覆盖。Quartus 和上板没有复跑。
