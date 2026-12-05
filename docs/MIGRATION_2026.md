# 2026 团队工程迁移与复验记录

> 2026-10-31现状：Part1已替换为队友的达标实现，直接位于[Part1_VGGnet](../Part1_Models/README.md)。旧Part1及其专用恢复测试已移到仓库外，详见[Part1复现入口](../Part1_Models/ECE284_Part1.ipynb)。以下2026-10-14来源、路径、hash和命令作为历史保留，不是当前Part1入口。

日期：2026-10-14，America/Los_Angeles。UTC 运行目录名已跨至 20261015，本地仍为 10 月 14 日。本轮执行目录重整、选择性接入、路径适配及有限真实复验；不重新长训练、不启动正式 FPGA 实现、不新增 Alpha 算法。课程完成度以 [要求矩阵](REQUIREMENTS_MATRIX.md) 和 [PROJECT_STATUS](../PROJECT_STATUS.md) 为准。

## 起点、授权和文件保护

实际 Git 根是 `F:\projects\zynq_research\ECE284_Team_Last_Legendary_Minute`（C）。起始分支 `docs/team-workflow`，HEAD `b0ad8623d31ba41dabe339c991ec94cd1717bce6`，工作区 clean；检查后创建本地 `chore/align-2026-project`，HEAD 保持相同。origin 为 `https://github.com/zibojiang/ECE284_Team_Last_Legendary_Minute.git`。没有切回 main、stash/reset/clean、暂存、commit、push、合并或改变 remote；本地检查不声称已 fetch 最新远端。

个人工程 B `F:\projects\zynq_research\2D_Systolic_Array` 和课程资料 A `F:\projects\zynq_research\ECE 284\Final Project` 本轮只读。个人代码、数据、checkpoint、日志、AX7020、ISA 与原验证入口未移动或改写。C 中未发现旧 Part 内真实代码、报告、队友修复或大型数据冲突；只有已经确认的占位文件被清理。

旧占位在删除前已逐文件备份到团队目录外：`F:\projects\zynq_research\ece284_migration_backups\team-2026-20261014T235725Z`。源与备份逐 SHA256 核对，备份包含原 README、README_STRUCTURE 和 LICENSE 及 inventory。仅按清单删除旧 README/.gitkeep，随后删除空目录，没有删除未知数据。详细记录见 [initial-inventory.json](migration/initial-inventory.json)。LICENSE 原 SHA256 为 `7995aaf4097fd0aef8c9b8ba84152c211dd2788514725322c9302742df869269`，本轮保持原文件。

## 旧骨架清理与职责归属

七个旧根目录合计 **20 个占位文件：7 README +13 .gitkeep**。以下是内容审计后的职责对应，不是把旧编号直接改名。没有把空 SIMD/重配置骨架认作 Alpha 实现。

| 旧路径 | 实际内容 | 处理及新职责 |
| --- | --- | --- |
| `Part1_Vanilla/` | README +5 .gitkeep；无实现 | 全部备份并移除占位；software 职责在 Part1，RTL 在 Part2，sim 在 Part3，data/验证在 Part4，synth 在 Part5 |
| `Part2_SIMD/` | README +4 .gitkeep；无实现 | 备份后清理；今年不是独立必做项，无有效 SIMD 可迁入 Alpha |
| `Part3_Reconfigurable/` | README +4 .gitkeep；无实现 | 备份后清理；无已验证重配置候选，不自动标成 Alpha |
| `Part4_Poster/` | 仅 README | 备份后清理；今后真实展示材料归 Part7，目前没有 poster |
| `Part5_Alpha/` | 仅 README | 备份后清理；Part6 接入的是本组个人工程已有 padding-skip 配置和共享调度 |
| `Part6_Report/` | 仅 README | 备份后清理；报告职责归 Part7，无有效报告需要迁移 |
| `Part7_ProgressReport/` | 仅 README | 备份后清理；Part7 与根 PROJECT_STATUS 承担对应材料/状态职责，无旧 PDF |

根目录现在只保留本轮指定的 2026 Part1–7 开发结构；旧七目录不再并列。它不是宣称教师已指定最终提交布局。后附 2025 Deliverables 的 ZIP、旧七目录、扣分及页数不作为今年正式规则，依据见 [SOURCES](SOURCES.md)。

## 实际目录与依赖

