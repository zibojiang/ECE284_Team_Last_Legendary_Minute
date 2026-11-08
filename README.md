# ECE 284 Final Project · Team Last Legendary Minute

W4A4 量化 VGG16（CIFAR-10）与 8×8 weight-stationary 阵列的软硬件实现：训练与整数恢复 → 独立 golden → 课程接口 RTL → 仿真 → FPGA 分析 → 流式优化与实板自检。

当前主线只保留课程 core/corelet 接口。默认入口和提交打包都引用当前源码；旧命令接口及其专用测试、清单已经退役。目录详见 [README_STRUCTURE](README_STRUCTURE.md)。 本次完整验收与证据见 [当前工程状态](PROJECT_STATUS.md)。

Windows 与 ieng6 同步、首次 clone、Linux 工具边界和 Part5 重建步骤见 [GitHub → ieng6 操作指南](docs/IENG6_WORKFLOW.md)。源码、必要测试向量、来源记录及选定报告进入 Git；数据集、模型 checkpoint 和 EDA 工作目录单独准备。

## 各 Part 与证据

- [Part1 VGGnet](Part1_VGGnet/README.md)：归档复测 validation 91.96%、test 91.79%，整数恢复误差严格小于 1e-5；当前模型复验从 notebook 进入。
- [Part2 RTL](Part2_RTL/README.md)：九个基线源文件，课程 inst[33:0] 接口、11-bit 字地址、HW7 SRAM 来源记录。默认 core 的 xmem/pmem 分别为 32/128 bit。
- [Part3 TB](Part3_TB/README.md)：七阶段课程模板、数值边界检查及可重建提交包。
- [Part4 Verification](Part4_Verification/README.md)：独立 Python golden、三图两种命名、完整中间值及错误输入检测。每次运行记录其实际完成范围。
- [Part5 FPGA](Part5_FPGA/README.md)：[归档 Quartus 实现](Part5_FPGA/results/run-20261104T041133Z-41eec2/summary.md)为 98.16 MHz（Slow 1200mV 100C），4,743 LE、2,259 registers；50 MHz / 20% 输入活动率下 vectorless 功耗 163.87 mW，confidence Low。
- [Part6 Alpha](Part6_Alpha/README.md)：Alpha2 流式阵列及 padding-skip；归档阶段 1–7 周期为基线 8256、流式 921、叠加 skip=2 为 653。Alpha3 的 AX7020 基线自检和历史实板证据也在本仓库中。
- [Part7 Report](Part7_Presentation_Report/README.md)：[报告草稿](Part7_Presentation_Report/report_draft/)已包含 DOCX、PDF 和 Overleaf 材料，需要与最终源码、运行证据和教师格式逐项对齐。

Part5 和 Alpha2 的 Quartus 数字仍对应归档源码快照，当前清理后的源码待重新实现。2026-11-08 的 [AX7020 50 MHz GUI 验证](Part6_Alpha/Alpha3_AX7020_OnBoard/evidence/gui-20261108-base50/summary.md)记录本轮实现结果与 sample 0/1 开启中间检查的两组用户实板截图；其余组合按该记录的范围解读。软件准确率、RTL 一致性、时序、估算功耗、实板功能分别引用证据。

## 环境与运行

所有命令从仓库根目录执行，按本机修改路径：

```powershell
$py = 'F:\Anaconda\python.exe'
$torch = 'F:\Anaconda\envs\pytorch\python.exe'
$vivado = 'F:\Vivado\Vivado\2018.3\bin'
```

Part1 使用 PyTorch、torchvision、NumPy 和 Jupyter。打开 [ECE284_Part1.ipynb](Part1_VGGnet/ECE284_Part1.ipynb)，在 PyTorch kernel 下运行默认 verify 模式。数据与 checkpoint 不在 Git 中，准备方法和 hash 见 Part1 README；现有向量→RTL 仿真无需加载模型。

当前 RTL 汇总验证和单独课程模板验证：

