# 团队工程目录与依赖

当前主线使用课程 inst[33:0] 接口。Part2 是基础 RTL 的唯一维护位置；其他 Part 通过明确的 filelist 引用复用模块。旧命令接口及其专用测试、清单已退役。

```text
Part1_VGGnet/                       模型、训练、评估、导出与复现 notebook
Part2_RTL/
  rtl/                             当前基线九个 Verilog 源文件
    core.v                         corelet + xmem / pmem SRAM
    corelet.v                      计算核心，Part5 顶层
    l0.v / ws_array.v / ws_pe.v     数据暂存与 64-PE 阵列
    ofifo.v / sfu.v                输出缓存、累加与 ReLU
    sram.v / sram_32b_w2048.v       SRAM 适配与课程原始模型
  filelists/core.f / corelet.f     完整核心 / SRAM-free 核心清单
  tb/                              SRAM 等独立硬件检查
  tests/                           来源校验与输入检查
  provenance/                      Fall 2026 WK7 来源与固定 hash
  run_checks.py                    当前接口的汇总验证入口
  results/                         每次运行的证据与来源记录
Part3_TB/
  core_tb.v                        课程模板七阶段主 testbench
  tb/tb_course_numeric.sv          当前 RTL 的数值边界检查
  filelists/course_numeric.f       数值检查清单
  run.py                           默认模板回归；--numeric 数值回归
  make_submission.py               生成并验证 hardware/{verilog,datafiles,sim}
  sim_tools.py                     工具发现、进程控制、日志
Part4_Verification/
  scripts/gen_template_vectors.py  Part1 导出 → 独立 golden 与模板格式
  scripts/run_template_tb.py       当前模板的正向 / 负向回归
  scripts/verify_course_numeric.py 数值 trace 检查与错误注入
  model/                          独立整数参考工具
  tests/                          支撑工具的单元测试
  vectors/course-template-best/   当前三图、两种命名的输入
  evidence/                       向量→RTL与提交目录证据
Part5_FPGA/
  config/                         Quartus Tcl、SDC、补充 STA
  scripts/                        自动打包与报告提取
  tests/                          端口推导、配置与打包检查
  results/                        Quartus 归档报告
Part6_Alpha/
  Alpha1_PaddingSkip/              零贡献跳过原理；执行入口在 Alpha2
  Alpha2_PipelinedArray/           流式 RTL、TB、profiler、回归、Quartus
  Alpha3_AX7020_OnBoard/           板级 sequencer、自检与实板证据
Part7_Presentation_Report/
  report_draft/                   DOCX / PDF / Overleaf 草稿，待最终对齐
docs/                            需求、来源、设计与历史记录
```

## GitHub 与本地文件边界

GitHub 保存可重建工程需要的源码、filelist、Tcl/SDC/XDC、测试、文档，以及以下输入和证据：

- Part4 的三图模板向量及其 manifest；无需下载 CIFAR 或加载模型即可进行当前 RTL 回归。
- Part1 已有的小型整数导出、评估记录和来源标识；重新训练/评估所需 checkpoint 与完整数据集单独准备。
- Part2 的 HW7 原始源码和 provenance；当前运行不依赖仓库外的课程 checkout。
- 各 Part 的 results/、evidence/ 和 docs/verify/ 中选定的报告、日志、hash 清单、审计脚本与必要源码快照。
- 根目录 ECE 284 Final Project Requirements.docx，以及 Part7 report_draft/ 的 DOCX、PDF、Overleaf 源码与草稿包。草稿不是最终验收结论，使用其中数字前需核对相应版本的证据。

本地保留但由 .gitignore 排除的内容：

- 284final project往年资料/、ece284fa25-main/：本地课程与往年参考资料，当前 Part1–6 入口不读取它们。
- Part1_VGGnet/data/ 和 artifacts/runs/ 下的 .pt 权重，以及 external/data/、external/models/：大体积外部资源，按 Part1 README 的身份与 hash 单独准备。
- 各 Part 的 work/、docs/verify/**/work/、xsim.dir/、.Xil/、波形和编译出的 .vvp：可重新生成的仿真/EDA 产物。
- 根目录 xvlog 等临时输出、Python 缓存、Word 的 ~$ 锁文件与 ~WRL 临时文件。
- Part2_RTL/rtl.zip：旧命令接口的本地快照。当前提交包必须通过 make_submission.py 从现有 filelist 生成。

这些忽略规则不会删除或移动本地文件，也不会隐藏 vectors/ 或 evidence/ 下的文本日志。归档 source_snapshot、旧模块名和 hash 保持原样，用于解释历史结果。

docs/verify/ 中的历史脚本保留当时的接口和路径；例如 2026-11-05/run_part2_direct.py 引用了本地参考目录与已退役命令接口，不是 clone 后的默认执行入口。当前复现从根 README、Part2_RTL/run_checks.py、Part3_TB/run.py 和各 Alpha README 进入。

ieng6 clone 后可使用仓库中的 RTL、向量和配置重新编译；Python、Icarus/XSim、Quartus 等工具需由目标机器提供。训练/模型准确率复验还需另行准备数据与 checkpoint，不能由向量仿真替代。

基线流程：Part1 → Part4 独立整数向量 → Part3 testbench → Part2 core；Part5 单独实现 corelet。Alpha2 使用相同接口和 golden 比较吞吐量，+skip=2 同时检查 padding-skip。Alpha3 实板自检复用基线，属于不同器件和实现边界的证据。

软件准确率、仿真一致性、布局布线频率、vectorless 功耗和实板观察分别引用原始报告。当前源码尚待重新生成 Quartus 结果；[本轮 AX7020 GUI 证据](Part6_Alpha/Alpha3_AX7020_OnBoard/evidence/gui-20261108-base50/summary.md)仅覆盖其中明确列出的两组实板观察。最终报告需明确版本、统计窗口与测量条件。

入口见 [README](README.md) 和各 Part README；[PROJECT_STATUS](PROJECT_STATUS.md)、[迁移记录](docs/MIGRATION_2026.md)保留历史上下文。
