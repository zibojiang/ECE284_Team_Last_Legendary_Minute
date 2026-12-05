# Part7 · 报告与答辩材料

2026-12-04：新增 [team_materials](team_materials/README.md)，包含团队最新版进度报告和海报表格说明。团队进度报告与根目录同名个人报告内容不同，分别保存；相同海报 PDF 未重复复制。功能目录入口见 [目录说明](../README_STRUCTURE.md)。

报告材料位于 [report_draft](report_draft/)：
[PDF 草稿](report_draft/ECE284_Final_Report_draft.pdf)、
[Word 草稿](report_draft/ECE284_Final_Report_draft.docx)、
[Overleaf 源码](report_draft/overleaf/main.tex)。这些仍是草稿，最终提交前需要统一源码版本、数字和教师要求。

2026-12-03 更新：[Overleaf 源码](report_draft/overleaf/main.tex)、[压缩包](report_draft/ECE284_Final_Report_overleaf.zip)和 PDF 草稿已按新版课程说明改写，结构为 Part 1 的 Step 1–6、Part 2 差分处理和六个 +alpha，原有的待补内容都已填上。新的 PDF 共 4 页，课程上限是 5 页。

这份 PDF 是在本机用 Tectonic 0.17.0 编译的，没有错误、溢出或未定义引用。Tectonic 的引擎是 XeTeX，不是 Overleaf 的 pdfLaTeX；源码里显式写了 OT1 字体编码，所以两边用的是同一套 Times 字体，但换行和分页仍可能有细微差别，提交前请在 Overleaf 上再编译一次确认。Word 草稿仍是 2026-11-04 的版本，不含这些更新。

报告以本项目的实现为基础，文中称为 design A。Part 2 差分处理和 Alpha 4–6 是团队在团队基线上完成的，文中称为 design B，并在表格里用 B 标注；它们的频率和功耗与 B 的基线比较。

当前工程叙述使用 `core → corelet → L0 / 8×8 WS array / OFIFO / SFU`，
SRAM 位于 `core` 中、`corelet` 外；Part5 只实现 corelet。旧命令接口已退役。

报告和答辩的证据入口：

- 软件准确率、W4A4 和整数恢复：[Part1](../Part1_Models/README.md)。准确率来自完整测试集，三图 RTL 检查用于目标层数值一致性。
- 当前 RTL 与三图双模拟器验证：[Part2 最新结果指针](../Part2_RTL/results/latest.json)。同时展示有意损坏输入会失败，避免只展示正常样本。
- 流水化与 padding-skip：[本次 Alpha2 70 例回归](../Part6_Alpha/Alpha2_PipelinedArray/results/verify-20261108T071620Z-0985c6/summary.md)。统一采用阶段 1–7 的 8256 → 921 → 653 cycles；包含检查和读回的 TB 总周期是另一口径。
- FPGA 面积、频率、功耗：[Part5 归档实现](../Part4_FPGA/README.md)。名称清理后尚未重跑 Quartus；50 MHz、20% 输入翻转率的 vectorless 功耗，与 slow-corner Fmax 分别标明条件。
- 实板演示：[Alpha3](../Part6_Alpha/Alpha3_AX7020_OnBoard/README.md)。其归档实板结果对应基线设计，不能称为 Alpha2 流水化设计的实板测量。
- 团队新增的工作：课程 Part 2 差分处理见 [Part8](../Part8_Differential/README.md)，output-stationary、多核和 BERT-tiny 映射见 [Alpha4](../Part6_Alpha/Alpha4_OutputStationary/README.md)、[Alpha5](../Part6_Alpha/Alpha5_ScalableMulticore/README.md)、[Alpha6](../Part6_Alpha/Alpha6_BertTiny_NLP/README.md)，源码与证据在 [Team_Repo](../Team_Repo/README.md)。这几项建立在团队基线 RTL 上，对比基准是团队基线的 67.91 MHz / 184.76 mW，不是上面 Part5 的数字；报告里引用时要写明。

最终讲解应回答：瓶颈在哪里、改了什么、为何仍然正确、周期收益来自哪里，以及面积/频率/功耗代价是什么。图表中的每个数字都要能回到对应的源码快照和原始报告。
