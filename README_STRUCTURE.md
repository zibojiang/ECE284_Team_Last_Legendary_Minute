# 项目目录与依赖

项目名称：**Versatile and Scalable Systolic Array Accelerator**。

2026-12-04 按模型、硬件架构、验证和 FPGA 实现整合。原 Alpha2、Alpha3 已进入 Part2–4；课程 Part6、Part8 的说明归入 docs，团队快照归入 archive。

## 模型与映射：Part1_Models

原 `Part1_VGGnet/` 已整体改名为 `Part1_Models/`，本地数据、checkpoint、notebook 和导出文件一起保留。

- `software/`、`configs/`：现有 VGG16、W4A4 QAT、训练、评估和目标层导出。
- `ECE284_Part1.ipynb`：VGG16 复现入口。
- `artifacts/`：训练记录、已导出向量和复验结果；历史 manifest 内容保留。
- `bert_tiny/`：BERT 模型、量化、训练与评估；`nlpmap/` 是整数映射、分块和指令调度。
- `bert_tiny/tb/`、`tests/`：映射专用的 RTL 播放器和测试，保留在同一模块便于完整复现。

BERT 的阵列 RTL 位于 `Part2_RTL/designs/team_baseline/hardware/rtl/`。NLP 属于模型工作负载，但映射调度不是神经网络层定义，故在 `nlpmap/` 中独立组织。

## 硬件：Part2_RTL

- `designs/pipelined/rtl/`、`filelists/`：**单核基准**，每拍送入一个新向量的流水线版，原 Alpha2。这里放它自己的阵列、OFIFO 和 corelet，其余六个文件取自 `rtl/`。
- `rtl/`：没有流水的初版 A，九个 Verilog 源文件；`filelists/core.f` 和 `corelet.f` 是编译入口。不再作为对比基准。
- `designs/team_baseline/hardware/`：团队 32-bit psum 的 WS 基线 B，供 BERT 使用。
- `designs/output_stationary/hardware/`：OS 阵列、PE、IFIFO、core/corelet。
- `designs/multicore/hardware/`：多核 wrapper 及它依赖的完整 core。
- [`designs/multicore/autonomous/`](Part2_RTL/designs/multicore/autonomous/README.md)：新增的每核 RTL 控制器与单 host 事务入口；START 后各核独立执行固定卷积分块，复用原 core 算术逻辑。
- [`designs/multicore/fused/`](Part2_RTL/designs/multicore/fused/README.md)：融合调度的每核时序器，替换 autonomous 的时序器文件；wrapper、主机协议和计算核不变。
- [`designs/multicore/dual_dma/`](Part2_RTL/designs/multicore/dual_dma/rtl/)：两个四核簇，各接一对 64 位 AXI-Stream，加一组 AXI4-Lite 寄存器；核和簇内控制器沿用 `packed_weights`。
- `designs/differential/hardware/`：差分帧所需 signed activation、SFU 和参考帧存储扩展。

四个团队设计保留 `hardware/{rtl,tb,filelists}` 的自包含结构，另有必要小型输入和来源清单。原 Alpha2 的硬件、验证和综合入口分别放在 Part2、Part3、Part4 的 pipelined 目录。每次只使用一个设计的 filelist；不能递归收集全仓库 Verilog 文件一起编译。

## 验证：Part3_Verification

原 `Part3_TB/` 和 `Part4_Verification/` 已合并为一个目录，统一包含 testbench、Python golden、向量、验证运行器和提交打包工具。

- `Part3_Verification/run.py`：初版 A 的课程模板与数值回归。
- `Part3_Verification/run_design.py`：新增硬件设计的统一运行入口。
- `Part3_Verification/make_submission.py`：把初版 A 打包成课程提交的格式。本项目不需要提交，目前不用。
- `Part3_Verification/model/`、`scripts/`、`tests/`：独立整数 golden、向量转换和输入/结果检查。
- `Part3_Verification/vectors/course-template-psum32/`：初版 A 和流水线版共用的三图向量（32-bit psum）；`course-template-best/` 是 16-bit 存档，不再使用，见 [16 位存档](docs/PSUM16_ARCHIVE.md)。`v2025`、`v2026` 是文件命名格式。
- `Part3_Verification/pipelined/`：单核基准（原 Alpha2）的 TB、70 例回归、周期分析与仿真归档，包含 Alpha1 padding-skip 模式。
- `Part3_Verification/multicore/`：同负载 1/2/4 核性能基准、独立整数参考、阶段计数、扩展性图表和瓶颈分析。以流水线单核为基准的对比见[加速比报告](Part3_Verification/multicore/SPEEDUP_REPORT.md)，入口是 `run_speedup.py`。
- [`Part3_Verification/dataflow/`](Part3_Verification/dataflow/README.md)：单个 8×8 阵列的 WS、OS in-place、OS tap-wise 公平基准；统一精度、有效计算量及包含加载/读回的计时范围，保存阶段瓶颈与正确性证据。
- [`Part3_Verification/multicore/run_autonomous.py`](Part3_Verification/multicore/run_autonomous.py)：每核自主控制版本的同负载对比入口；原 `run_perf.py` 继续作为逐拍命令供给基准。[优化报告](Part3_Verification/multicore/AUTONOMOUS_REPORT.md) 分别列出新旧架构的周期和加速比。
- [`Part3_Verification/multicore/run_fused.py`](Part3_Verification/multicore/run_fused.py)：融合调度的同负载对比入口，使用参数化测试平台 `tb/fused_perf_tb.v`，可选新旧时序器和两种主机顺序；配套的故障注入、综合和图表脚本在同一目录。[融合调度报告](Part3_Verification/multicore/FUSED_REPORT.md) 记录周期、瓶颈和综合结果。