[README_STRUCTURE](../README_STRUCTURE.md) 给出团队目录树。唯一基础 RTL 在 `Part2_RTL/rtl`；Part3 filelist 引用它，Part4 用 Part3 的 TB/工具和自身整数参考，Part5 只取 corelet 的六模块闭包。Part6 使用同一 TB/验证器/RTL，两个 JSON 是可辨认的实验配置，不创建第二份工程。

Python 使用仓库内部 `Part1_VGGnet`、`Part3_TB`、`Part4_Verification`、`Part5_FPGA` 包。入口、filelist、Tcl、来源记录和输出路径已按团队位置适配。`Part3_TB/sim_tools.py` 只从个人通用 runner 提取工具/进程辅助，移除旧 M5/ISA 模型导入；团队不需要复制 `arithmetic.py`、`systolic.py`、`verification.py` 旧依赖链。

模型的教师来源固定为仓库内 `Part1_VGGnet/provenance/source_inventory.json`，运行不再遍历 A/B 资料路径。已导出的 manifest、个人历史日志和摘要中的绝对路径保持原样，只用于追溯，程序不打开它们作为运行依赖。没有 symlink、PYTHONPATH 注入或指向 B 的 sys.path 旁路。外部 Python/XSim/Quartus 安装、数据与 checkpoint 仍是显式声明的资源。

## 选择性接入清单

共 **52 条来源记录（37 核心 +10 模型 +5 FPGA）**，包括源码、小型向量和历史证据，并非 52 个源码文件。另新建包标识、真实 filelist、run 入口、Alpha 配置与说明/状态文档。没有复制整个个人工程、`.git`、数据集、大 checkpoint、全量 build 或旧编译数据库。

来源个人 HEAD 为 `4c452d3454818e36991e5596e9eed75ca172eddf`，但部分实现当时未提交，因此清单逐条保存 source/target SHA256。目标 hash 随本轮最小路径修复更新；历史运行各自 summary 中的 source snapshot 保留其实际版本，不能用最终 hash 回写冒充历史版本。

### 核心功能/向量/历史证据：37 条

每条源/目标 SHA256、适配说明及源版本见 [core-imports.json](migration/core-imports.json)。

