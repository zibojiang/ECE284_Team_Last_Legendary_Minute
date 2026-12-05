> 2026-12-04：本目录保留原始上游快照，快照文件和 manifest 未改写。活动实现已进入 [Part1 BERT](../Part1_Models/bert_tiny/README.md)、[Part2 designs](../Part2_RTL/designs/) 和 [Part5 team](../Part4_FPGA/team/README.md)。下文限制描述原始快照；集成入口和路径适配见 [整合记录](../docs/integration/REORGANIZATION.md)。

# Team_Repo · 团队新增工作的源码与证据快照

本项目以我自己完成的实现（Part1–Part7）为基础。本目录收录团队在组内仓库 [CreamPumpkinCat/ece284-final-project](https://github.com/CreamPumpkinCat/ece284-final-project)（私有）新增、本项目原来没有的工作，供项目里对应的入口引用：

| 团队新增的工作 | 项目里的入口 | 本目录中的快照 |
|---|---|---|
| 课程新版说明的 Part 2：视频帧差分处理 | [Part8_Differential](../Part8_Differential/README.md) | [differential/](differential/)，Quartus 在 [onboard/alpha/quartus/differential](onboard/alpha/quartus/differential/) |
| +alpha：output-stationary core | [Alpha4](../Part6_Alpha/Alpha4_OutputStationary/README.md) | [output_stationary/](output_stationary/)，Quartus 和上板在 [onboard/alpha](onboard/alpha/) |
| +alpha：可扩展多核 | [Alpha5](../Part6_Alpha/Alpha5_ScalableMulticore/README.md) | [multicore/](multicore/)、[multicore_tb/](multicore_tb/)，Quartus 和上板在 [onboard/alpha](onboard/alpha/) |
| +alpha：BERT-tiny 映射到阵列 | [Alpha6](../Part6_Alpha/Alpha6_BertTiny_NLP/README.md) | [onboard/alpha/nlp](onboard/alpha/nlp/) |
| 团队设计的 Quartus 运行 | [Part5 的说明](../Part4_FPGA/README.md) | [onboard/alpha/quartus](onboard/alpha/quartus/README.md) |
| 团队设计的 AX7020 上板 | [Alpha3 的说明](../Part6_Alpha/Alpha3_AX7020_OnBoard/README.md) | [onboard/alpha/ax7020](onboard/alpha/ax7020/README.md) |

快照 2026-12-02 从本机 clone `F:\projects\zynq_research\ece284-final-project` 导入，导入的提交与当时 GitHub 上各分支的提交一致。

## 快照与来源

组内仓库的设计分布在互不合并的分支上：差分、output-stationary 等分支对同一批 RTL 文件做了互不兼容的修改。因此每个分支单独保存为一个文件夹，内部目录结构与组内仓库相同，脚本和文档里的相对路径照常可用。

| 文件夹 | 分支 @ 提交 | 设计作者 | 内容 | 文件数 |
|---|---|---|---|---|
| [differential/](differential/) | `part2-differential` @ `e426b92` | Chandler Chen | 课程 Part 2：视频帧差分输入处理 | 306 |
| [output_stationary/](output_stationary/) | `output_stationary` @ `246b858` | Chandler Chen | +alpha：output-stationary 版 core（Step 2–4） | 304 |
| [multicore/](multicore/) | `alpha-scalable-multicore` @ `68d3ad6` | yiming-lu | +alpha：可扩展多核 `scalable_core` 及其回归 | 295 |
| [multicore_tb/](multicore_tb/) | `multicore-testbench` @ `0dd7d0a` | wuwlwuwl | 多核设计的扩展 testbench、向量生成脚本和结果记录 | 294 |
| [onboard/](onboard/) | `alpha-nlp` @ `4379cbc` | zbjiang525（alpha/）；全组（团队基线） | `alpha/`：三个团队设计的 AX7020 上板测试、各设计的 Quartus 运行，以及 BERT-tiny 映射（`alpha/nlp`）。其余是团队基线，即上面这些设计的底座 | 947 |

每个文件的 Git blob id 和各快照的提交记录在 [manifest.json](manifest.json)。

每个分支的快照都是完整的一棵树，所以四个设计分支里也各带一份团队基线。那是这些设计能够编译和仿真所需要的，不是本项目的基线。

没有导入的内容：

- `references/`：课程资料与作业快照，不是团队成果。本仓库的参考资料集合同样不进 Git。
- `alpha-ax7020-onboard` 分支（`cd0cf66`）：`alpha-nlp` 是它的后续，只多了 `alpha/nlp`、`alpha/poster_tables.md` 并更新了 `alpha/README.md`，所以 `onboard/` 已经包含它的全部文件。两个提交在 `alpha/` 之外完全相同。
- `main` 分支（`5eaec06`）：除 `references/` 外，它与 `onboard/` 只差 README.md 和 CHANGELOG.md 中关于 `references/` 的几行，内容已由 `onboard/` 覆盖。
- 各分支 `.gitignore` 排除的生成物：`alpha/**/work/`、`artifacts/sim`、`artifacts/fpga`、数据集和 checkpoint。团队训练的 checkpoint 不在 Git 中，这里也没有。

## 团队新增工作的结果

| 工作 | 团队的说明与证据 | 记录的结果 |
|---|---|---|
| Part 2：差分处理 | [设计说明](differential/docs/design/differential.md)、[结果与分析](differential/docs/results/differential_report.md)、[输入帧](differential/differential_input_batch/)、[Quartus](onboard/alpha/quartus/differential/README.md) | 硬件 Y0 与期望完全一致（2,048/2,048）；Y1–Y3 与期望一致，课程帧上对 8-bit 参考误差为 0；四帧 8 遍降为 5 遍，调度周期 118,896 → 75,402（少 36.6%）；65.88 MHz，190.80 mW，6,593 LE |
| +alpha：output-stationary | [设计说明](output_stationary/docs/design/part2_rtl.md)、[仿真报告](output_stationary/docs/results/part3_part4_simulation_report.md)、[Quartus](onboard/alpha/quartus/output_stationary/README.md)、[上板](onboard/alpha/ax7020/output_stationary/README.md) | 同一层 in-place 调度 1,056 周期、tap-wise 调度 2,320 周期；69.96 MHz，192.36 mW，7,559 LE；AX7020 上 50/100 MHz 通过 |
| +alpha：多核 | [设计说明](multicore/docs/design/scalable_alpha.md)、[扩展 testbench 说明](multicore_tb/docs/design/scalable_alpha.md)、[Quartus](onboard/alpha/quartus/multicore/README.md)、[上板](onboard/alpha/ax7020/multicore/README.md) | 1/2/4 核 62.09 / 58.99 / 55.01 MHz，235.34 / 332.95 / 544.15 mW，6,845 / 13,862 / 28,348 LE（含 SRAM）；2 核在 AX7020 上 50/100 MHz 通过 |
| +alpha：BERT-tiny 映射 | [说明与结果](onboard/alpha/nlp/README.md)、[RTL 证据](onboard/alpha/nlp/results/rtl_real.json)、[精度表](onboard/alpha/nlp/results/accuracy_tables.md) | RTL 不改；SST-2 dev 82.45%、AG News test 93.03%；一个句子的全部 22 个矩阵乘法在阵列上执行；10 个真实句子 220 次调用 921,280 个结果零不匹配；SST-2 平均每句约 48.3 万个时钟 |
| 团队基线上板 | [上板总览](onboard/alpha/ax7020/README.md)、[基线](onboard/alpha/ax7020/baseline/README.md) | AX7020 上 50/100 MHz 通过：7 个生成用例和真实 VGG16 层，各 2,976 项比对、3,430 周期、零不匹配 |

各设计与团队基线的 Quartus 对比表在 [onboard/alpha/quartus/README.md](onboard/alpha/quartus/README.md)，上板汇总在 [onboard/alpha/README.md](onboard/alpha/README.md)。

## 与本项目基线的关系

上面这些设计是团队在团队基线上完成的，没有移植到本项目的 `Part2_RTL`。团队基线与本项目的基线是两套不同的 RTL：

| 项目 | 本项目的基线（Part1–Part5） | 团队基线（`onboard/`，仅作底座） |
|---|---|---|
| Part 1 软件 | 与团队是同一套代码，我这份多了学习注释；独立训练，test 91.79% | [训练记录](onboard/docs/results/qat_w4a4/)：validation 92.10%，test 91.57% |
| RTL | `Part2_RTL/rtl`：`ws_pe`、`ws_array` 等 9 个文件，psum 16 bit | [onboard/hardware/rtl](onboard/hardware/rtl/)：`mac`、`mac_tile`、`mac_array` 等，psum 32 bit，FIFO 映射到 M9K |
| 验证 | 3 张真实图，XSim 和 Icarus 零不匹配 | [仿真报告](onboard/docs/results/part3_part4_simulation_report.md)：真实模型一例 128 个输出全部一致，2,976 项比对，3,430 周期 |
| Quartus（同一器件、同一流程） | 98.16 MHz，163.87 mW，4,743 LE | [结果](onboard/docs/results/part5/run-20261122T223701Z-ae4aa5/summary.md)：67.91 MHz，184.76 mW，6,200 LE |

所以差分、output-stationary 和多核的频率、功耗要与团队基线的 67.91 MHz / 184.76 mW 比较，不能与 Part5 的 98.16 MHz 比较。两边 testbench 统计的比对内容和周期窗口也不同，周期数不能与 Alpha1、Alpha2 直接比较。

团队的 Part 5 Quartus 流程（`onboard/fpga`）是从本仓库的 `Part4_FPGA` 移植过去并继续修改的，组内 CHANGELOG 有记录。上板自检框架（`onboard/alpha/ax7020/baseline`）与本仓库的 `Part6_Alpha/Alpha3_AX7020_OnBoard` 结构相同，文件一一对应（`a3_*` 对应 `ax_*`）。

## 校验与刷新

```powershell
# 核对快照与 manifest.json 一致（不需要组内仓库）
python -B Team_Repo/sync_team_repo.py --verify

# 同时核对 manifest.json 与组内提交一致，并提示哪些分支已有新提交
python -B Team_Repo/sync_team_repo.py --verify --team-repo ..\ece284-final-project
```

脚本不会删除或覆盖已有快照。组内分支更新后，删掉对应文件夹再运行 `python -B Team_Repo/sync_team_repo.py --team-repo ..\ece284-final-project` 重新导入。

快照按 Git 检出的形式写入：各快照自带的 `.gitattributes`（`* text=auto`）让文本文件在 Windows 上是 CRLF，组内脚本依赖这一点。校验时按内容比较，换行差异不算不一致。

## 本机复跑记录（2026-12-02）

环境：Windows，`F:\Anaconda\python.exe`（3.12.3），Icarus Verilog 10.1。每条命令在对应快照的根目录下执行。原始记录在 [rerun-20261202/](rerun-20261202/)：四个 runner 的 `results.json`、两份 `vvp` 日志和 NLP 单元测试的日志。

onboard 的 `run_sim.py` 是在 `onboard/` 换成 `alpha-nlp` 之前、对 `alpha-ax7020-onboard` @ `cd0cf66` 的快照跑的。两个提交在 `alpha/` 之外完全相同，所以结果对现在的快照同样成立。

| 快照 | 命令 | 结果 |
|---|---|---|
| onboard | `python -B hardware/tb/run_sim.py` | 14 个步骤全部通过；课程模板 testbench 7 个用例 20,832 项比对零不匹配，24,010 周期 |
| output_stationary | `python -B hardware/tb/run_sim.py` | 23 个步骤全部通过；in-place 调度 7 个用例 1,792 项比对、7,392 周期，tap-wise 调度 10,752 项比对、16,240 周期，均零不匹配 |
| multicore | `python -B hardware/tb/run_scalable.py` | 6 个步骤全部通过：1–4 核均可编译，2 核功能仿真 280 项检查 |
| onboard（NLP） | `python -B -m unittest discover -s alpha/nlp/tests -p "test_*.py"`，用 `F:\Anaconda\envs\pytorch\python.exe` | 67 个测试通过 66 个，包括 3 个在 RTL 上的测试；失败的一个是 git 来源检查，原因见下一节 |
| differential | `python -B hardware/tb/run_sim.py --differential --export-dir <LF 副本>` | 前 18 个步骤（基线各项、差分控制、差分向量准备和编译）通过；第一个差分仿真步骤超过 runner 的 900 秒上限，runner 中止。直接运行 `vvp` 的结果见下 |

onboard 和 output_stationary 的 runner 在全部步骤通过后因缺少课程模板文件而以 FAIL 结束，原因见下一节第一条。

差分的两个仿真改用 `vvp` 直接运行，用的是 runner 编译出的同一个文件和同样的参数，只是没有时间限制，分别用了约 22 和 33 分钟：

- differential 方法：`PASS: differential_tb method=differential cases=2 checked_lanes=45056 mismatches=0 cycles=167700`
- conventional 方法：`PASS: differential_tb method=conventional cases=2 checked_lanes=53248 mismatches=0 cycles=257760`

两份日志与团队提交的 [simulation_differential.log](differential/docs/results/differential/simulation_differential.log) 和 [simulation_conventional.log](differential/docs/results/differential/simulation_conventional.log) 逐行相同。16 个硬件输出文件全部与期望文件一致；课程帧的硬件 Y0 的 SHA256 是 `99c1b9bc0076e3b46a6b297e54aa58b432c585c33598d5f7c95ce7748af11101`，与团队报告相同。

没有复跑的部分：Quartus 综合、AX7020 上板、BERT-tiny 的训练和 10 个句子的完整 RTL 仿真（团队记录约 33 CPU 小时）。它们的数字来自快照内已归档的报告。`multicore_tb/` 的扩展 testbench 也没有复跑，原因见下一节。

## 在这里运行时的限制

这些都是组内脚本本身的行为，和导入无关：

- `run_sim.py` 在所有仿真步骤通过后会读取 `references/ece284fa25/project/core_tb.v` 来写报告。这个文件组内仓库没有纳入版本管理，所以 runner 最后一行是 FAIL，`results.json` 的 `passed` 为 false。组内 clone 里同样如此。
- `prepare_differential_vectors.py` 按原始字节核对 `weight.txt` 的 SHA256，CRLF 检出下不匹配。在 Windows 上需要用 `--export-dir` 指向 `artifacts/vectors/part4_trained_validation_0000` 的 LF 副本。
- 差分仿真在 Icarus 10.1 下每个方法要 20–35 分钟，超过 `run_sim.py` 给单个步骤的 900 秒上限，需要像上面那样直接运行 `vvp`。
- `run_sim.py --part4` 需要团队的 checkpoint，它不在 Git 中。
- `alpha/nlp/tests/test_rtl.py` 的 `test_rtl_is_the_committed_design` 用 git 核对 `hardware/rtl` 与所在仓库的 HEAD 一致。快照在本仓库里还没有提交时，这项检查会失败；NLP 的 RTL 仿真脚本记录的 "identical to origin/main" 在这里比较的也是本仓库的 `origin/main`，没有意义。快照与团队提交的一致性以 `sync_team_repo.py --verify` 为准。
- `multicore_tb/` 只有扩展 testbench、向量脚本和结果记录，没有 `scalable_core.v`；它的文档提到的 `run_scalable.py --part4-golden` 选项也不在任何分支里。RTL 和这套 testbench 的组合由上板自检的仿真覆盖，见 [onboard/alpha/ax7020/multicore](onboard/alpha/ax7020/multicore/README.md)。
- output-stationary 和多核的上板脚本用 `git archive` 从组内仓库的固定提交取源码，只能在组内 clone 里运行。基线上板脚本直接读工作区文件，但要求 work 路径不超过 112 个字符。
- 系统自带的 Python 缺少 `tzdata` 时脚本会在启动时报错，改用 Anaconda 的解释器。
