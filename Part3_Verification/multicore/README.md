# 1 / 2 / 4 / 8 核同负载性能基准

## 以流水线单核为基准的加速比

[对比报告](SPEEDUP_REPORT.md)把本项目的单核基准（流水线版）和多核放在同一个任务上，部分和都是 32 位。64 输出通道卷积上，四核是最快的流水线单核的 5.35 倍，八核是 8.79 倍，八核分给 2 个数据口后是 11.82 倍。

```powershell
python -B Part3_Verification/multicore/run_speedup.py --verify speedup-32b
```

下文各节里的“单核”是多核测试平台自带的单核配置，计算核来自团队基线 B，和流水线版不是同一个设计。

## 实验索引

[8 核接 2 个 DMA](DUAL_DMA_REPORT.md) 把 8 个核分成两个簇，每个簇接一个 AXI DMA，已经在 AX7020 上以 100 MHz 运行，结果全部正确。512 通道层从启动到最后一个结果送出，仿真里首次加载是 2,618 拍，权重常驻是 2,330 拍，板上各多 11 拍。报告里有周期、面积、时序、上板时间和缓存处理的对比。

```powershell
# 前四条只复核归档；最后一条重新仿真，需要 Verilator（Windows 上可以装在 WSL2 里）
python -B Part3_Verification/multicore/run_dual_dma.py --verify dual-dma-v1
python -B Part4_FPGA/dual_dma/scripts/build.py verify
python -B Part4_FPGA/dual_dma/scripts/board.py verify
python -B Part4_FPGA/dual_dma/scripts/cache_board.py verify
python -B Part3_Verification/multicore/run_dual_dma.py --tag my-dual-dma
```

[八个核用几个数据口](MULTIPORT_REPORT.md)是选 2 个口的依据，把同样的 8 个核分给 1、2、4、8 个独立的口。拆成 2 个口时，512 通道层首次加载从 3,842 拍降到 2,549 拍，核的 RTL 不变。这个实验只有仿真，没有接 DMA。

[统一四核验证与复现](unified/README.md)覆盖卷积、BERT FFN1 和 FFN2，比较同一实现使用双核和四核时的延迟。[实验报告](../../docs/research/unified.md)区分按命令和按时钟施加的两类停顿。

[多核调度研究路线](../../docs/research/README.md)与[主机停顿实验](../../docs/research/host-issue.md)使用 32 位写接口，分别比较主机发出命令的速度和停顿发生的时刻。

## CPU、GPU 和 FPGA 延迟对比

查看[平台对比与复现方法](PLATFORM_REPORT.md)和[交互计算器](results/platforms-v1/index.html)。512 通道卷积的八核首次加载为 3,842 拍，复用权重为 2,245 拍。CPU 和 GPU 采用本机单请求计时。FPGA 延迟由 RTL 周期和独立模块时钟推算，尚未计入实板通信代价。板上实测见 [8 核接 2 个 DMA](DUAL_DMA_REPORT.md)。

```powershell
python -B Part3_Verification/multicore/verify_packed.py
python -B Part3_Verification/multicore/compare_platforms.py
```

## 输入驻留与本地累加

[最新基准与复现方法](LOCAL_ACCUM_REPORT.md) 给出四核布线后的资源和时序。64 通道从原始单核的 18,224 拍降至四核的 977 拍，同频加速 **18.65×**。固定四核和主机事务量，仅切换累加数据通路和时序器时，64 通道为 **1.40×**，真实 VGG16 卷积样本的 512 通道为 **1.39×**。下文保留原架构的历史结果和限制。

```powershell
python -B Part3_Verification/multicore/verify_local_accum.py
python -B Part3_Verification/multicore/run_local_accum.py --channels 64 --seeds 7 --cores 4
```

## 新增：融合调度的每核时序器