| 个人工程来源（相对 B） | 团队目标（相对 C） |
| --- | --- |
| `rtl/course/core.v` | `Part2_RTL/rtl/core.v` |
| `rtl/course/corelet.v` | `Part2_RTL/rtl/corelet.v` |
| `rtl/course/course_l0.v` | `Part2_RTL/rtl/course_l0.v` |
| `rtl/course/course_ofifo.v` | `Part2_RTL/rtl/course_ofifo.v` |
| `rtl/course/course_sfu.v` | `Part2_RTL/rtl/course_sfu.v` |
| `rtl/course/course_sram.v` | `Part2_RTL/rtl/course_sram.v` |
| `rtl/course/course_ws_array.v` | `Part2_RTL/rtl/course_ws_array.v` |
| `rtl/course/course_ws_pe.v` | `Part2_RTL/rtl/course_ws_pe.v` |
| `tb/tb_course_vgg.sv` | `Part3_TB/tb/tb_course_vgg.sv` |
| `tb/tb_course_numeric.sv` | `Part3_TB/tb/tb_course_numeric.sv` |
| `model/course_integer.py` | `Part4_Verification/model/course_integer.py` |
| `model/course_performance.py` | `Part4_Verification/model/course_performance.py` |
| `scripts/verify_course_vgg.py` | `Part4_Verification/scripts/verify_course_vgg.py` |
| `scripts/verify_course_numeric.py` | `Part4_Verification/scripts/verify_course_numeric.py` |
| `scripts/export_course_vgg.py` | `Part4_Verification/scripts/export_course_vgg.py` |
| `tests/test_course_integer.py` | `Part4_Verification/tests/test_course_integer.py` |
| `tests/test_course_performance.py` | `Part4_Verification/tests/test_course_performance.py` |
| `tests/test_course_vgg_gate.py` | `Part4_Verification/tests/test_course_vgg_gate.py` |
| `build/course_vgg_vectors/full-epoch-20261014-a/manifest.json` | `Part4_Verification/vectors/vgg-one-epoch/manifest.json` |
| `build/course_vgg_vectors/full-epoch-20261014-a/sample-00000/input.txt` | `Part4_Verification/vectors/vgg-one-epoch/sample-00000/input.txt` |
| `build/course_vgg_vectors/full-epoch-20261014-a/sample-00000/oracle.json` | `Part4_Verification/vectors/vgg-one-epoch/sample-00000/oracle.json` |
| `build/course_vgg_vectors/full-epoch-20261014-a/sample-00000/psum.txt` | `Part4_Verification/vectors/vgg-one-epoch/sample-00000/psum.txt` |
| `build/course_vgg_vectors/full-epoch-20261014-a/sample-00000/raw_psum.txt` | `Part4_Verification/vectors/vgg-one-epoch/sample-00000/raw_psum.txt` |
| `build/course_vgg_vectors/full-epoch-20261014-a/sample-00000/weight.txt` | `Part4_Verification/vectors/vgg-one-epoch/sample-00000/weight.txt` |
| `build/course_vgg_vectors/full-epoch-20261014-a/sample-00001/input.txt` | `Part4_Verification/vectors/vgg-one-epoch/sample-00001/input.txt` |
| `build/course_vgg_vectors/full-epoch-20261014-a/sample-00001/oracle.json` | `Part4_Verification/vectors/vgg-one-epoch/sample-00001/oracle.json` |
| `build/course_vgg_vectors/full-epoch-20261014-a/sample-00001/psum.txt` | `Part4_Verification/vectors/vgg-one-epoch/sample-00001/psum.txt` |
| `build/course_vgg_vectors/full-epoch-20261014-a/sample-00001/raw_psum.txt` | `Part4_Verification/vectors/vgg-one-epoch/sample-00001/raw_psum.txt` |
| `build/course_vgg_vectors/full-epoch-20261014-a/sample-00001/weight.txt` | `Part4_Verification/vectors/vgg-one-epoch/sample-00001/weight.txt` |
| `build/course_vgg_vectors/full-epoch-20261014-a/sample-00002/input.txt` | `Part4_Verification/vectors/vgg-one-epoch/sample-00002/input.txt` |
| `build/course_vgg_vectors/full-epoch-20261014-a/sample-00002/oracle.json` | `Part4_Verification/vectors/vgg-one-epoch/sample-00002/oracle.json` |
| `build/course_vgg_vectors/full-epoch-20261014-a/sample-00002/psum.txt` | `Part4_Verification/vectors/vgg-one-epoch/sample-00002/psum.txt` |
| `build/course_vgg_vectors/full-epoch-20261014-a/sample-00002/raw_psum.txt` | `Part4_Verification/vectors/vgg-one-epoch/sample-00002/raw_psum.txt` |
| `build/course_vgg_vectors/full-epoch-20261014-a/sample-00002/weight.txt` | `Part4_Verification/vectors/vgg-one-epoch/sample-00002/weight.txt` |
| `docs/evidence/course-perf-20261014/one-epoch-model/rtl-summary.json` | `docs/history/personal/one-epoch-rtl-summary.json` |
| `docs/logs/2026-10-14-002-performance-resume-and-padding-alpha.md` | `docs/history/personal/RL-20261014-002.md` |
| `scripts/verify_rtl.py` | `Part3_TB/sim_tools.py` |

### 模型与训练相关：10 条

每条源/目标 SHA256、适配说明及源版本见 [model-imports.json](migration/model-imports.json)。

| 个人工程来源（相对 B） | 团队目标（相对 C） |
| --- | --- |
| `model/course_vgg_qat.py` | `Part1_VGGnet/model/course_vgg_qat.py` |
| `scripts/train_course_vgg.py` | `Part1_VGGnet/scripts/train_course_vgg.py` |
| `scripts/train_course_vgg_epochs.py` | `Part1_VGGnet/scripts/train_course_vgg_epochs.py` |
| `scripts/verify_course_vgg_resume.py` | `Part4_Verification/scripts/verify_course_vgg_resume.py` |
| `tests/course_vgg_qat_test.py` | `Part4_Verification/tests/course_vgg_qat_test.py` |
| `tests/course_vgg_resume_test.py` | `Part4_Verification/tests/course_vgg_resume_test.py` |
| `build/course_vgg_qat/run-20261014-real32/metadata.json` | `Part1_VGGnet/provenance/source_inventory.json` |
| `build/course_vgg_training/full-epoch-20261014-a/summary.json` | `Part1_VGGnet/evidence/personal-history/full-epoch-summary.json` |
| `build/course_vgg_training/full-epoch-20261014-a/postcheck.json` | `Part1_VGGnet/evidence/personal-history/full-epoch-postcheck.json` |
| `build/course_vgg_resume/diagnostic-20261014-a/summary.json` | `Part1_VGGnet/evidence/personal-history/resume-diagnostic-summary.json` |

### FPGA 输入与工具发现：5 条

每条源/目标 SHA256、适配说明及源版本见 [fpga-imports.json](migration/fpga-imports.json)。

