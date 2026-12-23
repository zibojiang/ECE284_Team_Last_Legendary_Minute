# 可扩展多核 · Alpha5

[统一四核阵列](unified/README.md) 支持在同一硬件实例上顺序运行 VGG16 卷积与 BERT-tiny 的两层 FFN，附接口协议、实验及模块布线证据。

## 64 位权重写入与跨样本复用

[packed_weights](packed_weights/rtl/autonomous_multicore.v) 在一个事务中写入相邻的两个权重字。四核使用 [rtl/core.v](packed_weights/rtl/core.v)，八核推荐 [indexed/core.v](packed_weights/indexed/core.v) 将本地累加地址与主机读取分离。两版共用 [local_accum 时序器](local_accum/rtl/tile_sequencer.v)，同名模块按变体择一编译。[平台报告](../../../Part3_Verification/multicore/PLATFORM_REPORT.md) 包含输入重装与权重失效约定、复现命令和布线结果。

## 两个簇，两个 DMA

[dual_dma](dual_dma/rtl/dual_dma_top.v) 放两个四核簇，每个簇由 [cluster_stream](dual_dma/rtl/cluster_stream.v) 接到一对 64 位 AXI-Stream，可以直接连一个 AXI DMA。核和簇内控制器用 `packed_weights` 的 indexed 版，没有改动。寄存器表和数据顺序写在两个文件的开头。[报告](../../../Part3_Verification/multicore/DUAL_DMA_REPORT.md)包含仿真、布线和上板结果，整机工程在 [Part4_FPGA/dual_dma](../../../Part4_FPGA/dual_dma/README.md)。

## 来源

来自 `alpha-scalable-multicore` @ `68d3ad6`；扩展 testbench 另来自 `multicore-testbench` @ `0dd7d0a`。两份来源均记录在 [provenance.json](provenance.json)。

- `hardware/rtl/scalable_core.v`：例化多个团队基线 core 的原始 wrapper，RTL 保持来源字节。
- `hardware/filelists/scalable_core.f`：独立多核编译清单。
- `hardware/tb/run_scalable.py`、`scalable_core_tb.v`：1–4 核编译和 2 核功能回归。
- `supplemental/hardware/tb/scalable_core_tb.v`、`scalable_vectors.py`：另一分支的扩展 tiled-layer TB 和向量工具。
- `supplemental/docs/`：扩展 TB 的原设计说明与既有结果记录。

统一入口（仓库根目录）：`python -B Part3_Verification/run_design.py --design multicore`。只检查来源与 filelist 时加 `--check-only`。运行不需要 `archive/Team_Repo`；新输出在 `Part2_RTL/work/designs/multicore/`。

扩展 TB 与基础 TB 同名，必须择一编译。扩展的 `scalable_vectors.py` 依赖本目录 `hardware/tb` 中的 `generate_vectors`、`prepare_trained_vectors`，其原分支没有完整 runner，也没有文档所述的 `--part4-golden` 参数。因此统一入口目前运行基础回归，未声称运行 supplemental 的完整 tiled-layer 回归。FPGA 流程使用扩展 TB 时由其适配脚本组合这些文件。

这里保留原 `scalable_core.v`，其历史板级组合环路修复由 FPGA 打包脚本在生成工程中应用；软件回归源码与上板修复后的版本应分别记录。`supplemental/docs/results/` 是导入的历史记录，不能作为本次集成后复跑的证据。

新增的 [1/2/4 核同负载性能基准](../../../Part3_Verification/multicore/README.md) 位于 Part3，使用与已有板级流程相同的修复后工作副本，不改动这里的来源 RTL。[性能报告](../../../Part3_Verification/multicore/PERFORMANCE_REPORT.md) 记录总周期、加速比、并行效率及单命令入口瓶颈，区别于历史功能测试和 PPA 结果。

## 每核自主控制扩展

新增的 [autonomous](autonomous/README.md) 保留原核心算术 RTL，在每个 8×8 核旁加入可综合的本地状态机；host 仍使用单一入口分配分块、写入数据、发出 START、读取最终结果和释放核心。START 后，各核独立完成权重装载、激活读取、执行、部分和写回与 SFU 累加/ReLU，减少对全局逐拍命令供给的依赖。此扩展面向当前 Cin=8、4×4 输出、3×3、padding=1 的固定卷积分块。

新入口为 [run_autonomous.py](../../../Part3_Verification/multicore/run_autonomous.py)，原 `run_perf.py` 和此目录的团队来源文件保持独立。[优化报告](../../../Part3_Verification/multicore/AUTONOMOUS_REPORT.md) 记录：32 输出通道的 1/2/4 核分别为 9,120 / 4,818 / 2,667 周期，64 通道为 18,240 / 9,636 / 5,334 周期；四核相对自主控制单核的周期加速为 3.4196×，并行效率 85.49%。

这是同频比较的 RTL 仿真结果。新控制器仅做单核 OOC 综合，未完成新版本布局布线或上板，历史多核 100 MHz 与 Quartus PPA 不适用于新版本。

## 融合调度扩展

[fused](fused/README.md) 只替换每核的本地时序器，wrapper 和计算核沿用 autonomous 版本：每个 tap 只发射会被读取的 16 个位置，读、推入、发射和写回重叠成一条流水，tap 之间不等阵列排空，SFU 每拍一次 PMEM 访问。每个分块的控制器时间由 2,150 拍降到 428 拍，阵列执行的 MAC 由 20,736 降到卷积本身需要的 9,216。

入口为 [run_fused.py](../../../Part3_Verification/multicore/run_fused.py)，[融合调度报告](../../../Part3_Verification/multicore/FUSED_REPORT.md) 记录：32 输出通道的 1/2/4 核为 2,232 / 1,374 / 945 周期，64 通道为 4,464 / 2,748 / 1,890 周期；相对原始直接命令单核为 4.08× / 6.63× / 9.64×，主机改用连续顺序后四核为 10.23×（32 通道）和 12.10×（64 通道）。

同样是同频比较的 RTL 周期。单核 OOC 综合通过，面积与 autonomous 时序器基本相同；2 核和 4 核综合时 Vivado 报告 wrapper 与计算核之间的一个组合环告警（LUTLP-1），autonomous 时序器同样存在，修复前多核配置不能进入布局布线。

## 广播输入与本地累加

[广播 wrapper](broadcast/rtl/autonomous_multicore.v) 支持 WRITE_ALL。新版本使用 [core.v](local_accum/rtl/core.v) 与 [tile_sequencer.v](local_accum/rtl/tile_sequencer.v) 成对替换原核心和融合时序器。每个 4×4 输出分块在 OFIFO 弹出时完成 9 个卷积核位置的累加，控制器忙碌时间由 428 拍降至 234 拍。主机按任务重装同一输入，权重按分块重装。

用 [配对基准](../../../Part3_Verification/multicore/run_local_accum.py) 选择正确的源文件组合。该版本在四核 10 ns 独立模块布线后通过内部时序，未发现 LUTLP-1。详见[实现代价与加速比](../../../Part3_Verification/multicore/LOCAL_ACCUM_REPORT.md)。
