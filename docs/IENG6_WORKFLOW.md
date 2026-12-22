# GitHub 与 ieng6 同步及 FPGA 工程重建

2026-12-04 目录更新：模型、验证、FPGA 和报告目录分别为 `Part1_Models`、`Part3_Verification`、`Part4_FPGA`、`Part5_Presentation_Report`，团队设计入口见 [当前 README](../README.md)。个人仓库直接在 `main` 维护；clone 和 pull 取得 GitHub main 上已提交并推送的版本。

更新：2026-11-08，America/Los_Angeles。Windows 仓库维护源码，GitHub 保存已提交版本，ieng6 使用其 clone 运行 Quartus。三者不会自动同步；编译报告只属于生成它的输入快照。

## 首次取得已发布版本

使用个人仓库的 `main` 分支。待 Windows 上的本地修改提交并推送到 GitHub 后，ieng6 才能取得对应版本。仓库为私有仓库，使用有访问权限的 GitHub 身份认证。

在 ieng6 的 Bash 终端运行；新目录与已有云端工程并存：

```bash
mkdir -p "$HOME/ece284"
git clone --single-branch --branch main \
  https://github.com/zibojiang/ECE284_Team_Last_Legendary_Minute.git \
  "$HOME/ece284/ECE284_Team_Last_Legendary_Minute-sync"
cd "$HOME/ece284/ECE284_Team_Last_Legendary_Minute-sync"
git rev-parse HEAD
git status --short
```

`git rev-parse HEAD` 应与 GitHub 分支和 Windows 的提交号一致，`git status --short` 在刚 clone 后应为空。提交号相同还不足以证明存在本地修改时源码相同；未跟踪文件也会影响某些运行入口。Windows 的 CRLF 与 Linux 的 LF 可能使源码的原始 SHA256 不同，内容比对需明确换行规则；历史 manifest 中的原始 hash 不改写。本次新增归档目录由 `.gitattributes` 禁用换行转换，以保留其中源码快照、报告和校验记录的原始字节。

以后从这个 clone 更新：

```bash
git status --short
git pull --ff-only
git rev-parse HEAD
```

有本地改动时先检查并保存，再更新。已有旧云端仓库可继续保留历史工程和报告；不要用强制 reset 或清理命令替代版本检查。

## clone 包含什么

- `Part2_RTL/rtl/`：当前九个基线 RTL；`Part4_FPGA` 通过 `filelists/corelet.f` 选其中六个。
- `Part3_Verification/` 的 testbench、独立 golden、三图测试向量及其依赖的 Part1 整数导出；这些仿真输入随源码保存。
- `Part2_RTL/provenance/wk7_sram_2026.json` 和根目录 `ECE 284 Final Project Requirements.docx`：当前 Part2 验证的必需输入。
- `Part4_FPGA/` 的配置、生成脚本、报告解析器，以及历史结果。
- Part2–4 中的流水线及板级工程、脚本和选定证据；Part5_Presentation_Report 中的报告仍明确标为草稿。

`work/` 下的仿真/Quartus/Vivado 数据库需要重新生成。CIFAR-10 和模型 `.pt` 文件单独准备，获取方式及 hash 见 [Part1 README](../Part1_Models/README.md)。不需要完整模型就能运行已导出向量的硬件仿真或 FPGA 工程生成。

## ieng6 工具和输入检查

2026-11-08 在当前账号上确认的工具路径：

```bash
PY=/software/Python/python-3.11.3/bin/python3.11
QUARTUS=/software/quartus-lite/quartus/bin
"$PY" --version
"$QUARTUS/quartus_sh" --version
"$PY" -B -m unittest Part2_RTL.tests.test_source_inputs Part4_FPGA.tests.test_prepare_course_quartus -v
"$PY" -B -m Part4_FPGA.scripts.prepare_course_quartus --check-only
```