| 个人工程来源（相对 B） | 团队目标（相对 C） |
| --- | --- |
| `scripts/prepare_course_quartus.py` | `Part5_FPGA/scripts/prepare_course_quartus.py` |
| `quartus/course_baseline/compile.tcl` | `Part5_FPGA/config/compile.tcl` |
| `quartus/course_baseline/corelet.sdc` | `Part5_FPGA/config/corelet.sdc` |
| `scripts/m7_quartus.py` | `Part5_FPGA/scripts/tool_discovery.py` |
| `tests/test_course_quartus_inputs.py` | `Part4_Verification/tests/test_course_quartus_inputs.py` |

## 迁移中允许的适配和暴露的问题

没有改变网络、量化、bias、padding、rounding、溢出、RTL 算术、golden 数值、Alpha 含义或性能边界。基础 RTL、TB 和已导出真实向量逐字节接入。Python 主要变化是 imports、仓库根、输出路径、来源记录及 filelist 解析；Quartus 主配置引用 Part2，准备出的输入包有独立 RTL 快照但不是第二套维护源码。

独立位置复验发现一项真实路径问题：XSim2018.3 的 DATA plusarg 使用含空格的绝对路径时，生成的 Tcl 拆分该路径，仿真在读取刺激前失败。最初副本放在 `ece284_migration_backups/portable validation 20261014`，因此暴露该问题；失败输出保留，没有把它写成算法错误或通过。

最小修复只在 runner：将每次运行需要的四个小型 stimulus 文件暂存到该 run 的 `stimuli/`，对存在文件做字节/hash 检查，传递不含空格的相对 DATA 路径。负向 missing/malformed 数据仍原样交给 TB；不修改数据内容，不移除失败探针。修复前 runner 保存在 `Part4_Verification/evidence/migration-20261014/runner-before-space-fix.py`。修复后从团队目录与独立副本分别新编译并回归。

团队包路径改变实现 SHA256，因此个人完整 checkpoint 不能无条件成为团队精确 `--resume` 输入。团队仍严格检查源码/配置/数据/环境，不放宽门控。以后可用个人权重显式 warm-start 或冻结 capture，并重新验证；真正团队精确恢复须以相同团队实现的 checkpoint 为起点。

## 本轮验证范围与证据入口

本轮最终团队完整层、数值边界和独立位置回归均已结束并 PASS，三份原生 summary 均为 returncode=0、source snapshot stable。统一命令、退出码和证据入口见 [execution-summary.json](../Part3_Verification/evidence/migration-20261014/execution-summary.json)。以下状态来自各次实际运行，不借用个人历史通过记录。

- Part1：团队 12 项模型/恢复门控测试与 3 个 CLI help 通过，见 `team-migration-validation.json`（历史文件已移出当前工程）。图像为合成 fixture；没有真实数据训练、加载 checkpoint 权重、capture/export 或独立三进程恢复实验。后者仅有个人历史通过证据。
- Python 基础回归：29 项通过，见 [python-tests.txt](../Part3_Verification/evidence/migration-20261014/python-tests.txt)。其中包含 4 项 Quartus 输入测试，不能把它们再累加一次冒称额外覆盖。
- 初次团队全层 run：`Part4_Verification/work/vgg_rtl/run-20261015T000249Z-00f129`，新编译后完整 PASS。随后独立位置的空格问题及修复分别留证。
- 最终代码团队 run `run-20261015T000543Z-c3ec65`：新编译后 **PASS**，三真图每模式合计384 raw+384 ReLU、全部零 mismatch；baseline/padding-skip 每模式各7项坏golden/短文件/缺失/非法字符/多记录/X/Z负向检查均按预期拒绝。三种合成形状每模式另有104 raw+104 ReLU，全部通过。[team-vgg-summary.json](../Part3_Verification/evidence/migration-20261014/team-vgg-summary.json)。
- 数值边界 run `run-20261015T000841Z-3e6f5c`：两种 signed/unsigned 模式、256 A/W 编码对、7类psum，共3584 PE标量结果；公共 core 链768标量结果、SFU24边界结果全部 **PASS**，另4项负向检查正确拒绝。[numeric-summary.json](../Part3_Verification/evidence/migration-20261014/numeric-summary.json)。
- 独立含空格目录 run `run-20261015T000604Z-9d445b`：最终源码重新编译，三真图两模式各384 raw+384 ReLU、零 mismatch，完整周期和流量与团队run一致，**PASS**。此副本只运行正向A/B，没有另跑负向和合成校准，不重复计入对应覆盖。[portable-vgg-summary.json](../Part3_Verification/evidence/migration-20261014/portable-vgg-summary.json)。
- 独立位置验证只复制 37 个必要文件，清单见 [detached-inputs.json](migration/detached-inputs.json)；不复制 `.git`、checkpoint 或数据集，不移动/隐藏个人工程。它用于证明向量→RTL 路径可以离开固定团队路径，不能据此认证完整训练资源。
- Part5：4 项输入测试、prepare 和 12 文件独立副本检查通过，见 [local-input-summary.json](../Part4_FPGA/evidence/migration-20261014/local-input-summary.json)、[detached-preflight.json](../Part4_FPGA/evidence/migration-20261014/detached-preflight.json)。`LOCAL_TOOL_NOT_FOUND`，正式 implementation/timing/power/board 均 `NOT_RUN`；本轮没有重新 SSH 或启动综合。

