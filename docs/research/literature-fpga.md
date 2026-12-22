# FPGA 多核调度、延迟模型与跨模型执行

[研究问题与投稿路线](README.md) · [首轮 RTL 实验](host-issue.md) · [各停顿模式的原始计数](../../Part3_Verification/multicore/results/issue-mixed/patterns.csv)

**最值得检验的问题**　在已知层形状、复用状态和传输时间窗的条件下，近期的停顿记录还能否帮助调度器用更少的核满足延迟预算？分核错峰、按时隙分配带宽、按端口时间窗估算停顿，以及 CNN 和 Transformer 共用阵列，都已有研究先例。要分离新信号的贡献，首先要让这些方法在相同条件下参与比较。

以下选取十篇与本项目直接相关的原始工作。右栏是建议移植到本项目的对照实验，尚未复现原论文的系统或数值。文献范围截至 2026 年 12 月 15 日，未覆盖所有相关工作。

## 共享带宽与核间调度

| 论文与出处 | 已有方法与适用范围 | 本项目的差异和复现实验 |
|---|---|---|
| Jung 等，IEEE Computer Architecture Letters 2018，[Partitioning Compute Units in CNN Acceleration for Statistical Memory Traffic Shaping](https://doi.org/10.1109/LCA.2017.2773055) · [作者版](https://arxiv.org/abs/1806.06541) | CNN 不同层的访存需求波动。组内同步、组间异步可以平滑流量，也会牺牲部分权重复用。论文用多核处理器评估。 | 当前实验在单层外部插入停顿。先比较各核尽早启动、分组固定错峰和根据历史停顿选核。记录权重重载量、峰值请求数和延迟，判断仅错峰能否获得相同收益。 |
| Venieris 和 Bouganis，FPL 2018，[f-CNNx](https://doi.org/10.1109/FPL.2018.00072) · [论文 §III-C](https://cas.ee.ic.ac.uk/people/sv1310/papers/%5B2018%5D_fpl_fcnnx_mapping_multiple_cnns_on_fpgas.pdf#page=4) | 在一块 FPGA 上部署多个 CNN，联合分配资源并按周期性时隙调度外存传输，通过速率控制降低争用。 | 当前四核共享一条主机命令通道。为不同核分配固定传输时隙，在开发集调好配额。引入多请求后再比较任务级配额，记录未用时隙和尾延迟。 |
| Lu 等，ACM FPGA 2021，[Demystifying the Memory System of Modern Datacenter FPGAs for Software Programmers through Microbenchmarking](https://doi.org/10.1145/3431920.3439284) · [作者版](https://www.sfu.ca/~zhenman/files/C20-FPGA2021-uBench.pdf#page=1) | 在 U200、U280 上测量端口数、位宽、最大突发长度和连续访问大小对有效带宽的影响。 | 主机每 128 条命令集中停一次，与 AXI 一次传输的拍数是两个变量。接入目标板后分别扫描突发长度、并发未完成请求数与竞争流量，记录读写握手和有效字节数。数据中心板卡的数值不能直接套用。 |

## 从数据复用到逐周期延迟

| 论文与出处 | 已有方法与适用范围 | 本项目的差异和复现实验 |
|---|---|---|
| Kwon 等，MICRO 2019，[Understanding Reuse, Performance, and Hardware Cost of DNN Dataflows](https://doi.org/10.1145/3352460.3358252) · [MAESTRO 论文](https://par.nsf.gov/servlets/purl/10168817#page=1) | 用时空映射描述数据流，分析数据复用、缓存需求、片上互连带宽和性能。 | 固定 8×8 阵列映射，按层形状和复用计算各类数据量。将它与接口平均服务率组成静态基线，再检验加入停顿历史的收益。主机发令率和片上互连带宽应分开记录。 |
| Mei 等，DATE 2022，[A Uniform Latency Model for DNN Accelerators with Diverse Architectures and Dataflows](https://doi.org/10.23919/DATE54114.2022.9774728) · [论文 §III](https://lirias.kuleuven.be/bitstream/20.500.12942/694537/2/Latency_modeling_DATE_camera_ready.pdf#page=1) | 对不同操作数比较可用的传输窗口和实际所需时间，考虑单缓冲、双缓冲、端口共享以及计算能遮盖的搬运时间。 | 这是比全层平均速率更强的对照。为权重装入、激活广播和结果回收分别估计窗口，显式计入端口重叠。对留出轨迹同时比较周期误差与核数选择错误。 |
| Raj 等，ISPASS 2025，[SCALE-Sim v3](https://doi.org/10.1109/ISPASS64960.2025.00026) · [论文 §V-B](https://arxiv.org/pdf/2504.15377#page=6) | 支持多核脉动阵列仿真，结合 Ramulator 模拟 DRAM 请求的排队和存储体冲突，回放请求延迟并统计停顿。 | 项目现有模型按已知命令序列重建握手和 DONE 等待。接入存储系统后，导出带时间、地址和长度的数据请求，改变步幅和地址映射后对比模拟与板测。ALLOC、START 等控制命令单列。 |
| Genc 等，DAC 2021，[Gemmini](https://doi.org/10.1109/DAC18074.2021.9586216) · [作者维护的实现](https://github.com/ucb-bar/gemmini) | 通过处理器、加速器和软件栈联调评估系统代价。公开实现包含可配置的数据流、分组片上存储、累加器和 DMA。 | 将局部累加与按实际需求缩小的 PMEM 放在相同存储预算下比较。分别报告阵列计算、主机协议、含 DMA 的请求延迟，避免把一个系统的核内周期与另一个系统的总耗时直接相除。 |

## CNN 和 Transformer 共用硬件

| 论文与出处 | 已有方法与适用范围 | 本项目的差异和复现实验 |
|---|---|---|
| Song 等，Journal of King Saud University – Computer and Information Sciences 2024，[High-throughput systolic array-based accelerator for hybrid transformer-CNN networks](https://doi.org/10.1016/j.jksuci.2024.102194) · [全文](https://link.springer.com/article/10.1016/j.jksuci.2024.102194) | 用双模式三维脉动阵列映射卷积与多头注意力，并实现 Softmax 和 LayerNorm 等模块。 | 在同一控制器上交替执行卷积和 FFN，检查数据布局、累加和权重标签。单列算子覆盖范围。若报告完整推理，还要计入非线性算子、格式转换与主机往返。 |
| Oh 等，FCCM 2025，[A Multimodal AI Acceleration with Dynamic Pruning and Run-Time Configuration](https://doi.org/10.1109/FCCM62733.2025.00072) · [作者公开的一页稿](https://hyun-woo-oh.github.io/assets/pdf/preprint/2025_FCCM_paper.pdf) | 介绍在权重驻留、输出驻留和 SIMD 之间切换的可配置计算核，以及面向视觉 Transformer 的剪枝。短文可支持机制对照。 | 固定量化、数据流与稠密运算量，在同一比特流里只改变参与运算的核数。测量切换、排空与权重迁移开销，隔离剪枝或运算量变化造成的影响。 |
| He 等，IEEE ASAP 2025，[METAL](https://doi.org/10.1109/ASAP65064.2025.00023) · [IEEE 摘要](https://ieeexplore.ieee.org/abstract/document/11113558) | 摘要介绍消除注意力内循环依赖、控制长上下文片上存储需求，以及多个 Transformer 数据流共用 PE 阵列。 | 先把固定权重 FFN 与每次输入都会改变 K、V 的注意力乘法分开。改变序列长度、重复与切换句子，检查复用失效和缓冲容量。16 个 token 的实验只能说明短序列行为。 |

## 第一组有判别力的实验

在 [VGG16 features.30 的首轮测试](host-issue.md)中，5,860 条命令和 17,580 拍注入空闲保持不变。均匀停顿时，两核比四核多用 0.58% 的周期。每 128 条命令把停顿集中在第 64 号前时，该差距达到 11.34%。**两种情况下四核都更快**。差异影响的是在延迟预算下能否少用两个核。该实验没有测得板上 DDR 带宽，也没有证明在线选核获益。

1. **把命令序号与物理时间分开。** 先保留按命令序号注入空拍的复现实验，分别只对数据、只对控制和对全部命令施加停顿。再按同一绝对时钟时间表提供外部服务机会，让不同核数面对相同的外部可用窗口。记录每个窗口实际服务的命令种类和空闲机会。核数改变后，相同序号的命令可能处于不同阶段。
2. **逐项增加可用信息。** 依次比较固定核数、层形状和平均速率、再加传输窗口、再加历史停顿。将固定错峰与时隙分配作为独立调度对照。所有在线策略仅使用决策时已知的信息。完整未来轨迹只给离线穷举方法，用来计算同一组动作的最优结果。
3. **用相同计算量、不同流量的任务检验泛化。** 先比较 BERT FFN1 的 16×128×512 和 FFN2 的 16×512×128，再比较单头 QKᵀ 的 16×64×16 和 PV 的 16×16×64。维度顺序均为 M×K×N。每对 MAC 数相同，输入输出流量与列并行度不同。按整层、序列长度和完整停顿轨迹划分开发集与测试集，保留无停顿和历史无预测价值的随机轨迹。
4. **按决策后果判定。** 预先给各类请求确定延迟预算，计入决策和切换成本。报告违约率、P95/P99 延迟、每请求占用的核周期数和逐元素正确性。若传输窗口已经解释了全部差异，或历史预测的收益被切换成本抵消，应保留简单策略。只有独立编译的两核与四核结果时，结论限于静态规模选择。