在每核自主控制的基础上，新的 [融合时序器](../../Part2_RTL/designs/multicore/fused/README.md) 只改变本地指令的发出时刻：每个 tap 只发射会被读取的 16 个位置，读、推入、发射和写回重叠成一条流水，tap 之间不再等阵列排空，SFU 每拍一次 PMEM 访问。计算核、wrapper、主机协议、工作负载和计时范围都不变。

32 输出通道任务的 1/2/4 核周期为 **2,232 / 1,374 / 945**，64 输出通道为 **4,464 / 2,748 / 1,890**。相对原始直接命令单核的 9,112 周期是 **4.08× / 6.63× / 9.64×**，其中单核的 4.08× 没有增加任何 PE；相同核数下比分阶段时序器快 4.09× / 3.51× / 2.82×。主机改用连续顺序（有空核就装载，最早的分块完成就读回）后，四核为 891 和 1,506 周期，即 10.23× 和 12.10×，硬件与事务数不变。完整比较、瓶颈分析、故障注入和综合结果见 [融合调度报告](FUSED_REPORT.md)。

这些是同频假设下的 RTL 周期结果。单核 OOC 综合通过，面积与原时序器基本相同；2 核和 4 核的综合发现共享 wrapper 中一个原本就存在的组合环告警，修复前多核配置不能进入布局布线。没有可达频率、功耗或上板数据。

```powershell
# 从仓库根目录运行；默认融合时序器、批次屏障顺序，Cout=32,64 × seeds=7,23,284 × cores=1,2,4。
python -B Part3_Verification/multicore/run_fused.py --tag my-fused

# 连续主机顺序；原时序器在同一测试平台上的对照（与归档逐项核对）。
python -B Part3_Verification/multicore/run_fused.py --host-policy stream --tag my-fused-stream
python -B Part3_Verification/multicore/run_fused.py --sequencer staged --tag my-staged-reference

# 主机停顿、非法请求和提前读回检查；单独记录为 validation。
python -B Part3_Verification/multicore/run_fused.py --tag my-fused-protocol --output-channels 32 --seeds 7 --cores 1,4 --host-gap 2 --protocol-check

# golden 翻转与 7 个时序器变异体的检出；需要保留对应的 work 目录。
python -B Part3_Verification/multicore/check_fused_faults.py Part3_Verification/multicore/results/my-fused/summary.json

# OOC 综合与代价报告，需要 Vivado；图表需要 matplotlib。
python -B Part3_Verification/multicore/run_fused_synthesis.py --cores 1 --evidence Part3_Verification/multicore/results/my-fused/checks/synthesis-1core --tag my-fused-1core
python -B Part3_Verification/multicore/plot_fused.py Part3_Verification/multicore/results/my-fused/summary.json --stream Part3_Verification/multicore/results/my-fused-stream/summary.json --staged-harness Part3_Verification/multicore/results/my-staged-reference/summary.json
```

新入口使用参数化的测试平台 [fused_perf_tb.v](tb/fused_perf_tb.v)，工作副本写入 `Part3_Verification/work/multicore_fused/<tag>`，结果写入本目录 `results/<tag>`。它同时核对两份归档测量的输入：`--legacy-baseline` 默认 `results/benchmark-20261205/summary.json`，`--staged-reference` 默认 `results/autonomous-20261205/summary.json`。原有的 `run_autonomous.py`、`run_perf.py` 及其测试平台和证据保持不变。

## 上一阶段：每核 RTL 自主控制

为解除逐拍共享命令供给瓶颈，新增 [每核本地控制器](../../Part2_RTL/designs/multicore/autonomous/README.md) 和独立测试入口。主机仍只有一个事务入口，计算核保持原样，输入/权重加载和最终读回均纳入计时。

32 输出通道任务的新 1/2/4 核周期为 **9,120 / 4,818 / 2,667**，双核/四核加速为 **1.8929× / 3.4196×**，四核并行效率 **85.49%**。64 输出通道为 **18,240 / 9,636 / 5,334**，扩展比相同。新单核比原单核只多 8 拍。完整比较、协议检查、单核 OOC 综合和适用范围见 [自主控制性能报告](AUTONOMOUS_REPORT.md)。这是 RTL 周期结果，尚无新架构的布局布线、上板或频率测量。

