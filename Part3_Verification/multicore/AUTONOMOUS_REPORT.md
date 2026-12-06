# 每核自主控制：解除共享微指令入口瓶颈

测量日期：2026-12-05（America/Los_Angeles）。本次在个人项目中新增每核 RTL 控制器，继续复用团队基线 B 的 8×8 WS 计算核。性能记录见 [JSON](results/autonomous-20261205/summary.json)、[CSV](results/autonomous-20261205/summary.csv)；优化前记录保留在 [原性能报告](PERFORMANCE_REPORT.md)。

## 改了什么

原实现要求主机通过一个共享入口，逐拍发送数据搬运、阵列执行、部分和写回和 SFU 操作。多个阵列虽然可以同时有在途工作，但控制指令仍串行供给，四核加速只有 1.0984×。

新增 [tile_sequencer.v](../../Part2_RTL/designs/multicore/autonomous/rtl/tile_sequencer.v) 为每个核生成本地指令；[autonomous_multicore.v](../../Part2_RTL/designs/multicore/autonomous/rtl/autonomous_multicore.v) 管理共享主机接口、分块标签、读回和复位。主机装入一个分块的输入及九个卷积 tap 的权重后发送 START，该核便自主执行，主机可以接着装载其他核。

这是可综合的 RTL 改动，仿真中没有为每个核增加独立主机命令口。原 core、PE、算术、局部 SRAM 容量以及 read/consume 相邻时序保持一致；本次没有通过合并微指令、减少计算量或省略输出读取取得加速。每核每个分块仍执行 **1,880 条本地微指令、324 次八通道向量发射**。

## 同负载结果

32 输出通道，共 4 个完整的八输出通道分块：

- **1 核：9,120 周期；1.0000×；100.00% 并行效率。**
- **2 核：4,818 周期；1.8929×；94.65% 并行效率。**
- **4 核：2,667 周期；3.4196×；85.49% 并行效率。**

64 输出通道，共 8 个完整分块：

- **1 核：18,240 周期；1.0000×；100.00% 并行效率。**
- **2 核：9,636 周期；1.8929×；94.65% 并行效率。**
- **4 核：5,334 周期；3.4196×；85.49% 并行效率。**

加速比为新架构自己的 `C1 / CN`，并行效率为 `(C1 / CN) / N`。核数 1/2/4 对应 64/128/256 个 PE，因此该实验评估增加计算资源后的扩展性，不是相同 PE 数量的四小核对一大核比较。

三个种子 7、23、284 的周期一致，符合数据无关的固定指令计划。64 通道增加的是完整执行批次，因此周期恰好翻倍；这不证明任意模型规模都具有相同扩展性。

![自主控制前后的周期、扩展性、效率和主机事务量](results/autonomous-20261205/comparison.png)

矢量图：[comparison.svg](results/autonomous-20261205/comparison.svg)。图中每条扩展性曲线均用各自架构的单核结果归一化。

另一个比较口径是**相同核数下优化前后**的变化，以 32 通道为例：

- 单核从 9,112 到 9,120 周期，仅增加 8 拍，约 0.088%；新单核没有被显著拖慢来放大多核加速比。
- 四核从 8,296 到 2,667 周期，新四核比旧四核快 **3.1106×**，周期减少约 **67.85%**。
- 四核相对各自单核的扩展加速，由 **1.0984× 提高到 3.4196×**。该数字与上一项的 3.1106× 使用不同分母。

## 公平比较和计时范围

固定 Cin=8、输出 4×4、3×3 卷积、padding=1、无 bias，最后执行 ReLU。激活为 unsigned 4-bit，权重为 signed 4-bit，部分和为 signed 32-bit。使用可重复的合成整数数据，不声称完成整网 VGG16/BERT 推理或使用了训练权重。

新旧实现及全部核配置使用相同输入、权重和整数 golden，运行器逐组核对历史 fixture 指纹。新设计复用相同来源的计算核，仅在工作副本中应用已有 SRAM 端口声明修复，不使用原 `scalable_core` wrapper。新增 wrapper 的分配和释放采用注册复位。

计时从首次分配开始，覆盖**所有输入/权重加载、内部搬运与计算、必要的部分和访问、ReLU、最终结果主机读回、释放和末尾复位排空**。每个分块都重新加载输入和权重；所有权重预装在原有 2,048-word XMEM 的地址 1024..1095，预装时间没有移出计时窗口。初始 reset、Python 生成文件、模拟器启动和宿主机文件 I/O 不计入 RTL 周期。

raw 结果在执行 ReLU 必需的局部 PMEM 读/消费事件上，通过注册的诊断接口检查；这不是额外的应用输出通道，也不能用来宣称主机输出带宽增加。最终 ReLU 输出仍通过唯一主机入口逐条 READ，并检查响应标签、地址和数值。

## 瓶颈为什么改善，为什么还没到四倍

每个分块原来需要 2,004 条直接控制命令，加分配和释放，共 **2,006 次主机事务**。现在需要：

- 分配 1 次；输入写入 36 次；权重写入 72 次。
- START 1 次；最终输出读取 16 次；释放 1 次。

合计 **127 次主机事务/分块**。32 通道任务的主机事务从 **8,024 降至 508**，减少约 **93.67%**。这两类事务的语义不同：新 START 在 RTL 内展开为许多本地指令，不能把外部事务减少理解为 MAC 工作量减少。

