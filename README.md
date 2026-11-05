# ECE 284 Final Project · Team Last Legendary Minute

4-bit量化VGG16（CIFAR-10）在 **8×8 weight-stationary systolic array** 上的软硬件协同实现：QAT训练 → 整数golden导出 → RTL → 仿真验证 → Quartus FPGA实现 → Alpha优化 → 报告。

> 本页是仓库入口，只放"是什么、在哪、怎么跑"。详细的逐项证据与历史记录见 [PROJECT_STATUS.md](PROJECT_STATUS.md) 和 [docs/REQUIREMENTS_MATRIX.md](docs/REQUIREMENTS_MATRIX.md)。

## Status (2026-11-03)

| Part | 目录 | 当前状态 |
| --- | --- | --- |
| 1 VGGnet | [Part1_VGGnet](Part1_VGGnet/README.md) | ✅ W4A4 QAT通过：validation **91.96%**，test **91.79%**；8→8层、去BN、整数恢复误差 < 1e-5（2026-11-02复测：[rechecks](Part1_VGGnet/artifacts/rechecks/overnight-20261102/)）；缺notebook PDF导出 |
| 2 RTL | [Part2_RTL](Part2_RTL/README.md) | ✅ 课程模板接口的 `core`/`corelet`（`inst[33:0]` 总线，L0 / 8×8 PE / OFIFO / SFU + HW7 SRAM，11-bit地址，Verilog-2001）；原命令总线设计保留为 `cmd_core`/`cmd_corelet` 且回归通过 |
| 3 TB | [Part3_TB](Part3_TB/README.md) | ✅ 课程 `core_tb.v` 模板全部占位已填，七阶段（含SFU累加/ReLU写回）+ 读回检查；提交目录式 `sim/filelist` 相对路径运行通过（XSim；2026-11-03 在ieng6用 **Icarus Verilog 10.2** 按课程流程 `iverilog -o compiled -c filelist` + `vvp compiled` 复跑：6个正例PASS、3个负例FAIL，[日志](docs/part5/2026-11-03/step0_iverilog102/)） |
| 4 Verification | [Part4_Verification](Part4_Verification/README.md) | ✅ 模板格式向量（两种命名）3张图 × 每图420项检查零mismatch；错误psum/错误weight/截断psum均FAIL；[证据](Part4_Verification/evidence/)。单元测试：29项套件（`Part4_Verification/tests/`）不在本仓库版本中，ieng6上未运行；Part5预检已在Part5内重建（15/15） |
| 5 FPGA | [Part5_FPGA](Part5_FPGA/README.md) | ✅ Quartus 19.1 / EP4CGX150DF31I7AD / top=corelet 完整综合+P&R（0 errors）：slow corner（Slow 1200mV 100C）**Fmax 98.16 MHz**；20%输入toggle功耗 **163.87 mW**（core dynamic 34.96 / static 118.87 / I/O 10.04 mW，confidence Low/vectorless）；4,743 LE、2,259 reg、0 DSP/RAM。[结果](Part5_FPGA/results/run-20261104T041133Z-41eec2/summary.md) · [报告](docs/part5/2026-11-03/PART5_REPORT.md) |
| 6 Alpha | [Part6_Alpha](Part6_Alpha/README.md) | ✅ **Alpha2 流式阵列**（分支 `part6-alpha2-pipelined`）：每层 8256 → **921** cycles（8.96×；+padding-skip 653），bit-exact；Quartus Fmax **99.03 MHz**（基线98.16）、168.44 mW、5,269 LE；iverilog 10.2 70例全部符合预期。[Alpha2](Part6_Alpha/Alpha2_PipelinedArray/README.md) · [报告](docs/part6/alpha2/ALPHA2_REPORT.md)。🟡 Alpha1 padding-skip（6606 → 4934 cycles，无硬件代价数据）；Alpha3 实板在另一分支 |
| 7 Report | [Part7_Presentation_Report](Part7_Presentation_Report/README.md) | ⬜ 尚未开始最终报告/展示 |

**下一步：** Part7报告（Part6 Alpha2结果见 [ALPHA2_REPORT](docs/part6/alpha2/ALPHA2_REPORT.md)，第9节有可直接粘贴的英文段落与表格）（Part5结果已出，见 [PART5_REPORT](docs/part5/2026-11-03/PART5_REPORT.md)）。夜间记录：[docs/overnight/2026-11-02/](docs/overnight/2026-11-02/MORNING_REPORT.md)。

## Repository layout