```powershell
# 从仓库根目录运行；默认 Cout=32,64 × seeds=7,23,284 × cores=1,2,4。
python -B Part3_Verification/multicore/run_autonomous.py --tag my-autonomous

# 主机停顿、非法请求和并发读回检查；单独记录为 validation。
python -B Part3_Verification/multicore/run_autonomous.py --tag my-protocol --output-channels 32 --seeds 7 --cores 1,4 --host-gap 2 --protocol-check

# 可选图表，需 matplotlib；raw/ReLU 故障注入也支持新的 summary。
python -B Part3_Verification/multicore/plot_autonomous.py Part3_Verification/multicore/results/my-autonomous/summary.json
python -B Part3_Verification/multicore/check_failure_detection.py Part3_Verification/multicore/results/my-protocol/summary.json
```

新入口将工作副本写入 `Part3_Verification/work/multicore_autonomous/<tag>`，结果写入本目录 `results/<tag>`。它逐组核对旧基准的输入和计算核来源；`--baseline` 可指定另一份匹配的已通过基准，默认使用 `results/benchmark-20261205/summary.json`。每次使用新 tag，避免覆盖证据。

以下部分保留**优化前的直接命令基准**及其测量范围，供前后比较。

## 原始直接命令基准

本基准比较同一份 W4A4 卷积在 **1、2、4 个 8×8 核**上的执行周期、加速比和并行效率。基准使用团队基线 B 的多核实现，独立于本项目单核的流水化实验；不把不同基线的周期拼接比较。

2026-12-05 实测：18 组 RTL 仿真全部通过，27,648 个 raw/ReLU 数值比较无差异。32 输出通道的 1/2/4 核总周期为 **9,112 / 8,568 / 8,296**；四核加速 **1.098×**、并行效率 **27.46%**。64 输出通道周期加倍，加速比相同。详见 [性能分析](PERFORMANCE_REPORT.md)、[完整 JSON](results/benchmark-20261205/summary.json)、[CSV](results/benchmark-20261205/summary.csv) 和 [图表](results/benchmark-20261205/scaling.svg)。

## 运行与检查

从项目根目录运行，Python 3.10+；仿真入口仅依赖 Python 标准库和 Icarus Verilog：

```powershell
# 默认：Cout=32,64 × seed=7,23,284 × cores=1,2,4，共 18 组。
python -B Part3_Verification/multicore/run_perf.py

# 快速复现一个负载；保留 1/2/4 核的公平比较。
python -B Part3_Verification/multicore/run_perf.py --output-channels 32 --seeds 7

# 工具不在 PATH 时指定目录；每次使用新的 tag，禁止覆盖证据。
python -B Part3_Verification/multicore/run_perf.py --iverilog-bin F:/iverilog/bin --tag my-comparison

# 数值参考、fixture 身份和错误读回检查。
python -B -m unittest discover -s Part3_Verification/multicore/tests -v

# 基准完成后，对其编译结果做 raw/ReLU 单比特 golden 错误检测。
# 将路径换成新运行结果；需要保留对应的 work 编译目录。
python -B Part3_Verification/multicore/check_failure_detection.py Part3_Verification/multicore/results/my-comparison/summary.json

# 可选图表：使用装有 matplotlib 的 Python。
python -B Part3_Verification/multicore/plot_results.py Part3_Verification/multicore/results/my-comparison/summary.json
```

可重建源副本和编译文件写入 `Part3_Verification/work/multicore_performance/<tag>`（Git 忽略）；输入、日志、读回、hash 和指标写入本目录 `results/<tag>`。失败返回非零状态，并保留失败原因。`--cores` 必须包含单核基线；本版仅支持已验证的 32/64 输出通道任务。

本机受限执行环境曾使 32-bit Icarus 启动报 Windows DLL 重定位错误；同一工具在正常执行环境中可运行，不需要改动 RTL 或工具安装。正式结果使用 Icarus Verilog 10.1。