- [`Part3_Verification/multicore/run_dual_dma.py`](Part3_Verification/multicore/run_dual_dma.py)：8 核接 2 个 DMA 的流接口仿真，对照是 1 个 DMA 带 8 个核。[报告](Part3_Verification/multicore/DUAL_DMA_REPORT.md)还包含布线和上板结果。

单核主线：`VGG16 导出 → 独立 golden → Part3 testbench → Part2 单核 RTL → 结果检查`。

NLP：`BERT 整数矩阵调用 → nlpmap 分块/调度 → nlp_matmul_tb → 团队基线 B → 整数结果/闭环比较`。

## FPGA：Part4_FPGA

原 `Part5_FPGA/` 已整体改名为 `Part4_FPGA/`。当前主流程依次为 `Part1_Models → Part2_RTL → Part3_Verification → Part4_FPGA`；历史报告中的课程 Part5 编号保持原含义。

- `config/`、`scripts/`、`tests/`：初版 A 的 Quartus corelet 流程，约束和脚本由流水线版复用。
- `results/`：原始 Quartus 归档结果。
- `pipelined/`：单核基准（原 Alpha2）的 Quartus 打包器和综合归档，计算 RTL 来自 Part2。
- `ax7020/`：原 Alpha3 的板级 RTL、约束、ROM 生成、仿真、构建和硬件操作工具及证据。上板的是初版 A。
- [`dual_dma/`](Part4_FPGA/dual_dma/README.md)：8 核 + 2 个 AXI DMA 的完整 Zynq 系统，含 Vivado 脚本、裸机测试程序、JTAG 工具和证据，已在 AX7020 上以 100 MHz 运行。
- `team/`：团队 Quartus 与 AX7020 工程、板级控制器、约束、脚本和归档证据；计算核心引用 Part2 的独立设计。

综合、仿真和上板是三个不同检查范围。目录迁移与打包通过不构成新的 Fmax、功耗或实板测量。

新增 autonomous 版本的证据范围是 RTL 周期比较及单核 OOC 综合，尚无布局布线、上板或新 Fmax 结果；不能套用历史原始多核版本的 100 MHz 上板结果或 Quartus 频率。fused 版本的证据范围相同；另外，2 核和 4 核的 OOC 综合发现 autonomous wrapper 与计算核之间的一个组合环告警（LUTLP-1，两种时序器都有），修复前多核配置不能进入布局布线。

## 报告与展示：Part5_Presentation_Report

原 `Part7_Presentation_Report/` 整体改名为 `Part5_Presentation_Report/`，项目主目录现按 `Part1_Models → Part2_RTL → Part3_Verification → Part4_FPGA → Part5_Presentation_Report` 排列。

- `report_draft/`：PDF、DOCX、LaTeX 与 Overleaf ZIP；Word 是较早版本，PDF 与 LaTeX 属于后续版本。
- `team_materials/`：团队新增报告与最新海报表格；同名但内容不同的个人报告另行保留。

本轮改名保留报告正文和二进制内容。全项目文件检查见 [检查记录](docs/integration/PROJECT_FILE_AUDIT.md)。

## 课程索引与归档

- `docs/EARLIER_DESIGNS.md`、`docs/PSUM16_ARCHIVE.md`：早期设计、团队设计和 16 位部分和的结果存档，不再作为对比基准。
- `docs/part6/alpha1/`：padding skip 说明；执行在 Alpha2。
- `docs/part6/alpha2/`、`alpha3/`：流式阵列和板级自检的设计说明与历史报告，实际工程在上述 Part2–4。
- `docs/part6/alpha4/`、`alpha5/`、`alpha6/`：课程编号入口，分别指向 Part2 的 OS、多核和 Part1 的 BERT。
- `docs/part8/`：课程新版 Part 2 的交叉索引，源码位于 Part2 的 differential 设计。
- `docs/integration/`：本次整合、来源与验证范围。
- `archive/Team_Repo/`：原始团队快照，用于归档、对照和历史证据，原 manifest 不变。

## 文件保留边界

`rtl/`、`software/`、`scripts/`、`filelists/`、配置和约束属于工程输入。`vectors/` 是必要测试数据；`results/`、`evidence/`、`provenance/` 保存实验依据，不能作为缓存整体清除。

`work/`、`.Xil/`、`xsim.dir/`、波形、`.vvp` 和 Python 缓存可重新生成。完整数据集和 checkpoint 留在本地并由 `.gitignore` 排除。

`284final project往年资料/`、`ece284fa25-main/` 和 `Part2_RTL/rtl.zip` 是本地历史参考，不是当前运行入口。历史报告中的旧目录名、绝对路径和 hash 保留当时含义；活动脚本负责解析改名后的模型位置。