```text
Part1_VGGnet/               PyTorch模型、QAT、训练/评估/导出、复现notebook
Part2_RTL/                  唯一一份RTL源码（rtl/）、filelists、自检TB、run_checks.py
Part3_TB/                   整层/数值TB、filelists、仿真启动器 run.py
Part4_Verification/         整数golden、性能模型、验证脚本、测试、导出向量
Part5_FPGA/                 Quartus配置（compile.tcl / corelet.sdc）与输入包生成
Part6_Alpha/                Alpha索引：Alpha1_PaddingSkip（调度配置）、Alpha2_PipelinedArray（流式阵列RTL/TB）、Alpha3（另一分支）
Part7_Presentation_Report/  报告与展示材料
docs/                       要求矩阵、迁移记录、来源说明
ece284fa25-main/            课程参考资料（2025 HW，未纳入版本库）
```

完整目录树与各Part依赖关系见 [README_STRUCTURE.md](README_STRUCTURE.md)。RTL只在 `Part2_RTL/rtl/` 维护，其他Part通过相对路径引用。

## Prerequisites

| 用途 | 工具 |
| --- | --- |
| Part1 训练/评估 | Python 3 + PyTorch、torchvision、NumPy、Matplotlib、Jupyter |
| Part2–4 仿真 | Python 3（+ NumPy）、Vivado/XSim **2018.3** |
| Part5 FPGA | Quartus Prime **19.1** + Cyclone IV GX 器件库 |

**数据和权重不在Git里。** CIFAR-10（`Part1_VGGnet/data/`）和 checkpoint（`Part1_VGGnet/artifacts/runs/**/*.pt`，约107 MB）需要另行拷贝，并按 [Part1 README](Part1_VGGnet/README.md) 中的SHA256核对。只做向量→RTL回归时不需要它们。

## Quick start

以下命令在**仓库根目录**运行；把 Python / Vivado 路径换成你自己的安装位置（也可以设置 `VIVADO_BIN` 或加入 PATH）。

```powershell
$py     = 'F:\Anaconda\python.exe'               # 标准Python + NumPy
$torch  = 'F:\Anaconda\envs\pytorch\python.exe'  # 带PyTorch的环境
$vivado = 'F:\Vivado\Vivado\2018.3\bin'
```

**Part1 — 复验模型**：打开 [Part1_VGGnet/ECE284_Part1.ipynb](Part1_VGGnet/ECE284_Part1.ipynb)，选PyTorch kernel后 Run All（默认 `MODE="verify"`，不会重新训练）。命令行版本：

```powershell
Set-Location Part1_VGGnet   # Part1模块必须在此目录下运行
& $torch -B -m software.training.evaluate --checkpoint artifacts/runs/vgg16_qat_w4a4_20261031_011045/best.pt --data-root data --split validation --output artifacts/rechecks/validation.json
Set-Location ..
```

**Part2 — RTL全套检查**（编译、SRAM/集成测试、当前模型3图整层比对、负向探针）：

```powershell
& $py -B Part2_RTL/run_checks.py --vivado-bin $vivado
```

**Part3/4 — 课程模板TB（主交付）**：生成模板格式向量（已生成在 `Part4_Verification/vectors/course-template-best/`），逐图运行 `Part3_TB/core_tb.v` 并做负向检查；再组装提交目录式文件夹从其 `sim/` 运行：

```powershell
& $py -B Part4_Verification/scripts/run_template_tb.py --vivado-bin $vivado
& $py -B Part3_TB/make_submission.py --vivado-bin $vivado
```

**Part3/4 — 单元测试与原命令总线整层A/B仿真**：

```powershell
& $py -B -m unittest discover -s Part4_Verification/tests -v
& $py -B Part3_TB/run.py --manifest Part4_Verification/vectors/vgg-one-epoch/manifest.json --vivado-bin $vivado --compare-padding-skip --check-performance --check-failure-paths
& $py -B Part3_TB/run.py --numeric --vivado-bin $vivado --check-failure-paths
```

**Part5 — 生成Quartus输入包并运行**（端口列表由 `corelet.v` 自动推导；ieng6上需Python ≥3.7）：

```powershell
& $py -B -m Part5_FPGA.scripts.prepare_course_quartus
```

然后在生成的 `Part5_FPGA/work/run-*/` 中执行 `quartus_sh -t compile.tcl`，再用 `python -m Part5_FPGA.scripts.summarize_quartus <package>` 提取结果。完整命令见 [Part5_FPGA/README.md](Part5_FPGA/README.md)。

运行输出写入各Part的 `work/`（已被Git忽略）；需要保留的报告放在 `Part2_RTL/results/` 或 `Part4_Verification/evidence/`。

## Documentation

- [PROJECT_STATUS.md](PROJECT_STATUS.md) — 按Part的验收状态与历史记录
- [docs/REQUIREMENTS_MATRIX.md](docs/REQUIREMENTS_MATRIX.md) — 课程要求 ↔ 代码/证据对照
- [docs/MIGRATION_2026.md](docs/MIGRATION_2026.md) — 旧目录清理与文件来源hash
- [docs/SOURCES.md](docs/SOURCES.md) — 外部来源与许可边界
- `ECE 284 Final Project要求.docx` — 今年项目要求原文（最终ZIP提交结构仍待老师正式说明）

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
