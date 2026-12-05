> 后续 Alpha2/Alpha3 与归档目录已迁移，当前路径和本轮运行结果见 [扩展整合记录](EXTENSIONS_REORGANIZATION.md)。本文保留此前检查时的命令和证据。

# 验证目录合并与运行检查 · 2026-12-04

个人项目的 `Part3_TB` 与 `Part4_Verification` 已实际合并为 [Part3_Verification](../../Part3_Verification/README.md)。两个旧目录不再存在。当前四个主目录依次为 `Part1_Models`、`Part2_RTL`、`Part3_Verification`、`Part4_FPGA`。

本轮检查全部通过，见[机器可读汇总](evidence/verification-merge/summary.json)。

## 修改范围

- 原 Part3 的 `run.py`、`run_design.py`、`make_submission.py`、`core_tb.v`、`sim_tools.py`、`tb/`、`filelists/` 与原 Part4 的 `model/`、`scripts/`、`tests/`、`vectors/`、`evidence/` 统一到一个 Python 包。
- 更新包内导入和文件清单，以及 Part2 验收入口、向量准备工具、Alpha2 仿真和 Alpha3 ROM 生成器的调用路径。
- 根 README、目录说明、各相关模块文档、同步指南、Git 忽略与字节保留规则同步更新。历史记录中的链接指向新位置，历史命令、冻结 manifest 和源代码注释保留当时的名称。
- Alpha2 的自定义 `--work-root` / `--results-root` 先解析为绝对路径，避免仿真切换 cwd 后无法打开编译产物。此前默认目录已经是绝对路径。

本次合并未改 RTL、TB 逻辑或测试向量内容。[309 个向量及历史证据文件](evidence/verification-merge/frozen-inputs-before.json)在移动前后逐一 SHA256 相同，见[校验结果](evidence/verification-merge/frozen-inputs-check.json)。原目录 README 的本地备份位于 Git 忽略的 `docs/integration/work/pre-verification-merge/`。

## 分支状态

个人仓库当前在 `main`，跟踪 `origin/main`，HEAD 为 `c364fe893585db359588a32dd99376e0502e8a50`。切换前核对原工作分支的提交已包含在远端 main 中，且两个提交的文件树相同；切换时保留全部未提交修改。按项目所有者要求，后续直接在个人 `main` 维护。

本次没有提交或推送。团队文件夹及团队远端保持只读。

## Python 与输入检查

以下两个命令各通过 24 项，共 48 项。单元测试输出保留在本次执行记录，未单独落盘为日志。

```powershell
& 'F:\Anaconda\python.exe' -B -m unittest discover -s Part3_Verification/tests -v
& 'F:\Anaconda\python.exe' -B -m unittest Part2_RTL.tests.test_source_inputs Part4_FPGA.tests.test_prepare_course_quartus -v
```

主线和 Alpha2 的五份 filelist 共 40 条源码项均可解析；新包的模板、数值、提交和团队设计入口从不同 cwd 调用 `--help` 均退出 0。原三图向量 preflight 通过。

## 基线模板仿真

[本轮汇总](evidence/verification-merge/template-tb-20261205T034444Z-e8fd00/summary.json)：22 个用例在 XSim 和 Icarus 各执行一次，共 44 次，全部符合预期。每套包含 10 个正常用例和 12 个预期失败用例，覆盖三图、两种命名、完整中间值、TA 默认模式、损坏输入、截断输入及歧义命名。

```powershell
& 'F:\Anaconda\python.exe' -B Part3_Verification/run.py --vivado-bin 'F:\Vivado\Vivado\2018.3\bin' --work-root docs/integration/work/verification-merge/template --evidence-root docs/integration/evidence/verification-merge
```

## 数值边界与失败路径

[本轮汇总](evidence/verification-merge/numeric/summary.json)：4,400 个标量结果通过，其中 PE 3,584、core 768、SFU 24、16-bit 回绕 24。注入不匹配、截断、X、Z 四个负例均被正确拒绝；模拟器退出 0 的注入不匹配也由 runner 返回非零。运行前后源码 hash 稳定。

```powershell
& 'F:\Anaconda\python.exe' -B Part3_Verification/run.py --numeric --vivado-bin 'F:\Vivado\Vivado\2018.3\bin' --check-failure-paths --work-root docs/integration/work/verification-merge/numeric
```

## 提交包

[本轮汇总](evidence/verification-merge/submission/summary.json)：相对 filelist 编译、XSim 正常输入、替换 sample 2、Icarus 编译与 vvp 运行通过；损坏 psum 按预期失败，VCD 已生成。选定日志及不含 EDA 缓存的 [hardware 源码包](evidence/verification-merge/submission/hardware-source.zip)已归档。

```powershell
& 'F:\Anaconda\python.exe' -B Part3_Verification/make_submission.py --vivado-bin 'F:\Vivado\Vivado\2018.3\bin' --out-root docs/integration/work/verification-merge/submission
```

## 下游路径检查

[附属检查汇总](evidence/verification-merge/ancillary/summary.json)保存八个成功命令及输入 hash。Alpha3 三图 ROM 每个字均与迁移后的向量一致，故障版本只改变预期的两个位置；四个团队设计的来源与 filelist 预检通过；Alpha2 Quartus 输入预检及 Part2 入口导入通过。这些命令从非仓库根目录运行，以检查 cwd 依赖。

Alpha2 [最终相对路径复验](evidence/verification-merge/alpha2/summary.json)的 6 个编译配置和 25 个用例全部符合预期：包含基线、流水化、padding-skip、兼容调度、坏输入和周期统计；三张图的独立 golden 自检通过。`--quick` 的 RTL 仿真使用 sample 0，未重跑完整的三图与 RTL 变异套件。

首次自定义相对工作目录运行暴露了前述产物定位问题；绝对路径重试通过，修正两行路径解析后，再用原相对参数完成上述最终复验。首次工具启动失败产生的负例判定不计入有效验证。

```powershell
& 'F:\Anaconda\python.exe' -B Part6_Alpha/Alpha2_PipelinedArray/scripts/run_alpha2.py --quick --iverilog 'F:\iverilog\bin\iverilog.exe' --vvp 'F:\iverilog\bin\vvp.exe' --work-root docs/integration/work/verification-merge-checks/ancillary/alpha2-work --results-root docs/integration/work/verification-merge-checks/ancillary/alpha2-results
```

## 验证边界

工具为 Python 3.12、Vivado/XSim 2018.3 和本机 Icarus。Icarus 在 Windows 沙箱内受到 DLL 加载限制，因此实际仿真使用获准的本地执行环境。

本轮检查针对目录迁移、可执行入口和仿真结果。没有重新训练模型、运行完整 NLP 句子回放、重新综合或下载实板；已有 FPGA 性能及功耗数字仍对应原归档。证据中的 UTC 运行编号为 2026-12-05，用户所在 America/Los_Angeles 日期为 2026-12-04。归档 JSON 保留原运行目录，完整仿真缓存位于本地被忽略的 `work/`，复现时会生成新的运行编号。
