# Part3 · TB、filelist 与仿真启动

## 课程模板 TB（2026-11-02 新增，主交付）

[core_tb.v](core_tb.v) = 课程2025 `core_tb.v` 模板（保留教授原header），所有 `...` 占位已填写，纯 Verilog-2001。TB 即控制器，通过模板 `core` 端口（`clk, reset, inst[33:0], D_xmem, ofifo_valid, sfp_out`，另加1个额外控制位 `inst_relu`）跑完七个阶段：

1. activation / weight 写入 L1(xmem)；2. kernel 经 L0 装入 PE；3. activation 装入 L0；4. PE执行；5. 经 OFIFO 写 psum SRAM；6. SFU 累加并写回 psum SRAM；7. SFU ReLU 并写回。之后再把两段写回区域读回检查。

- 设计说明（接口、时序、memory map、16-bit psum 证明）：[PART3_DESIGN.md](../docs/overnight/2026-11-02/PART3_DESIGN.md)
- RTL：唯一来源 `Part2_RTL/rtl/`，filelist [Part2_RTL/filelists/core.f](../Part2_RTL/filelists/core.f)（模板 `core`）。
- 数据文件从 `` `DATA_DIR ``（默认 `../datafiles/`，即在 `sim/` 下运行）读取。每个角色**必须恰好存在一个**可接受的文件名，否则 `CORE_TB_FAIL reason=ambiguous_.../missing_...`（不会静默忽略TA放入的文件）：activation = `input.txt | activation.txt | activation_tile0.txt`；weight = `weight.txt`（72行，kij优先）`| weight_itile0_otile0_kij0..8.txt`；expected = `psum.txt | out.txt`；另需 `acc_address.txt`。以 `#` 开头的行和空行全部跳过（表头行数不限、可含空格、CRLF可）。提交目录 `datafiles/` 使用 Part4 命名 `input.txt / weight.txt / psum.txt`。
- 结果行：`CORE_TB_PASS errors=0 checks=N ...` 或 `CORE_TB_FAIL errors=N`；另有模板原有的 "No error detected / Project Completed" 行与 `CORE_TB_CYCLES`。
- `+check_intermediate`：另检查全部324个raw psum（`psum_kij.txt`）和16个累加值（`psum_acc.txt`）。
- XSim 会对不存在的候选文件名打印 `WARNING: file ../datafiles/... could not be opened`，这是文件名探测，属正常。

运行（仓库根目录）：

```powershell
& 'F:\Anaconda\python.exe' -B Part4_Verification/scripts/run_template_tb.py --vivado-bin 'F:\Vivado\Vivado\2018.3\bin'
& 'F:\Anaconda\python.exe' -B Part3_TB/make_submission.py --vivado-bin 'F:\Vivado\Vivado\2018.3\bin'
```

第一条：3张图 × 2种命名（带 `+check_intermediate`）+ TA默认模式 + 负向（错误psum、错误weight（两个kij）、错误activation、截断psum、换入另一张图的psum、两种文件名歧义，均必须FAIL；每个单比特损坏先由独立Python oracle确认确实改变结果）+ 正向特殊格式（另一张图以README命名 `activation.txt/weight.txt/psum.txt` 放入；带空格注释、空行、CRLF）。第二条：在 git-ignored 的 `Part4_Verification/work/submission/` 组装 `hardware/{verilog,datafiles,sim/filelist}`（相对路径），在其 `sim/` 下编译运行，验证改坏 `psum.txt` 后FAIL、以README命名放入另一张图后PASS。本机没有 iverilog；两个脚本在 PATH 上找到 `iverilog/vvp` 时会自动一起跑。

**分发限制：** 模板header写明不得传播；`core_tb.v` 与组装出的提交目录只能放在私有仓库/私下提交。

## 原命令总线功能TB（保留）

`tb/tb_course_vgg.sv` 通过 `cmd_core`（原 `core`，2026-11-02 仅改模块名）公共端口执行整层，golden仅用于比较；`tb_course_numeric.sv` 检查signed/unsigned编码及溢出边界。`filelists/course_vgg.f`、`course_numeric.f` 指向 `cmd_core.v / cmd_corelet.v` 及各自TB。

```powershell
& 'F:\Anaconda\python.exe' -B Part3_TB/run.py --manifest Part4_Verification/vectors/vgg-one-epoch/manifest.json --vivado-bin 'F:\Vivado\Vivado\2018.3\bin' --compare-padding-skip --check-performance --check-failure-paths
& 'F:\Anaconda\python.exe' -B Part3_TB/run.py --numeric --vivado-bin 'F:\Vivado\Vivado\2018.3\bin' --check-failure-paths
```

共享 `sim_tools.py` 只包含工具发现、进程/超时管理与日志辅助。XSim2018.3会错误拆分含空格的DATA plusarg，runner因此将刺激文件暂存到该次work目录。

[验收矩阵](../docs/REQUIREMENTS_MATRIX.md) · [模板TB证据](../Part4_Verification/evidence/)
