# 多核脉动阵列的调度研究

2026 年 12 月 16 日 · 统一四核实验、选核器与投稿路线

**研究问题**　多个计算核共用一个传输接口时，在什么情况下，仅用平均供数速度会选错核心数？如果加上近期停顿的长度、请求所在的阶段和操作数能否复用，能否用更少的核心满足同一延迟目标？

[统一四核 RTL 实验](unified.md) · [首轮卷积实验](host-issue.md) · [多核 RTL](../../Part2_RTL/designs/multicore/README.md) · [BERT-tiny 映射](../../Part1_Models/bert_tiny/README.md) · [项目贡献来源](../integration/SOURCES.md)

| 想了解的问题 | 证据 |
|---|---|
| 同一个四核阵列能否切换卷积、FFN1 和 FFN2 | [算子与时序对照](unified.md) · [复现步骤](../../Part3_Verification/multicore/unified/README.md) · [Zynq-7020 模块布线](../../Part3_Verification/multicore/results/unified-ooc/README.md) |
| 如果外部带宽按实际时钟分配，结论还成立吗 | [按时钟开放端口的模型](calendar.md) · [FFN2 的 RTL 验证](unified.md) |
| 上次请求的停顿能否预测下次的核数 | [位置扫描与仅使用历史信息的决策实验](history.md) |
| 等两次观测一致再用双核，能否减少误判 | [独立选核 RTL 与失效反例](selector.md) · [选核器布线](../../Part3_Verification/multicore/results/unified-selector-ooc/README.md) |
| 与已有研究怎样区分 | [体系结构与调度](literature-architecture.md) · [FPGA 与延迟模型](literature-fpga.md)，两份合计 19 篇不同论文 |

另外两页属于下一步的设计参考：[八个核用几个数据口](../../Part3_Verification/multicore/MULTIPORT_REPORT.md)，[整个 VGG16 推理要算多少](vgg16-full.md)。

## 先定义怎样才算赢

最低单请求延迟和节省核心是两个不同目标。先固定可用硬件、频率、片上存储和接口宽度，给每一类请求一个延迟预算。在满足预算的条件下，优化每个任务占用的核周期数，并直接记录尾延迟和违约率。核周期是资源占用指标，能耗要另测。

首轮离线分析用相对四核增加 5% 的延迟作为演示。这个数值是在探索数据后选择的。正式实验要预先确定容忍范围，同时画出从 0% 到 20% 的完整曲线。在线调度器只能看到任务形状、已知的缓存状态和历史统计，不能读取未来的停顿，也不能先实测本次四核耗时。

**建议的首个机制**　每个分块记录连续停顿长度、等待结果的拍数、主机握手反压和权重命中。调度器在任务边界上根据最近的统计选择并发核数。把开关核、权重搬迁、更新计数器和做决策的时间都算入。若两核释放的资源无法复用，优先报告可放置的硬件规模，避免推断吞吐或能耗收益。

## 统一 CNN 与 Transformer 执行路径

项目最初的 CNN 多核控制器与 BERT 单核指令回放共用 8×8 算术结构。新增的[统一控制器](../../Part2_RTL/designs/multicore/unified/README.md)已覆盖下表前三项。后两项仍待实现。

| 首批任务 | 等价矩阵维度 M × K × N | 需要验证的行为 |
|---|---|---|
| VGG16 features.30 | 16 × 72 × 512 | 9 组归约，地址生成器直接读卷积窗口 |
| BERT FFN1，16 tokens | 16 × 128 × 512 | 16 组归约，保留 16×8 局部累加块，处理偏置与有符号修正 |
| BERT FFN2，16 tokens | 16 × 512 × 128 | 64 组归约，和 FFN1 的 MAC 数相同，输入输出流量不同 |
| 单头 QKᵀ，16 tokens | 16 × 64 × 16 | K 随句子变化，验证跨请求失效和较少的输出列分块 |
| 单头 PV，16 tokens | 16 × 16 × 64 | V 随句子变化，与 QKᵀ 计算量相同，列并行度不同 |

目前已用 [SST-2 样本 130 的历史记录](../../Part1_Models/bert_tiny/results/rtl_real.json)校验两层真实整数向量。下一步按绝对时钟采集主机与端口轨迹，用独立负载检验历史周期是否可预测。再加入同一算子跨样本切换、不同序列长度和动态操作数。当前每块均重写权重。若引入权重驻留，需核对标签失效和重装代价。完整推理还要包含卷积后的 BN 和激活次序、BERT 的量化与主机算子以及往返传输。