应看到输入预检：`PREPARE_INPUTS_OK top=corelet part=EP4CGX150DF31I7AD rtl=6 virtual=837 toggle20=323 inactive=1`（32-bit psum；2026-12-21 之前的 16-bit 版本为 453 / 195）。这一步只验证输入和配置，不能当成 Quartus 编译成功。

`Part2_RTL/run_checks.py`、`Part3_Verification/run.py` 的默认流程和 `Part3_Verification/make_submission.py` 需要 XSim；它们不会在只有 Icarus 的环境自动退化为 Icarus-only。完整 XSim 验证在配有 Vivado 的环境运行。Alpha2 的独立 runner 可以显式使用 Linux Icarus：

```bash
"$PY" -B Part3_Verification/pipelined/scripts/run_alpha2.py \
  --iverilog /usr/bin/iverilog --vvp /usr/bin/vvp
```

## 从当前 clone 生成新的 Quartus 工程

在新 clone 根目录运行：

```bash
"$PY" -B -m Part4_FPGA.scripts.prepare_course_quartus
```

记录输出 `PREPARE_PACKAGE` 后的完整目录，用 `cd` 进入那个目录，再运行：

```bash
"$QUARTUS/quartus_sh" -t compile.tcl > compile.log 2>&1
printf 'Quartus exit code: %s\n' "$?"
tail -n 20 compile.log
```

成功运行应退出 0，并出现 `COURSE_CORELET_FLOW_COMPLETE_REPORT_REVIEW_REQUIRED`。脚本固定 Quartus 19.1、器件 `EP4CGX150DF31I7AD`、顶层 `corelet` 和最多 4 个线程；自动设置 virtual pins、20 ns 时钟、I/O 延迟和逐位 20% 输入活动率。使用生成包内的 `corelet.sdc`，不要直接使用 `config/` 中尚有端口占位符的模板。

新包的 `rtl/` 是这次编译的源码快照。以后源码有改动，重新运行 prepare 得到新包；旧包和旧报告不会自动更新。`compile.tcl` 拒绝重用已有的 `project/`，便于保留每次证据。

## 用 Quartus GUI 查看结果

在刚编译的包目录运行：

```bash
"$QUARTUS/quartus" project/course_corelet.qpf
```

在 Compilation Report 查看 Fitter Summary、TimeQuest 的 `Slow 1200mV 100C Model` Fmax Summary，以及 Power Analyzer Summary。20 ns 是约束预算，Fmax 来自报告；功耗为 50 MHz / 20% 输入活动率下的 vectorless 估计，需要连同置信度报告。补充的 reg-to-reg Fmax 切断了外部 I/O 路径，不能替代正式值。

回到 clone 根目录，向汇总器传入本次包的完整路径：

```bash
"$PY" -B -m Part4_FPGA.scripts.summarize_quartus /完整路径/本次run目录
```

汇总写入 `Part4_FPGA/results/<run-id>/`。完整 `.rpt` 留在包的 `project/output_files/`；把需要保存的报告和日志通过独立提交归档，数据库和编译缓存继续保留在 `work/`。

## 当前证据边界

当前源码（32-bit psum）的 Part5 结果是 96.79 MHz / 170.89 mW，来自 2026-12-22 的 [run-20261222T205234Z-4ab797](../Part4_FPGA/results/run-20261222T205234Z-4ab797/summary.md)，编译的是提交 `29c660a`。历史的 98.16 MHz / 163.87 mW 来自 [run-20261104T041133Z-41eec2](../Part4_FPGA/results/run-20261104T041133Z-41eec2/summary.md)，属于 16-bit psum 版本。

[AX7020 的构建和实板结果](../Part4_FPGA/ax7020/README.md)以及 [2026-11-08 的 GUI 记录](../Part4_FPGA/ax7020/evidence/gui-20261108-base50/summary.md)属于 Xilinx 实板功能验证，不能替代课程要求的 Intel Part5 分析。
