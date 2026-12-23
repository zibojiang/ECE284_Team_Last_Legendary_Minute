# Part5 · 报告与答辩材料

本目录由 `Part7_Presentation_Report` 整体改名，当前项目按 Part1 模型、Part2 RTL、Part3 验证、Part4 FPGA、Part5 报告排列。改名时原报告源文件和 PDF/DOCX/ZIP 的内容没有改动；目录调整与全项目文件检查见 [检查记录](../docs/integration/PROJECT_FILE_AUDIT.md)。

2026-12-04：新增 [team_materials](team_materials/README.md)，包含团队最新版进度报告和海报表格说明。团队进度报告与根目录同名个人报告内容不同，分别保存；相同海报 PDF 未重复复制。功能目录入口见 [目录说明](../README_STRUCTURE.md)。

报告材料位于 [report_draft](report_draft/)：
[PDF 草稿](report_draft/ECE284_Final_Report_draft.pdf)、
[Word 草稿](report_draft/ECE284_Final_Report_draft.docx)、
[Overleaf 源码](report_draft/overleaf/main.tex)。这些仍是草稿，最终提交前需要统一源码版本、数字和教师要求。

2026-12-03 更新：[Overleaf 源码](report_draft/overleaf/main.tex)、[压缩包](report_draft/ECE284_Final_Report_overleaf.zip)和 PDF 草稿已按新版课程说明改写，结构为 Part 1 的 Step 1–6、Part 2 差分处理和六个 +alpha，原有的待补内容都已填上。

2026-12-22 更新：design A 的数字全部换成 32 位部分和的结果，图 1 里 psum SRAM 的规格同步修改。单核基准改为 Alpha 2 的流水线版。Alpha 5 增加了每核独立控制的版本，表 6 以跳过补零的 Alpha 2 为 1×：四核 5.35 倍，八核 8.79 倍，文中写明这是同频仿真周期，还没有上板。团队完成的章节没有改动。

Step 2–5 写的仍是 design A，也就是没有流水的初版。Alpha 2 的成绩是相对它从 8,256 拍降到 921 拍，去掉它这一项就没有对比对象，所以保留。

PDF 现在共 5 页，正好是课程上限，再加内容就要先删减。它用 pdfLaTeX（TeX Live 2023）编译，没有溢出或未定义引用；提交前请在 Overleaf 上再编译一次，确认分页一致。Word 草稿仍是 2026-11-04 的版本，不含这两次更新。

报告以本项目的实现为基础，文中称为 design A。Part 2 差分处理和 Alpha 4–6 是团队在团队基线上完成的，文中称为 design B，并在表格里用 B 标注；它们的频率和功耗与 B 的基线比较；只有表 6 的周期以 Alpha 2 为准。

当前工程叙述使用 `core → corelet → L0 / 8×8 WS array / OFIFO / SFU`，
SRAM 位于 `core` 中、`corelet` 外；当前 Part4_FPGA 的综合只实现 corelet。旧命令接口已退役。

报告和答辩的证据入口：

- 软件准确率、W4A4 和整数恢复：[Part1](../Part1_Models/README.md)。准确率来自完整测试集，三图 RTL 检查用于目标层数值一致性。
- 当前 RTL 与三图双模拟器验证：[Part2 最新结果指针](../Part2_RTL/results/latest.json)。同时展示有意损坏输入会失败，避免只展示正常样本。
- 流水化与 padding-skip：[70 例回归](../Part3_Verification/pipelined/results/verify-20261222T060604Z-993fa9/summary.md)。统一采用阶段 1–7：初版 A 为 8256 cycles，流水线版 921，跳过补零 653；包含检查和读回的 TB 总周期是另一口径。
- 坏输入与 RTL 变异测试：[Icarus 10.2 上的 47 次仿真](../Part3_Verification/evidence/fault-tests-32b-icarus102/summary.json)，全部符合预期。
- 多核加速比：[以流水线单核为基准的对比](../Part3_Verification/multicore/SPEEDUP_REPORT.md)。
- FPGA 面积、频率、功耗：流水线版见 [Part4](../Part4_FPGA/README.md)，初版 A 见[存档](../docs/EARLIER_DESIGNS.md)，两者都在 2026-12-22 用 32 位源码在 Quartus 上重跑过；50 MHz、20% 输入翻转率的 vectorless 功耗，与 slow-corner Fmax 分别标明条件。
- 实板演示：[Alpha3](../docs/part6/alpha3/README.md)。其归档实板结果对应初版 A，不能称为流水线版的实板测量。
- 团队新增的工作：课程 Part 2 差分处理见 [差分说明](../docs/part8/README.md)，output-stationary、多核和 BERT-tiny 映射见 [Alpha4](../docs/part6/alpha4/README.md)、[Alpha5](../docs/part6/alpha5/README.md)、[Alpha6](../docs/part6/alpha6/README.md)，原始源码与证据在 [团队归档](../archive/Team_Repo/README.md)。这几项建立在团队基线 RTL 上，对比基准是团队基线的 67.91 MHz / 184.76 mW，与本项目的单核基准分开引用。

最终讲解应回答：瓶颈在哪里、改了什么、为何仍然正确、周期收益来自哪里，以及面积/频率/功耗代价是什么。图表中的每个数字都要能回到对应的源码快照和原始报告。