## 先跑哪些对照

| 对照 | 要排除的其他解释 |
|---|---|
| 全核常开、各个固定核数、训练集上每层选出的固定策略 | 仅仅因为基线选择过弱而获益 |
| 按层形状和平均供数速度选核 | 停顿分布和阶段信息是否真的有额外价值 |
| 只增加停顿信息，再分别加入权重状态和阶段信息 | 分离各项贡献，逐一报告额外硬件成本 |
| 同一组可执行调度的离线穷举最优 | 衡量在线策略还能改善多少。穷举结果使用未来信息，只用于评估 |
| 同资源、按实际容量缩小的 PMEM，以及同等优化的原地累加 | [原始 PMEM](../../Part2_RTL/designs/multicore/hardware/rtl/core.v#L83) 的预留空间可能放大 BRAM 收益 |

把开发和测试按层形状、序列长度、缓存状态和停顿轨迹划开。仅换随机输入无法检验固定时序控制器的泛化能力。用真实 AXI 请求和应答轨迹检查仿真假设。至少加入一组不获益的测试，定位任务太短、竞争太弱或切换成本太高的区间。

## 什么结果适合哪类会议

下面是本项目的内部评估标准。各会议的正式投稿规则以对应届次为准。

| 会议 | 对本项目最有说服力的主张 | 决定是否投稿的检查 |
|---|---|---|
| [IEEE ASAP](https://2025.asap-conf.org/call-for-papers/) | 针对特定处理器发现可复现的瓶颈，并提出一个可实现的调度或存储机制 | 统一 CNN 和 FFN，等资源对照，逐项消融，给出控制器代价和失效条件。可参考 [ASAP 2026 的 RH+ 短文](https://2026.asap-conf.org/presentations/) 如何从瓶颈导出调度动作 |
| [ACM FPGA](https://www.isfpga.org/call-for-papers/) | 利用可编程硬件的存储端口、广播或计算与搬运重叠，改善性能与资源的权衡 | 同一器件上比较实现，给出布线后时序、资源、板上带宽与延迟。若主张动态选核，使用同一比特流验证。若主张能效，实测每任务能耗 |
| [MICRO](https://www.microarch.org/micro59/submit/papers.php) | 说明已有策略为什么会系统性误判，提出跨微架构有效的新机制 | 对照最强可实现策略，留出未见层和轨迹，改变阵列、片上存储和互连，评估尾延迟、开销及适用边界。[评审目标 §1.2](https://www.microarch.org/micro59/submit/micro59-sample-paper.pdf#page=1)强调按贡献性质判断证据 |

**停止或调整的条件**　如果用平均带宽和层形状就能在留出集上选出同样好的核数，复杂预测器就没有足够依据。若全部负载都必须全核运行，转向减少数据搬运或改进访存顺序。若收益只在某种 BRAM 分配和布局下出现，优先写 FPGA 设计与测量结果，限定结论的范围。

## 已有研究与需要区分的贡献

- [FPGA 2015 的 CNN 架构探索](https://www.microsoft.com/en-us/research/publication/optimizing-fpga-based-accelerator-design-for-deep-convolutional-neural-networks/)已联合考虑计算和存储带宽。需要解释超出平均速率模型的误差来源。
- [MAESTRO](https://maestro.ece.gatech.edu/)研究层形状、复用和片上访问对数据流的影响。[Planaria](https://microarch.org/micro53/papers/738300a681.pdf)研究空间阵列的动态分割。需要说明新的决策信号及其价值。
- [MoCA](https://people.eecs.berkeley.edu/~ysshao/assets/papers/moca-hpca2023.pdf)研究多租户竞争下的访存速率调节。若扩展到多请求，需对照可实现的速率调节策略。
- [2024 年的混合 Transformer 与 CNN 脉动阵列](https://link.springer.com/article/10.1016/j.jksuci.2024.102194)已经覆盖两类计算。仅支持两个模型不足以界定新贡献。

两份文献对照属于选题调研，正式投稿前还需系统检索相近机制，记录作者分工与代码来源。本轮使用 AI 辅助调研、设计实验、编写 RTL、测试台与脚本、分析数据并撰写说明。投稿前按相应届次的要求披露，包括 [FPGA 2027 的研究过程披露条款](https://www.isfpga.org/call-for-papers/)。
