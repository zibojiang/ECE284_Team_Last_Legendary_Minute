# Part6 · 优化与实板扩展

本目录集中保存原课程 Alpha1–6 的说明。实际开发入口已经统一：Alpha2 硬件在 [Part2 pipelined](../../Part2_RTL/designs/pipelined/README.md)，验证及 padding-skip 在 [Part3 pipelined](../../Part3_Verification/pipelined/README.md)，Quartus 在 [Part4 pipelined](../../Part4_FPGA/pipelined/README.md)；Alpha3 板级工程在 [Part4 AX7020](../../Part4_FPGA/ax7020/README.md)。

2026-12-04：本目录保留课程 +alpha 编号。Alpha4 实际代码见 [Part2 OS](../../Part2_RTL/designs/output_stationary/README.md)，Alpha5 见 [Part2 多核](../../Part2_RTL/designs/multicore/README.md)，Alpha6 见 [Part1 BERT](../../Part1_Models/bert_tiny/README.md)。团队 FPGA 工程见 [Part5 team](../../Part4_FPGA/team/README.md)。

基线为 Part2 的课程接口 core/corelet：8×8 weight-stationary W4A4 阵列、L0、OFIFO、SFU 与 HW7 SRAM。各扩展复用当前 Part2 模块和 Part3_Verification 的 golden，独立 filelist 指定改变的模块。

- [Alpha1 PaddingSkip](alpha1/README.md)：跳过 padding 零贡献。旧命令接口配置已退役，当前由 Alpha2 testbench 的 +skip=2 执行和验证。
- [Alpha2 PipelinedArray](alpha2/README.md)：行输入错位、逐列输出对齐、连续发射和并行排空 OFIFO，保留课程接口。完整 runner 比较基线、流式版本、skip 模式和兼容调度，并检测坏输入与 RTL 变异。
- [Alpha3 AX7020 OnBoard](alpha3/README.md)：板级 sequencer 重放课程 TB，通过 ROM、比较器和 VIO 完成三图自检。目录和历史实板证据已在本仓库中。

- [Alpha4 OutputStationary](alpha4/README.md)（团队新增）：output-stationary 版 core，部分和留在 PE 中，weight 经 IFIFO 从北边进入。真实训练层 128 个输出全部一致；Quartus 69.96 MHz、192.36 mW、7,559 LE；AX7020 上 50/100 MHz 通过。
- [Alpha5 ScalableMulticore](alpha5/README.md)（团队新增）：`scalable_core` 用带标签的 tile 接口并行驱动多个完整 core。2 核在仿真和 AX7020 上通过；1/2/4 核 Quartus 为 62.09 / 58.99 / 55.01 MHz。

- [Alpha6 BertTiny NLP](alpha6/README.md)（团队新增）：RTL 不改，只换控制调度，让阵列执行 W4A4 BERT-tiny 的全部 22 个矩阵乘法。SST-2 82.45%、AG News 93.03%；10 个真实句子 921,280 个结果在 RTL 仿真中零不匹配。

Alpha4、Alpha5 和 Alpha6 是团队在团队基线 RTL 上完成的，当前代码已按上述功能目录整合，原始代码和证据仍在 [Team_Repo](../../archive/Team_Repo/README.md) 留档，本目录保留课程说明。它们不复用上面三项所引用的 Part2 模块，频率、功耗要与团队基线的 67.91 MHz / 184.76 mW 比较，周期数也不能与 Alpha1、Alpha2 直接比较。Alpha4、Alpha5 和团队基线的上板结果汇总在 [Alpha3 的说明](alpha3/README.md#team-designs-on-the-same-board-2026-11-30-and-2026-12-01)里。

团队海报（根目录的 Final v10 PDF）用的是另一套编号，对应关系如下。Alpha1 和 Alpha2 不在海报上。

| 海报上的编号 | 本目录 |
|---|---|
| Alpha 1 Scalable multicore RTL、Alpha 2 Tiled-layer verification | Alpha5 |
| Alpha 3 Output Stationary Dataflow | Alpha4 |
| Alpha 4 BERT-tiny on the array | Alpha6 |
| Alpha 5 FPGA On-Board Validation | Alpha3 说明里的团队设计一节 |

## 当前验证入口

从仓库根目录执行完整 Alpha2 回归（Windows 安装示例）：

```powershell
& 'F:\Anaconda\python.exe' -B Part3_Verification/pipelined/scripts/run_alpha2.py --iverilog 'F:\iverilog\bin\iverilog.exe' --vvp 'F:\iverilog\bin\vvp.exe'
```

--quick 仅适合开发检查；正式比较使用完整三图套件。+skip=0/1/2 分别选择完整计算、只计算将被累加的空间位置、进一步跳过 padding 零贡献；runner 自动覆盖这些模式。

## 归档结果与报告边界

Alpha2 的[归档仿真](../../Part3_Verification/pipelined/results/verify-20261104T204101Z-4e4d7d/summary.md)记录阶段 1–7 从 8256 降到 921 cycles，叠加 skip=2 为 653 cycles。该窗口排除验证读回等开销，不能与 TB 的 total 混用。[32-bit psum 版的回归](../../Part3_Verification/pipelined/results/verify-20261222T060604Z-993fa9/summary.md)周期数相同。

Alpha2 当前源码（32-bit psum）的 [Quartus 结果](../../Part4_FPGA/pipelined/results/run-20261222T205235Z-4b2388/summary.md)为 Slow 1200mV 100C 下 92.63 MHz、6,928 LE、178.41 mW；同一流程下的 [32-bit 基线](../../Part4_FPGA/results/run-20261222T205234Z-4ab797/summary.md)为 96.79 MHz、5,749 LE、170.89 mW。[16-bit 版的归档结果](../../Part4_FPGA/pipelined/results/run-20261104T202839Z-ad9d09/summary.md)为 99.03 MHz、5,269 LE、168.44 mW，只对应当时的源码。功耗都是 50 MHz、20% 输入活动率下的 vectorless 估算。

Alpha3 的[历史实板报告](alpha3/ALPHA3_REPORT.md)记录 16-bit psum 版基线在 AX7020 上以 50/100 MHz 完成三图自检，以及损坏 golden 后按预期失败；32-bit 版的构建和实板结果见 [Part4 AX7020](../../Part4_FPGA/ax7020/README.md)。实板功能验证、Vivado 估算功耗和 Part5 Cyclone IV corelet 结果须分别说明；没有板级实测功耗。

[2026-11-08 GUI 实板记录](../../Part4_FPGA/ax7020/evidence/gui-20261108-base50/summary.md)另存本轮 50 MHz 实现报告和用户的 sample 0/1、inter=1 截图；这两组均为 420 checks、9681 cycles、0 mismatches。其余样本/模式、100 MHz 和负向测试没有计入本轮确认范围。

展示应解释可复现的改进和代价：相同输入、golden、周期窗口，以及面积/频率/估算能量的条件。结论以相应日志为依据。