## 实验边界

- 固定输入通道 8、输出特征图 4×4、3×3 卷积、padding=1、无 bias，随后执行 ReLU。
- 主工作负载为 32、64 个输出通道，分别对应 4、8 个完整的八输出通道分块。所有核配置使用相同的输入、权重、整数 golden 和分块策略。
- 使用可重复的合成整数数据，激活为 unsigned 4-bit、权重为 signed 4-bit、部分和为 signed 32-bit。这是受控卷积基准，不是完整 VGG16/BERT 推理，也不声称这些随机权重是训练模型的权重。
- 三种配置都通过同一个 `scalable_core` 顶层，每拍最多接受一条 `tile_cmd`。没有增加指令广播、DMA、共享输入存储或每核自主控制器。
- 每个逻辑分块都加载一次输入，每个 kernel tap 都加载对应权重；不让某一种核配置独享跨分块输入驻留优化。
- 采用相同的阶段式调度规则。允许多个阵列内部流水同时推进，但加载、L0 准备、执行发射、部分和写回、SFU 和最终输出阶段依次推进。这不是各配置可达到的最优调度证明。

## 计时与正确性

计时从第一次分块分配开始，覆盖输入/权重加载、内部数据搬运、执行、部分和写回、SFU 累加、ReLU、最终结果读回、分块释放与末尾复位排空。初始 reset、Python 数据生成、模拟器启动、文件读写的宿主机耗时不计入 RTL 周期。

原功能 testbench 的逐 tap 调试读回、重复/非法请求等负向协议检查不进入性能计划。原始累加结果需要被 PMEM 读取后才能执行 ReLU，TB 在这次必要读取时顺便检查 raw 输出，不新增调试读命令；最终 ReLU 结果通过正常顶层接口读取。Python 再独立重组所有 tag/pixel/lane，并与直接整数卷积核对。

所有仿真使用相同 RTL 文件及相同补丁。源码从个人项目的受来源校验的 Part2 副本生成到 work，复用已有 AX7020 流程的 release-reset 寄存修复和 SRAM 端口声明修复，记录补丁前后 hash。导入的原始 RTL、历史证据及外部团队仓库均不改写。

## 指标解释

- `total_cycles`：上述接口范围内的总周期，不是模拟器墙钟时间，也不包含实际 PS/DDR/DMA 系统。
- `speedup`：同一数据/输出通道配置下，单核总周期除以当前配置总周期。
- `parallel_efficiency`：`speedup / NUM_CORES`。核数增加同时增加了 PE 数量：1/2/4 核对应 64/128/256 PE。
- 命令占用率：被接受的命令数除以总周期；分配、释放和空拍分别核算。
- 阶段周期：互斥的调度阶段，其和必须等于总周期。阶段内部可有不同核同时忙碌，不能把阶段周期与 busy-core-cycles 再相加。
- `array_busy` 统计包含权重传播及流水排空，只说明阵列中存在在途工作，**不等于有效 MAC 数或 PE 利用率**。

主比较只使用周期数，等价于在共同频率下比较执行时间。仿真时钟不是 FPGA 时序收敛的证据。本次实验不重新综合、不重新估计功耗、不上板；历史 [Quartus 1/2/4 核实现结果](../../Part4_FPGA/team/alpha/quartus/multicore/README.md) 可以作为资源代价的背景，但不当作本轮测量。

## 分析方式

首先检查全部输出一致、各核配置执行相同数量的命令与计算分块，再比较核数增加后哪些阶段缩短。若总命令数不变且命令入口接近每拍满载，增加阵列只能减少有限的等待时间；这时应把瓶颈归因于当前指令计划和共享入口，而不能把四核的理论 PE 峰值当作实际四倍加速。

同样需要区分两种问题：这里回答“增加到四倍 PE 后的扩展收益”；四个 8×8 与一个 16×16 的同 PE 数量对比，需要另外实现并验证 16×16 阵列，不在本基准范围内。
