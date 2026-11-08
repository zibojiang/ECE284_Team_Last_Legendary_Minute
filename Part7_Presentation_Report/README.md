# Part7 · 报告与答辩材料

报告材料位于 [report_draft](report_draft/)：
[PDF 草稿](report_draft/ECE284_Final_Report_draft.pdf)、
[Word 草稿](report_draft/ECE284_Final_Report_draft.docx)、
[Overleaf 源码](report_draft/overleaf/main.tex)。这些仍是草稿，最终提交前需要统一源码版本、数字和教师要求。

当前工程叙述使用 `core → corelet → L0 / 8×8 WS array / OFIFO / SFU`，
SRAM 位于 `core` 中、`corelet` 外；Part5 只实现 corelet。旧命令接口已退役。

报告和答辩的证据入口：

- 软件准确率、W4A4 和整数恢复：[Part1](../Part1_VGGnet/README.md)。准确率来自完整测试集，三图 RTL 检查用于目标层数值一致性。
- 当前 RTL 与三图双模拟器验证：[Part2 最新结果指针](../Part2_RTL/results/latest.json)。同时展示有意损坏输入会失败，避免只展示正常样本。
- 流水化与 padding-skip：[本次 Alpha2 70 例回归](../Part6_Alpha/Alpha2_PipelinedArray/results/verify-20261108T071620Z-0985c6/summary.md)。统一采用阶段 1–7 的 8256 → 921 → 653 cycles；包含检查和读回的 TB 总周期是另一口径。
- FPGA 面积、频率、功耗：[Part5 归档实现](../Part5_FPGA/README.md)。名称清理后尚未重跑 Quartus；50 MHz、20% 输入翻转率的 vectorless 功耗，与 slow-corner Fmax 分别标明条件。
- 实板演示：[Alpha3](../Part6_Alpha/Alpha3_AX7020_OnBoard/README.md)。其归档实板结果对应基线设计，不能称为 Alpha2 流水化设计的实板测量。

最终讲解应回答：瓶颈在哪里、改了什么、为何仍然正确、周期收益来自哪里，以及面积/频率/功耗代价是什么。图表中的每个数字都要能回到对应的源码快照和原始报告。