完整层边界仍为首条权重写入接受拍到最后一条最终结果读回完成拍，包含初始搬运、psum、SFU、raw验证、最终读回和命令间隙，不含复位。团队三张真实图均新测得 **6606→4934 拍（减少1672拍/25.3103%）**，SRAM端口流量 **22212→16404字节**；命令810→634，命令占用5797→4301、间隙809→633，互斥分解与总周期一致。原个人结果只作对照，团队数字从新trace/events解析而来。

合成1×1新测1116→812拍、1932→876字节；2×3和3×2均2946→1958拍、8692→5260字节。这些是合成校准，不称真实VGG层。完整层数组MAC有效使能9216→6400、阵列启动144→100，没有改变DUT/端口/FIFO容量。frequency/power/board字段仍为空，周期与端口流量通过不能代替实现频率、功耗或实板验收。

## 团队准确运行入口

工作目录为 `F:\projects\zynq_research\ECE284_Team_Last_Legendary_Minute`。本机示例工具路径需按队友安装位置替换；程序只从显式 `--vivado-bin`、VIVADO_BIN 或 PATH 找工具，不从个人仓库回退。

```powershell
Set-Location 'F:\projects\zynq_research\ECE284_Team_Last_Legendary_Minute'

& 'F:\Anaconda\python.exe' -B -m unittest discover -s Part4_Verification/tests -v

& 'F:\Anaconda\envs\pytorch\python.exe' -B -m unittest `
  Part4_Verification.tests.course_vgg_qat_test `
  Part4_Verification.tests.course_vgg_resume_test -v

& 'F:\Anaconda\python.exe' -B Part3_TB/run.py `
  --manifest Part4_Verification/vectors/vgg-one-epoch/manifest.json `
  --vivado-bin 'F:\Vivado\Vivado\2018.3\bin' `
  --compare-padding-skip --check-performance --check-failure-paths

& 'F:\Anaconda\python.exe' -B -m Part5_FPGA.scripts.prepare_course_quartus
```

`Part3_TB/run.py` 可从其他 cwd 以其绝对路径启动；相对 manifest 按团队根解析。具体依赖和训练/捕获的未执行示例见各 Part README。已有向量回归无需 PyTorch、checkpoint 或 CIFAR 数据；训练/捕获需先取得外部资源，并通过 hashes 识别它们。[Part1 资源与恢复边界](../Part1_Models/README.md)。

`Part4_Verification/work/` 与 `Part5_FPGA/work/` 为生成仿真/EDA数据，忽略规则只覆盖这些明确工作目录及 Python 缓存和声明的外部资源位置；必要向量与选取的证据在 vectors/evidence 下可进入版本管理。没有整目录排除或复制 build。

## 待审查 PR 范围与课程缺口

工作分支为 `chore/align-2026-project`，本轮改动仍未提交。下次 PR 可包含：旧20个占位清理、新 Part1–7 实际代码/向量/filelist、包路径与空格路径最小修复、配置、来源hash、状态文档和有限新运行证据。不要包含数据集、大 checkpoint、仿真数据库、整份本地备份或外部工具安装。

个人历史日志副本在 `docs/history/personal/` 原样保留，里面的链接仍表达历史个人布局；它们不是团队使用说明，队友复现以本文件和各 Part README 为准。已知课程缺口仍包括 >90% 准确率、今年模板/HW7兼容、指定 FPGA 真实实现与报告、最终文稿。优先下一项是 **QAT 收敛诊断并改善准确率**，沿用独立 validation 和有界训练，不能把目录迁移或本轮功能回归称为整个 final project 完成。