```powershell
& $py -B Part2_RTL/run_checks.py --vivado-bin $vivado
& $py -B Part3_TB/run.py --vivado-bin $vivado
& $py -B Part3_TB/run.py --numeric --vivado-bin $vivado --check-failure-paths
```

Part2 汇总入口包含主流程检查，后两条适合单独重跑对应部分。XSim 为 Vivado 2018.3；模板 runner 在 PATH 上发现 Icarus 时会一起验证。完整模板套件每个模拟器 22 例，包含预期失败用例；实际结果以新运行 summary 为准。

支撑测试和当前提交目录：

```powershell
& $py -B -m unittest discover -s Part4_Verification/tests -v
& $py -B -m unittest Part2_RTL.tests.test_source_inputs Part5_FPGA.tests.test_prepare_course_quartus -v
& $py -B Part3_TB/make_submission.py --vivado-bin $vivado
```

make_submission.py 从当前 filelist 生成 hardware/{verilog,datafiles,sim} 并实际运行检查；旧 rtl.zip 是历史快照，不用于当前提交。最终提交布局和课程源文件分发限制见 [Part3](Part3_TB/README.md)。

Part5 使用 Quartus Prime 19.1 和 Cyclone IV GX EP4CGX150DF31I7AD：

```powershell
& $py -B -m Part5_FPGA.scripts.prepare_course_quartus --check-only
& $py -B -m Part5_FPGA.scripts.prepare_course_quartus
```

进入生成的 Part5_FPGA/work/run-*/，执行 quartus_sh -t compile.tcl，再用 summarize_quartus 提取报告。打包和预检通过不等于已经重新综合；完整步骤见 [Part5 README](Part5_FPGA/README.md)。

Alpha2 的完整三图、性能和错误检测回归：

```powershell
& $py -B Part6_Alpha/Alpha2_PipelinedArray/scripts/run_alpha2.py --iverilog 'F:\iverilog\bin\iverilog.exe' --vvp 'F:\iverilog\bin\vvp.exe'
```

work/ 保存可重建产物，results/ 和 evidence/ 保存需要追溯的运行证据。检查报告时同时确认源码版本、输入 hash、统计窗口和工具条件。

## 文档与来源

- [README_STRUCTURE](README_STRUCTURE.md)：当前目录和依赖。
- [PROJECT_STATUS](PROJECT_STATUS.md)、[需求矩阵](docs/REQUIREMENTS_MATRIX.md)：包含历史验收记录，按日期和源码版本解读。
- [迁移记录](docs/MIGRATION_2026.md)、[来源说明](docs/SOURCES.md)：导入来源与许可边界。
- [HW7 来源记录](Part2_RTL/provenance/wk7_sram_2026.json)：Fall 2026 课程 SRAM 身份，运行不依赖外部 checkout。
- 根目录 ECE 284 Final Project Requirements.docx：当前本地要求文档；最终报告和提交格式需与教师正式要求一致。

## Collaboration

所有新功能在独立分支上开发，通过Pull Request合并到 `main`。

```powershell
# 1. 首次克隆
git clone https://github.com/zibojiang/ECE284_Team_Last_Legendary_Minute.git
cd ECE284_Team_Last_Legendary_Minute

# 2. 从最新main创建任务分支
git switch main
git pull --ff-only origin main
git switch -c feat/my-task

# 3. 提交（只add实际修改的文件）
git status
git add <changed files>
git commit -m "part3: adapt core_tb interface"

# 4. 推送分支
git push -u origin feat/my-task
```

5. 在GitHub上 **Pull requests → New pull request**，选择 `base: main`、`compare: feat/my-task`，请另一位组员审核后再合并。
6. 合并后同步本地：`git switch main; git pull --ff-only origin main`。

### Team rules

- 不要把未测试的修改直接推到 `main`；一个任务一个分支。
- PR里写清楚改了什么、跑了哪些检查、结果如何。
- 不要提交密码、数据集、checkpoint（`.pt`）或 `work/` 下的仿真/EDA产物。
- 报告中的数字必须来自实际运行；没测的频率/功耗写"待测"，不要填估计值。
