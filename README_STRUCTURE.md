# 项目目录与依赖

项目名称：**Versatile and Scalable Systolic Array Accelerator**。

2026-12-04 按模型、硬件架构、验证和 FPGA 实现整合。课程 Part 编号继续保留，新增功能的源码已经进入对应功能目录。

## 模型与映射：Part1_Models

原 `Part1_VGGnet/` 已整体改名为 `Part1_Models/`，本地数据、checkpoint、notebook 和导出文件一起保留。

- `software/`、`configs/`：现有 VGG16、W4A4 QAT、训练、评估和目标层导出。
- `ECE284_Part1.ipynb`：VGG16 复现入口。
- `artifacts/`：训练记录、已导出向量和复验结果；历史 manifest 内容保留。
- `bert_tiny/`：BERT 模型、量化、训练与评估；`nlpmap/` 是整数映射、分块和指令调度。
- `bert_tiny/tb/`、`tests/`：映射专用的 RTL 播放器和测试，保留在同一模块便于完整复现。

BERT 的阵列 RTL 位于 `Part2_RTL/designs/team_baseline/hardware/rtl/`。NLP 属于模型工作负载，但映射调度不是神经网络层定义，故在 `nlpmap/` 中独立组织。

## 硬件：Part2_RTL

- `rtl/`：现有基线 A 的九个 Verilog 源文件；`filelists/core.f` 和 `corelet.f` 是编译入口。
- `designs/team_baseline/hardware/`：团队 32-bit psum 的 WS 基线 B，供 BERT 使用。
- `designs/output_stationary/hardware/`：OS 阵列、PE、IFIFO、core/corelet。
- `designs/multicore/hardware/`：多核 wrapper 及它依赖的完整 core。
- `designs/differential/hardware/`：差分帧所需 signed activation、SFU 和参考帧存储扩展。

每个新设计保留 `hardware/{rtl,tb,filelists}` 的自包含结构，另有必要小型输入和来源清单。这样可以按功能找到实际代码，并保留 runner 的相对路径约定。每次只使用一个设计的 filelist；不能递归收集全仓库 Verilog 文件一起编译。

## 验证：Part3_Verification

原 `Part3_TB/` 和 `Part4_Verification/` 已合并为一个目录，统一包含 testbench、Python golden、向量、验证运行器和提交打包工具。

- `Part3_Verification/run.py`：原基线 A 的课程模板与数值回归。
- `Part3_Verification/run_design.py`：新增硬件设计的统一运行入口。
- `Part3_Verification/make_submission.py`：按当前 filelist 生成课程提交包。
- `Part3_Verification/model/`、`scripts/`、`tests/`：独立整数 golden、向量转换和输入/结果检查。
- `Part3_Verification/vectors/course-template-best/`：原基线三图向量；`v2025`、`v2026` 是文件命名格式。

原主线：`VGG16 导出 → 独立 golden → Part3 testbench → Part2 基线 A → 结果检查`。

NLP：`BERT 整数矩阵调用 → nlpmap 分块/调度 → nlp_matmul_tb → 团队基线 B → 整数结果/闭环比较`。

## FPGA：Part4_FPGA

原 `Part5_FPGA/` 已整体改名为 `Part4_FPGA/`。当前主流程依次为 `Part1_Models → Part2_RTL → Part3_Verification → Part4_FPGA`；历史报告中的课程 Part5 编号保持原含义。

- `config/`、`scripts/`、`tests/`：原基线 A 的 Quartus corelet 流程。
- `results/`：原始 Quartus 归档结果。
- `team/`：团队 Quartus 与 AX7020 工程、板级控制器、约束、脚本和归档证据；计算核心引用 Part2 的独立设计。

综合、仿真和上板是三个不同检查范围。目录迁移与打包通过不构成新的 Fmax、功耗或实板测量。

## 扩展索引与交付材料

- `Part6_Alpha/Alpha1_PaddingSkip/`：padding skip 说明；执行在 Alpha2。
- `Part6_Alpha/Alpha2_PipelinedArray/`：已有流式 RTL 与回归，继续复用基线 A。
- `Part6_Alpha/Alpha3_AX7020_OnBoard/`：已有基线 A 板级自检。
- `Part6_Alpha/Alpha4–6`：课程编号入口，分别指向 Part2 的 OS、多核和 Part1 的 BERT。
- `Part8_Differential/`：课程新版 Part 2 的交叉索引，源码位于 Part2 的 differential 设计。
- `Part7_Presentation_Report/report_draft/`：PDF、DOCX、LaTeX；Word 是较早版本。
- `Part7_Presentation_Report/team_materials/`：团队新增报告与最新海报表格；同名但内容不同的个人报告另行保留。
- `docs/integration/`：本次整合、来源与验证范围。
- `Team_Repo/`：原始团队快照，用于归档、对照和历史证据，原 manifest 不变。

## 文件保留边界

`rtl/`、`software/`、`scripts/`、`filelists/`、配置和约束属于工程输入。`vectors/` 是必要测试数据；`results/`、`evidence/`、`provenance/` 保存实验依据，不能作为缓存整体清除。

`work/`、`.Xil/`、`xsim.dir/`、波形、`.vvp` 和 Python 缓存可重新生成。完整数据集和 checkpoint 留在本地并由 `.gitignore` 排除。

`284final project往年资料/`、`ece284fa25-main/` 和 `Part2_RTL/rtl.zip` 是本地历史参考，不是当前运行入口。历史报告中的旧目录名、绝对路径和 hash 保留当时含义；活动脚本负责解析改名后的模型位置。