新四核的主机事务占总周期约 **19.05%**。全部核合计仍发出 7,520 条本地微指令，完成相同的 1,296 次向量发射；其中 **2,231 拍至少两个核同时发出本地指令，926 拍四核同时发出，峰值为每拍四条**。因此加速有真实的硬件并行控制作为依据。

剩余限制包括共享接口上的串行输入/权重写入和最终读回、逐核加载带来的启动错位，以及当前调度等待一批全部完成后才统一读回/释放。对本次默认调度，测量满足：

```text
cycles = 129 × tiles + 2151 × waves
waves  = tiles / cores
```

32 通道四核可写成 `516 + 2151 = 2667`。516 拍是该调度公式中随分块数增加的协议与串行调度项；由于数据加载与其他核的计算存在重叠，不能把它解释成全部无法重叠的内存等待。每核一个分块的控制器 busy 为 2,150 拍；`busy_core_cycles` 是跨核求和的量，不能再与总延迟相加，也不等于 PE 利用率。

下一步可以测量完成一个分块便立即读回并补充新分块的连续调度，减少批次屏障和启动尾部开销；随后再评估输入广播、双缓冲和本地 read/consume 流水化。它们尚未纳入本次性能结果。协议测试中的提前读回仅用于正确性覆盖，不与默认性能计划混算。

## 验证与实现边界

- 性能矩阵 **18/18 通过**：2 个输出通道规模 × 3 个种子 × 3 种核数，共 **27,648 个 raw/ReLU 数值比较，零差异**。Python 独立按 tag/pixel/lane 重组并核对整数参考。
- [协议验证](results/autonomous-protocol-20261205/summary.json)：1/4 核，主机事务之间插入 2 拍间隔；检查重复标签、未知标签、满员、运行中访问、待返回响应时释放等。四核验证实际观察到 8 次主机读与其他核内部 PMEM 读同拍，提前读取 16 个结果，数据和响应归属正确。这些包含额外检查的周期不作为性能结果。
- [故障注入](results/autonomous-protocol-20261205/checks/failure-detection/summary.json)：分别翻转 raw/ReLU golden 的首个 lane 最低位，真实编译 TB 均在对应 tile/pixel/lane 检出并以非零状态退出，原始测量向量保持不变。
- [Python 测试](results/autonomous-20261205/checks/python-unittest.log) **6/6 通过**，检查独立参考、读回错误，以及漏计输入、缩短计时、虚假并发、缺失结果和伪 PASS 等不一致证据。
- [单核 OOC 综合](results/autonomous-validation-20261205/checks/synthesis-1core/summary.json)：Vivado 2018.3，Zynq-7020 `xc7z020clg400-2`，零 latch、零 black box、零组合环和零 LUTLP-1 违规。该目录的顶层记录是较早的一轮协议验证；此处引用的综合子目录对应最终 RTL，源文件 hash 已匹配。
- 原有多核设计 [191 个文件的来源预检](results/autonomous-20261205/checks/source-preflight.log) 通过，历史基准保留，团队仓库未修改。正式记录包含编译命令、工具版本、输入/源码/冻结编译副本 hash、逐配置日志和输出。

当前本地状态机专用于上述固定卷积分块，尚不是可执行任意形状、BERT 或 OS 数据流的通用控制器。主机必须在 START 前完成全部输入和权重写入；输出响应接口不支持反压。协议细节见 [RTL 说明](../../Part2_RTL/designs/multicore/autonomous/README.md)。

**性能数字是 RTL 周期加速，按共同频率解释。新设计只做了单核 OOC 综合，尚无 1/2/4 核布局布线、可达频率、功耗或上板测量。** 不能将旧架构的 Quartus 频率或历史双核 100 MHz 板级结果直接套用到该实现，也不将这次结果描述成相对 CPU/GPU 的加速。

## 复现

从仓库根目录运行，使用新 tag 保留原始证据：

```powershell
# 18 组正式性能比较；自动对照已归档 baseline 的相同数据。
python -B Part3_Verification/multicore/run_autonomous.py --tag my-autonomous

# 停顿和非法访问/并发读回覆盖；这不是性能计划。
python -B Part3_Verification/multicore/run_autonomous.py --tag my-protocol --output-channels 32 --seeds 7 --cores 1,4 --host-gap 2 --protocol-check

# Python 检查与真实 TB 故障检测。
python -B -m unittest discover -s Part3_Verification/multicore/tests -v
python -B Part3_Verification/multicore/check_failure_detection.py Part3_Verification/multicore/results/my-protocol/summary.json

# 可选：需要安装 matplotlib。
python -B Part3_Verification/multicore/plot_autonomous.py Part3_Verification/multicore/results/my-autonomous/summary.json
```

仿真需要 Icarus Verilog；本机使用 10.1。工作副本在 Git 忽略的 `Part3_Verification/work/multicore_autonomous/<tag>`；证据保存在 `results/<tag>`。OOC 综合入口为 [synthesis_check.tcl](synthesis_check.tcl)，本次精确源列表、参数和命令保存在 [source-and-command.json](results/autonomous-validation-20261205/checks/synthesis-1core/source-and-command.json)。
