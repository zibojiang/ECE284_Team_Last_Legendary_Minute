# Part5 报告目录与全项目文件检查 · 2026-12-04

`Part7_Presentation_Report` 已整体改名为 `Part5_Presentation_Report`，顶层编号目录现在依次是模型、RTL、验证、FPGA、报告五部分。相关活动文档和导航链接已更新；没有 Python、Tcl 或 filelist 运行入口依赖原报告目录。修改直接位于个人仓库 `main`，没有提交或推送。

代码、来源、文件清单和报告容器检查通过，发现一个本地资源问题：CIFAR 下载压缩包已截断，但已解压数据完整且项目不读取该压缩包。[检查汇总](evidence/project-audit/summary.json)分别记录通过项和保留问题。

## 报告迁移

迁移前后 11 个文件全部存在。除两份 README 的导航与说明外，9 份报告、TeX、图片和团队材料逐一 SHA256 相同；PDF、DOCX、ZIP 正文没有修改。来源导入清单中的旧目的路径保留导入时的含义，[改名记录](evidence/project-audit/report-rename.json)给出当前路径。

- [Part1_Models](../../Part1_Models/README.md)：VGG16、BERT-tiny、训练与整数映射。
- [Part2_RTL](../../Part2_RTL/README.md)：基线、流水线、OS、多核与差分设计。
- [Part3_Verification](../../Part3_Verification/README.md)：golden、向量、TB、回归与提交包。
- [Part4_FPGA](../../Part4_FPGA/README.md)：Quartus、AX7020、团队综合/板级工程。
- [Part5_Presentation_Report](../../Part5_Presentation_Report/README.md)：报告草稿、Overleaf 源码及团队材料。

## 文件组织与 Git 边界

清点时共有 27,334 个物理文件，约 1.08 GB，不含 `.git` 和清点程序自身的输出；其中 7,440 个文件在当前 Git 可见范围，约 107 MB，19,894 个被忽略。数量是该次扫描快照，后续日志与检查记录会增加文件。

- 未发现生成缓存进入 Git 可见范围；59 个临时/备份文件均被忽略，包括 Word 锁文件。
- 数据集、checkpoint、仿真数据库、波形和本地参考资料保持在忽略范围。
- 发现的精确重复文件属于独立架构依赖、原始来源归档、测试向量或历史证据；未据此自动删除文件。
- 根目录个人进度报告和团队同名报告内容不同，继续分别保存。

[文件组织结论](evidence/project-audit/inventory/findings.json)与[清点摘要](evidence/project-audit/inventory/summary.json)已归档。完整逐文件清单、重复组明细留在被 Git 忽略的 `docs/integration/work/project-audit-20261204/inventory/`。

## 源码与可执行入口

[入口检查](evidence/project-audit/runtime/summary.json)通过：117 个活动 Python 文件可解析，14 份 filelist 的 146 项源码引用存在，39 条轻量检查命令退出正常。单元测试共 62 项，覆盖 Part1 软件、Part3 golden/输入校验、Part2 来源以及 Part4 打包与报告逻辑。

四个团队设计共 757 份来源文件、BERT 65 份集成文件与 11 个 RTL、团队 FPGA 604 份来源/集成文件核验通过。团队归档的 2,146 个固定快照文件通过 manifest 验证；Part3 原冻结向量/证据 309 个文件与此前记录一致。[来源与既有仿真核对](evidence/project-audit/provenance/source-and-evidence-audit.json)保留具体范围。

前轮 Alpha2 完整 70 例以及 AX7020 XSim/Icarus 共 28 次自检对应的当前 RTL/TB hash 全部匹配，因此本轮没有重复运行这些仿真。没有训练模型、重新测准确率、进行 FPGA 综合或操作实板。

## 修正的来源说明问题

检查整个多核导入来源集合时发现，一份补充设计说明在前轮修改了链接，而 FPGA 来源解析器只接受原始 Git blob 或明确记录的 Python 适配。这份 Markdown 已从归档恢复原字节，移除其文档适配 hash，并保留外层 README 的当前入口说明；未放宽 RTL 或其他来源校验规则。

常规多核打包选择的路径不包含该文档，原常规打包并未被它阻断；修复后完整导入来源集合也满足身份约束。实际重验 `--cores 2` 预检、Quartus 包生成和 AX7020 supplemental staging 均通过；新包 17 个文件与 manifest hash 相符。[修正记录](evidence/project-audit/runtime/source-identity-repair.json)说明前后身份与范围。

## 发现的本地压缩包问题

`Part1_Models/data/cifar-10-python.tar.gz` 为 33,325,056 字节，读取时出现 gzip 提前结束，无法完整解压。该文件已被 Git 忽略，本次没有删除、替换或下载文件。

已解压目录中的 5 个训练 batch、1 个测试 batch 和元数据共 7 个文件，MD5 全部匹配本机 torchvision 的 CIFAR10 声明。`CIFAR10(download=False)` 能加载 50,000/10,000 条训练/测试样本；项目实际 `make_datasets` 入口得到 45,000/5,000/10,000 条训练/验证/测试数据。拦截文件打开和下载方法后确认，项目仅读取已解压文件，打开 tar 和调用下载均为 0 次。

因此该损坏压缩包不能用于重新解压，但不影响当前训练/评估的数据读取；这不等于本轮重新训练或验证模型精度。[解压数据核验](evidence/project-audit/inventory/cifar-extracted-check.json)保存实际 MD5、加载结果和调用路径。

## 报告与文档

5 个 DOCX 的 ZIP CRC 和必需成员有效，2 个 PDF 可由 Poppler 打开（报告 4 页、海报 1 页），Overleaf ZIP 的 CRC 有效，4 个成员与展开源码逐字节一致。Word 草稿版本早于 PDF/LaTeX，现有说明已明确区别；本轮没有修改或评审报告正文。

活动指南的本地链接完成检查，具体数量见[文档链接结果](evidence/project-audit/provenance/document-link-audit.json)。冻结快照、原始海报表格和早期迁移记录仍含原布局的相对链接或已退役路径，作为历史材料单列，不冒充当前入口。海报原始表格的五个链接已在[材料 README](../../Part5_Presentation_Report/team_materials/README.md)提供当前入口；PROJECT_STATUS 中旧运行命令明确标为历史记录。
