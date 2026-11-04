# Part3 / Part4 独立验证报告 · 2026-11-03

验证对象：分支 `overnight/2026-11-02`（commit `3e0c1b4`、`f589b0c`）。工作分支：`verify/part34-2026-11-03`（从 `overnight/2026-11-02` @ `f589b0c` 创建，未 push，未动 `main`）。
原则：不采信夜间报告，所有结论都来自今天重新运行的命令；本文所有数字均为今天实测（日志在 [logs/](logs/)）。

## 0. 结论

- **Part3、Part4 的要求全部有今天的实测证据，判定 PASS**。课程流程 `iverilog -o compiled -c filelist` + `vvp compiled`（不加任何 flag，从 `sim/` 运行）在 Icarus 10.1.1 上编译**零输出（无 warning）**，3 张图 × 两种文件命名全部 `CORE_TB_PASS errors=0`。
- **iverilog 与 XSim 2018.3 完全一致**：33 个用例中，两边 TB 输出的每一行（PASS/FAIL、errors、checks、`CORE_TB_CYCLES`、每条 MISMATCH）逐行相同，没有发现 race 或未初始化值。
- **TB 不是空转的**：7 个 RTL 变异（PE 内单 bit 权重、交换输出列、SFU 少加一个 kij、关掉 ReLU、写回数据清零、激活按有符号解释、OFIFO 读指针卡住）在 iverilog 默认模式下**全部 FAIL**；缺文件时立即 FAIL，没有卡住。
- **Part4 数据可追溯**：我自己写的纯整数 golden 从 `input.txt`/`weight.txt` 重算 324 个 raw psum、16 个累加值和 `psum.txt`，0 mismatch；用我自己的 pre-hook 跑 Part1 checkpoint（SHA256 与 manifest 一致）和 CIFAR-10 validation 第 0/1/2 张图，量化码与文本文件 0 mismatch，恢复误差 3.15e-7 / 5.68e-7 / 2.14e-7（< 1e-5）。
- **发现 1 个真 bug（外观性）并已修复**：`core_tb.v` 的 `file_error` 参数只有 40 字符，把 41 字符的报错截成 `FILE_ERROR xpected output file has extra data lines`。判定本来就正确（照样 FAIL），只是信息被截断。修复后 iverilog+XSim 全量回归前后结果逐字段一致。另外把 `make_submission.py` 的 iverilog 调用改为与课程完全一致的 `-c filelist`。
- **主要风险**（第 9 节）：`psum.txt` 的含义（课程 HW_Code6 里 `psum.txt` 是**每个 kij 的 raw psum**，我们是累加 + ReLU 后的 16 行）、TA 若另放 `activation.txt` 会触发 ambiguous FAIL、TA 若清空 `datafiles/` 会缺 `acc_address.txt`、额外端口 `inst_relu`、Linux 上的 iverilog 10.2 还没跑（已准备 ieng6 包）。

## 1. 起始状态与工具（今天记录）

| 项目 | 记录 |
| --- | --- |
| 起始分支 / HEAD | `overnight/2026-11-02` / `f589b0c` |
| 未提交改动（保持原样，未 stash/reset） | 20 个旧 Part 占位文件删除（` D Part1_Vanilla/...` 等）、` M README_STRUCTURE.md`、大量 untracked（`Part1_VGGnet/...`、`ece284fa25-main/`、.docx 等）；`stash@{0}`（part6）未动 |
| Icarus | `F:\iverilog\bin`（PATH 上）；`iverilog -V` → `Icarus Verilog version 10.1 (stable) (v10_1_1)`；`vvp -V` → `Icarus Verilog runtime version 10.1 (stable) (v10_1_1)` |
| 课程评分版本 | `ece284fa25-main/hardware/example/compiled` 头部 `:ivl_version "10.2 (stable)"` |
| XSim | Vivado 2018.3 `F:\Vivado\Vivado\2018.3\bin` |
| Python | `F:\Anaconda\python.exe`；PyTorch：`F:\Anaconda\envs\pytorch\python.exe` |
| 需求文本 | 用 Python zipfile + XML 从 .docx 提取（无转换器） |

## 2. 需求逐句检查表

### Part3

| # | 要求原句 | 今天的证据 | 判定 |
| --- | --- | --- | --- |
| 3.0 | Please use the testbench template (core_tb.v in the "project" directory) | 与 `ece284fa25-main/project/core_tb.v`（2025 版）diff：[D1 diff](logs/D1_core_tb_vs_template.diff)、[忽略空白的 diff](logs/D1_core_tb_vs_template_ignore_ws.diff)。教授 header 前两行原样保留（仅删了行尾空格）；模板的 reg/wire/`assign inst_q[...]`/reset 序列/kij 循环/`A_xmem = 11'b10000000000`/intermission/累加循环/`always @(posedge clk)` 打拍结构全部保留；全部 `...` 已填写。偏差清单见第 3 节 | PASS（RISK：2026 模板未发布） |
| 3.1 | testbench has accessibility to the ports of your core.v (a sort of controller) | `core_tb.v` 中没有任何 `core_instance.` 层次引用（grep 为空）；TB 只驱动 `clk, reset, inst[33:0], inst_relu, D_xmem`，只读 `ofifo_valid, sfp_out`。`core` 端口 = 模板的 `clk, reset, inst[33:0], D_xmem, ofifo_valid, sfp_out` + 参数 `bw/psum_bw/col/row`，外加 1 个 `inst_relu` | PASS（RISK：额外端口） |
| 3.2 | 1) L1 scratchpad loading for weight and activation | probe（第 4 节）：xmem 写激活 36 次，地址 0..35；写权重 72 次（9 kij × 8），地址 1024..1031 | PASS |
| 3.3 | 2) Kernel data loading to PE register (via L0) | L0 weight 写 72 次（`l0_weight_we`），kernel 向 PE 平移 72 次（`load_d`，每 kij 8 次） | PASS |
| 3.4 | 3) L0 data loading | L0 激活写 324 次（`l0_act_we`，9 kij × 36 nij） | PASS |
| 3.5 | 4) Execution with PEs | `exec_start` 324 次，阵列向 OFIFO push 324 次；变异 M1（只翻 PE[2][7] 的权重 bit0）默认模式 FAIL errors=8 | PASS |
| 3.6 | 5) psum movement to L1 scratchpad (via OFIFO) | OFIFO pop 324 次，同一指令写 psum SRAM 324 次，地址 0..323（`kij*36+nij`）；`+check_intermediate` 从 psum SRAM 读回 324 个 raw psum 全部正确（checks=420, errors=0）；变异 M7（OFIFO 读指针卡住）FAIL | PASS |
| 3.7 | 6) Accumulation in SFU and store back to psum SRAM | SFU `acc`（identity）176 次 = stage6 144（16×9）+ 读回 32；写 psum SRAM 512..527 共 16 次，写入数据中负数 lane 61/41/29 个（3 张图），与我的 golden 统计的累加负值个数 61/41/29 完全一致；读回 512+o 与期望一致；变异 M3（丢 kij4）、M5（写回清零）FAIL | PASS |
| 3.8 | 7) ReLU in SFU and store back to psum SRAM | SFU `acc+inst_relu` 16 次；写 768..783 共 16 次，负数 lane 0 个；读回 768+o 与 `psum.txt` 一致；变异 M4（关 ReLU）FAIL errors=32 | PASS |
| 3.9 | Measure of success: all stages without compilation error including all Verilog + testbench | iverilog 默认：rc=0、输出 0 行；`-Wall`/`-g2001 -Wall`：只有 1 条 warning（教授原版 `sram_32b_w2048.v` 无 timescale，继承 `corelet.v` 的）；`-g2005` rc=0；XSim xvlog/xelab：0 条 WARNING/ERROR | PASS |
| 3.a | (Part2 提示) core.v = corelet.v + HW7 SRAM；corelet 不含 SRAM；不用 IFIFO | `core.v` 只实例化 `corelet` + 2 个 `course_sram`（内部为 1 + 4 个 `sram_32b_w2048`）；`sram_32b_w2048.v` 与课程 `wk7/hw1/verilog/sram_32b_w2048.v` 去 CR 后完全相同；`corelet.v` 只实例化 `course_l0/course_ws_array/course_ofifo/course_sfu×2`；`inst[5]/inst[4]`（ififo）在整个仿真中置位 0 个周期，corelet 不使用 | PASS |

### Part4

| # | 要求原句 | 今天的证据 | 判定 |
| --- | --- | --- | --- |
| 4.1 | Generating input.txt, weight.txt and psum.txt for the squeezed layer as you did in HW7 | 3 张图的 `v2026/` 下都有 `input.txt`（36 行 × 32 bit，6×6 padded，边框全 0）、`weight.txt`（72 行，kij 主序，每 kij 8 行 = 8 个输出通道）、`psum.txt`（16 行 × 128 bit）；层为 features.27（QuantConv2d 8→8，3×3，pad 1，4×4 输出，后接 Identity + ReLU） | PASS |
| 4.2 | （来自真实 Part1 checkpoint，不是合成数据） | Part1 manifest：`sample.kind = CIFAR-10`、`split = validation`、index 0/1/2；checkpoint `best.pt` SHA256 = `cff2ffd7…1160`，与向量 manifest 一致；我用 PyTorch 重跑这 3 张图，模型预测 = 标签（3/6/0） | PASS |
| 4.3 | psum 与独立 golden 一致 | [golden_tieback.py](scripts/golden_tieback.py)（不调用生成器）：324 raw psum、16 累加、16 ReLU、144 行 `acc_address.txt` 全部 0 mismatch；2025 命名文件与 2026 数据行相同；激活范围 0..12/0..11/0..6，权重 -7..7；max\|raw\| = 91/154/87，max\|acc\| = 225/302/200，均 < 2^15 | PASS |
| 4.4 | 与 PyTorch next-layer pre-hook 一致（误差 < 1e-5） | 自己在 features.27 和 features.30 注册 pre-hook，自己 round/clamp：激活码、权重码与文本文件 0 mismatch；`relu(psum)×s_act×s_w` 与 features.30 输入的最大误差 3.1486e-7 / 5.6814e-7 / 2.1430e-7（s_act = 0.279166，s_w = 0.0387735） | PASS |
| 4.5 | Apply the stimulus to core_tb.v to run all the stages of Part3 | 第 4 节 probe：每张图七个阶段的事件计数全部符合预期 | PASS |
| 4.6 | Verify your results are the same as the expected output | 3 图 × {v2026, v2025} × {默认, +check_intermediate} 全部 errors=0（默认 checks=64，intermediate checks=420），iverilog 与 XSim 相同 | PASS |
| 4.7 | Measure of success: zero verification error compared psum.txt | 同上；负例全部 FAIL（第 6 节） | PASS |
| 4.8 | 位序与课程一致 | 课程 `[HW_Code6]_Memory_Write_Read.ipynb` 写 `X[7-j,i]`，header `#time0row7[msb-lsb],...,time0row0`；weight `#col0row7...col0row0`；psum `#time0col7...time0col0`，与我们的文件一致（row/col 0 在 LSB）。注意：`wk7/hw1/activation.txt` 的 header 写的是 `time0row0...time0row7`（与 notebook 不同），需向 TA 确认 | PASS（RISK） |

## 3. 与课程模板 core_tb.v 的偏差清单（及原因）

| # | 偏差 | 原因 |
| --- | --- | --- |
| 1 | header 前两行保留，下面加了团队注释块；第 2 行删了行尾空格 | 说明改动；空格无实质影响 |
| 2 | `` `DATA_DIR ``（默认 `"../datafiles/"`），所有文件名加前缀；`w_file_name` 从 `8*30` 加宽到 `8*128` | 按去年 TA 流程从 `sim/` 运行，数据在 `../datafiles/`；加前缀后 30 字符不够 |
| 3 | core 实例化多了 `.psum_bw(psum_bw)` 和 `.inst_relu(relu_q)`；新增 `reg relu, relu_q`，和其他 inst 位一样在 posedge 打拍 | stage 7 需要 SFU 的 ReLU 选择位，而 `inst[33:0]` 已被模板占满 |
| 4 | 文件名解析：activation `input.txt｜activation.txt｜activation_tile0.txt`，weight `weight.txt`（单文件，72 行）`｜weight_itile0_otile0_kij0..8.txt`，expected `psum.txt｜out.txt`；每个角色必须恰好一个，否则 `CORE_TB_FAIL reason=missing_/ambiguous_...` | 兼容 2026 Part4 命名与 2025 模板命名；防止 TA 放入的文件被静默忽略 |
| 5 | 模板的 `$fscanf("%s")×3` 跳 header + `$fscanf("%32b")` 改为 `read_line_vec`（`$fgets` + `$sscanf("%b")`，跳过任意 `#` 行与空行，CRLF 可） | header 行数不固定；Windows 生成的 CRLF 文件 |
| 6 | 模板从未 `$fopen(acc_file)`（模板自身缺陷）→ 我们打开 `acc_address.txt`，缺失则 FAIL | 让模板的累加循环能运行 |
| 7 | 期望输出在开头一次性读入；比较用 `===`（模板为 `==`）；`error` 改为计数器 | `===` 能抓住 X/Z；计数便于判断 |
| 8 | 累加循环最后一轮（i=16）只比较、不再做第 17 次累加；每个输出累加后加一条写回 `ACC_BASE+i` 的指令（stage 6 store-back） | 模板会多读一组 acc 地址；要求 stage 6 写回 psum SRAM |
| 9 | stage 6 比较时，若期望文件为 ReLU 后的值，则比较 `relu_vec(sfp_out)`；若期望文件含负数，则视为 pre-ReLU 直接比较 | 兼容 `psum.txt` 两种可能含义；硬件 ReLU 在 stage 7 单独检查 |
| 10 | stage 2–5 填写；stage 3/4/5 按 nij 交错（每个 nij：写 L0 → execute → 在 negedge 等 `ofifo_valid` → pop + 写 psum SRAM），带 watchdog | OFIFO 深度 2、阵列一次处理一个向量（未流水化） |
| 11 | 新增 stage 7、两段区域读回、`+check_intermediate`、`CORE_TB_CYCLES`、`CORE_TB_PASS/FAIL` 标记、全局 watchdog、`CORE_TB_NO_VCD` 宏（默认仍写 `core_tb.vcd`） | 证明写回确实发生；方便自动判定 |

## 4. 七个阶段的信号级证据与周期基线

方法：[stage_probe.py](scripts/stage_probe.py) 在**临时副本**中给 `core_tb.v` 插入阶段边界的 `STAMP` 和一个 `always @(posedge clk)` 计数器（采样 core 端口与少量 corelet/core 内部信号），按课程流程用 iverilog 跑 3 张图。真实 `core_tb.v` 未改。日志：[P1_stage_probe.json](logs/P1_stage_probe.json)、[sample0](logs/P1_stage_probe_sample0.log)。三张图计数完全相同（负数 lane 除外）。

| 阶段 | 事件（3 张图实测） |
| --- | --- |
| 1 L1 load | xmem 写激活 36 次（地址 0..35），写权重 72 次（地址 1024..1031） |
| 2 kernel → L0 → PE | L0 weight 写 72；kernel 平移进 PE 72 |
| 3 L0 load | L0 激活写 324 |
| 4 execute | exec_start 324；array push 到 OFIFO 324 |
| 5 OFIFO → psum SRAM | OFIFO pop 324，同时写 psum SRAM 324 次，地址 0..323 |
| 6 SFU 累加 + 写回 | acc（identity）176 = 144 + 读回 32；写 512..527 共 16 次；写入负数 lane 61 / 41 / 29 |
| 7 SFU ReLU + 写回 | acc+relu 16；写 768..783 共 16 次；写入负数 lane 0 / 0 / 0 |
| 其他 | ififo 位置位 0 周期；`l0_rd` 置位 396 周期（corelet 接受但不使用） |

**周期基线**（TA 默认模式，3 张图相同；Part6 流水化的对比基准）：

| 段 | 周期 | 说明 |
| --- | ---: | --- |
| 初始 reset | 12 | |
| S1a 激活 → xmem | 37 | |
| 每 kij 的 reset（×9） | 117 | 13 / kij |
| S1b kernel → xmem（×9） | 81 | 9 / kij |
| S2a kernel xmem → L0（×9） | 81 | 9 / kij |
| S2b kernel L0 → PE（×9） | 72 | 8 / kij |
| 模板 intermission（×9） | 99 | 11 / kij |
| **S3+S4+S5 nij 循环（×324）** | **7452** | 23 / nij，其中等待 `ofifo_valid` 18 周期（324 次 min = max = 18，合计 5832） |
| S6 累加 + 写回 | 225 | |
| S7 ReLU + 写回 | 80 | |
| 读回 + 结束 | 129 | |
| **合计** | **8385** | 与 `CORE_TB_CYCLES total=8385 stages1to5=7951` 一致 |

S3–S5 占 88.9%，其中单纯等阵列结果的 5832 周期占总数 69.6%，是 Part6 流水化的主要对象。`+check_intermediate` 时 stage6 显示 224（因为 raw 检查的读回任务在 negedge 结束，阶段边界的采样相位不同），总数 9681。

## 5. iverilog 与 XSim 对比

脚本 [regress.py](scripts/regress.py)：每个用例重建 `datafiles/`，从 `sim/` 运行 `vvp compiled [+check_intermediate]` 和 `xsim core_tb_sim -R [-testplusarg check_intermediate]`，并比较两边**全部 TB 输出行**（`CORE_TB_*`、MISMATCH、Data matched/ERROR、sfpout/answer 等）。

- 修复前 [regress_before](logs/regress_before/summary.json) 与修复后 [regress_after](logs/regress_after/summary.json)：33/33 用例符合预期，`same_tb_transcript = True` 33/33；verdict、errors、checks、cycles、reason 前后 0 处差异。
- 运行时间中位数：vvp 1.6 s，xsim 3.6 s。
- 唯一的差异是 XSim 额外打印 `WARNING: file ../datafiles/activation.txt could not be opened`，这是 TB 试探备选文件名时产生的，iverilog 不打印。属外观问题，不影响判定。

正例（期望 PASS，两边都 PASS，errors=0）：

| 用例 | checks | cycles total |
| --- | ---: | ---: |
| sample 0/1/2，2026 命名（`input/weight/psum.txt`） | 64 | 8385 |
| sample 0/1/2，2026 命名，`+check_intermediate` | 420 | 9681 |
| sample 0/1/2，2025 命名（`activation_tile0`、`weight_itile0_otile0_kij*`、`out.txt`） | 64 | 8385 |
| sample 0，2025 命名，`+check_intermediate` | 420 | 9681 |
| sample 1，课程 README 命名（`activation.txt`） | 64 | 8385 |
| sample 0，所有文件 CRLF（含 `acc_address.txt`），`+check_intermediate` | 420 | 9681 |
| sample 0，2025 命名 CRLF | 64 | 8385 |
| sample 0，所有 `#` header 删除，`+check_intermediate` | 420 | 9681 |
| sample 0，`psum.txt` 换成 pre-ReLU 累加值（含负数） | 64 | 8385 |

## 6. 负例（期望 FAIL，两边都 FAIL，errors 相同）

| 用例 | errors | 说明 |
| --- | ---: | --- |
| `psum.txt` 第 8 个数据行 LSB 翻转 | 4 | 第 8 个输出：stage6 + relu + 两次读回 |
| 2025 `out.txt` 第 13 个数据行 bit40 翻转 | 4 | |
| `weight.txt` 第 41 个数据行 bit31 翻转（我的 golden 先确认会改变 5 个输出值） | 20 | |
| `input.txt` 第 15 个数据行 bit31 翻转（golden 确认改变 43 个输出值） | 36 | |
| `psum.txt` 截掉最后一行 | 5 | `FILE_ERROR expected output file too short/bad` + 第 16 个输出 |
| `psum.txt` 多一行 | 1 | `FILE_ERROR expected output file has extra data lines`（修复后完整显示） |
| 别的图的 `psum.txt`（sample 1） | 64 | |
| 别的图的 `out.txt`（sample 2，2025 命名） | 64 | |
| `psum.txt` 某行开头改成 `0102...` | 4 | `$sscanf %b` 读到 `010` 后停止 → 数值错 → FAIL（并非 FILE_ERROR，见风险 R7） |
| 缺 `psum.txt` / `input.txt` / `weight.txt` / `acc_address.txt` | 1 | 立即 `CORE_TB_FAIL reason=missing_...`，vvp 0.1 s 结束 |
| 2025 命名缺 `kij5` 文件 | 1 | `reason=missing_weight_file kij=5` |
| `datafiles/` 为空 | 1 | `reason=missing_activation_file` |
| `input.txt` + `activation.txt` 同时存在 | 1 | `reason=ambiguous_activation_file` |
| `psum.txt` + `out.txt` 同时存在 | 1 | `reason=ambiguous_expected_file` |
| `+check_intermediate` 但缺 `psum_kij.txt` | 325 | |

## 7. 变异测试（只在临时副本中，真实 RTL 未改；iverilog 课程流程）

| 变异 | 位置 | 默认模式 | `+check_intermediate` |
| --- | --- | --- | --- |
| M1 PE[2][7] 权重 bit0 翻转（只影响 1 个 PE） | `course_ws_array.v` | FAIL errors=8 | FAIL 52 |
| M2 交换输出列 0、1 | `corelet.v` pmem 写数据 | FAIL 60 | FAIL 204 |
| M3 SFU 累加跳过 kij4（每个输出的第 5 次 acc） | `corelet.v` | FAIL 52 | FAIL 78 |
| M4 关掉 ReLU | `corelet.v` | FAIL 32 | FAIL 32 |
| M5 写回 psum SRAM 的数据清零 | `corelet.v` | FAIL 48 | FAIL 64 |
| M6 激活按有符号解释（`ACT_UNSIGNED=0`） | `core.v` | FAIL 48 | FAIL 108 |
| M7 OFIFO 读指针不前进 | `course_ofifo.v` | FAIL 56 | FAIL 165 |

7/7 在默认模式（TA 实际运行的模式）下 FAIL，全部编译 rc=0、无卡死；缺文件的 FAIL 见第 6 节。修复前后两次运行结果完全相同。

## 8. 可移植性（Linux grader）

| 检查 | 结果 |
| --- | --- |
| `sim/filelist` | 10 行，全部 `../verilog/<name>.v`：相对路径、`/` 分隔、文件名大小写与实际文件逐字一致、LF 结尾、ASCII |
| TB 内文件名 | 全小写（`input.txt`、`weight.txt`、`psum.txt`、`out.txt`、`acc_address.txt` 等），`datafiles/` 中实际文件名一致 |
| 数据文件 | LF 与 CRLF 均通过（第 5 节）；header 有无均通过 |
| Verilog 源 | 7 个 RTL 文件为 CRLF（iverilog/XSim 均无问题）；修复后 `core_tb.v` 为纯 ASCII（原来注释里有 1 个 em dash） |
| Windows 专属假设 | 无：无绝对路径、无反斜杠、无 `$system`；数据目录相对 `sim/` |
| 模板式实例化（TA 若用自己的 TB） | 只按模板端口实例化 `core`（不连 `inst_relu`、不传 `psum_bw`）时，iverilog 默认编译通过且无 warning；`-Wall` 提示 `dangling input port 4 (inst_relu) floating`，仿真中 `inst_relu = z`（见风险 R4） |
| ieng6 包冒烟测试 | 解压到全新目录，严格按 [RUN_ON_IENG6.md](ieng6/RUN_ON_IENG6.md) 执行：全部输出与文档一致（[Z1 日志](logs/Z1_ieng6_zip_smoke.log)） |

## 9. 发现的问题与修复

| # | 问题 | 处理 | 修复前后 |
| --- | --- | --- | --- |
| B1 | `core_tb.v` `task file_error` 的 `what` 只有 `[8*40:1]`，41 字符的信息被截成 `xpected output file has extra data lines` | 改为 `[8*64:1]`（只改宽度） | 前：`FILE_ERROR xpected ...`；后：`FILE_ERROR expected output file has extra data lines`（iverilog 与 XSim 相同）。全量回归 verdict/errors/checks/cycles 0 差异 |
| B2 | `core_tb.v` 注释中 1 个非 ASCII 字符（em dash） | 改为 `-` | 纯 ASCII，Linux 工具更稳妥 |
| B3 | `make_submission.py` 用 `iverilog -g2001 -o compiled $(entries)`，不是课程的 `-c filelist`；README.txt 同样 | 改为 `iverilog -o compiled -c filelist` | 修复后 `SUBMISSION_PASS`，`iverilog.log` 记录的命令即课程命令 |
| D1 | 设计说明称"非二进制行 → FILE_ERROR"，实际只在行首不是 0/1 时才成立 | 未改代码（仍 FAIL）；记为风险 R7 | — |

没有改动任何架构或性能。cmd_core 回归保持通过（第 10 节 C14–C16）。

## 10. 今天运行的全部命令

| # | 命令（仓库根，除非注明） | 结果 | 日志 |
| --- | --- | --- | --- |
| C1 | `git checkout -b verify/part34-2026-11-03` | OK | — |
| C2 | `iverilog -V`；`vvp -V` | 10.1 (stable) (v10_1_1) | 第 1 节 |
| C3 | Python zipfile 提取 .docx 文本 | OK（226 段） | — |
| C4 | `python -B Part3_TB/make_submission.py --vivado-bin ...`（修复前） | SUBMISSION_PASS | [S0](logs/S0_make_submission.log) |
| C5 | （`sim/`）`iverilog -o compiled -c filelist`；`vvp compiled` | PASS，iverilog 输出 0 行 | [R1](logs/R1_regress_before.log) |
| C6 | （`sim/`）`iverilog -Wall` / `-g2001 -Wall` / `-g2005` | rc=0；`-Wall` 下 1 条 timescale warning | [I1](logs/I1_iverilog_compile_warnings.log) |
| C7 | `pytorch/python.exe -B docs/verify/2026-11-03/scripts/golden_tieback.py --torch` | GOLDEN_TIEBACK_PASS | [G1](logs/G1_golden_tieback.log)、[json](logs/golden_tieback.json) |
| C8 | `python -B docs/verify/2026-11-03/scripts/regress.py --hw <v34> --tag before --xsim-bin ... --mutations` | REGRESS_PASS（33 用例 + 7 变异） | [R1](logs/R1_regress_before.log) |
| C9 | 可移植性脚本（非 ASCII、filelist 大小写） | 发现 B2，其余 OK | 第 8 节 |
| C10 | 修改 `Part3_TB/core_tb.v`（B1、B2） | — | — |
| C11 | `make_submission.py`（修复后） | SUBMISSION_PASS | [S1](logs/S1_make_submission_after.log) |
| C12 | `regress.py --tag after --mutations` | REGRESS_PASS，前后 0 差异 | [regress_after](logs/project_regress/regress_after.log) |
| C13 | `python -B -m unittest discover -s Part4_Verification/tests -v` | **26/29**：3 项 `test_course_quartus_inputs`（Part5 预检）失败，与夜间 A1/C1 相同（Part5 配置未随新 corelet 端口更新） | [unittest](logs/project_regress/unittest.log) |
| C14 | `python -B Part2_RTL/run_checks.py --vivado-bin ...` | PART2_PASS | [part2_checks](logs/project_regress/part2_checks.log) |
| C15 | `python -B Part3_TB/run.py --manifest .../vgg-one-epoch/manifest.json ... --compare-padding-skip --check-performance --check-failure-paths`（cmd_core） | PASS | [part3_vgg](logs/project_regress/part3_vgg.log) |
| C16 | `python -B Part3_TB/run.py --numeric ... --check-failure-paths`（cmd_core） | PASS | [part3_numeric](logs/project_regress/part3_numeric.log) |
| C17 | `python -B Part4_Verification/scripts/run_template_tb.py --vivado-bin ...` | TEMPLATE_TB_PASS cases=22 | [template_tb](logs/project_regress/template_tb.log) |
| C18 | `python -B docs/verify/2026-11-03/scripts/stage_probe.py --hw <v34_after>` | 3 图 PASS + 计数 | [P1](logs/P1_stage_probe.json) |
| C19 | `make_submission.py`（B3 后） | SUBMISSION_PASS | [S2](logs/S2_make_submission_final.log) |
| C20 | `python -B docs/verify/2026-11-03/scripts/make_ieng6_zip.py --hw ... --out docs/verify/2026-11-03/ieng6/ece284_part34_ieng6.zip` | 57 个文件 | — |
| C21 | 解压 zip 并按 RUN_ON_IENG6.md 全流程运行 | 全部与文档一致 | [Z1](logs/Z1_ieng6_zip_smoke.log) |
| C22 | 模板式实例化编译（无 `inst_relu`） | 编译通过；`-Wall` 报 floating | 第 8 节 |
| C23 | `diff -u [-w] --strip-trailing-cr` 模板 vs 我们 | 见第 3 节 | [D1](logs/D1_core_tb_vs_template.diff) |

C14、C17 由项目脚本在本地生成了 `Part2_RTL/results/run-20261103T191909Z-1ff42e/`、`Part4_Verification/evidence/template-tb-20261103T192256Z-740026/`，**未提交**（控制台输出已在 `logs/project_regress/`）。

## 11. 剩余风险

| # | 风险 | 影响 | 建议 |
| --- | --- | --- | --- |
| R1 | **`psum.txt` 的含义**：课程 HW_Code6 中 `psum.txt` 是单个 kij 的 raw psum；我们是 16 行累加 + ReLU 结果。若 TA 的 `psum.txt` 是 raw psum（如 324 行），我们的 TB 会 FAIL（数值错 + extra lines） | 高 | 问 TA（Q2）；必要时让 TB 按行数识别 raw 格式 |
| R2 | TA 若用 2025 名字放入 `activation.txt`（不删我们的 `input.txt`）→ `ambiguous_activation_file` FAIL（正例也会 FAIL） | 中 | 问 TA 用什么文件名（Q1）；按答案只保留一种名字 |
| R3 | TA 若清空 `datafiles/` 只放 3 个文件，会缺 `acc_address.txt` → `missing_acc_address_file` FAIL | 中 | 建议（未做，属设计选择）：缺失时由 TB 按 `kij*36+(oi+ki)*6+(oj+kj)` 自行生成地址 |
| R4 | 额外端口 `inst_relu`：TA 若用自己的 TB 实例化我们的 `core`，该端口悬空为 `z`；按 RTL 推断（未仿真）负数 lane 的 `sfp_out` 会变成 X | 中（取决于 TA 是否只换数据） | 问 TA（Q4） |
| R5 | Linux + iverilog 10.2 尚未实测（本机为 Windows + 10.1.1） | 中 | 按 RUN_ON_IENG6.md 在 ieng6 跑一遍 |
| R6 | 2026 模板未发布，文件名/格式/inst 位定义可能变化 | 中 | 发布后 diff 适配 |
| R7 | 形如 `0102…` 的行被解析成较短数值而非 FILE_ERROR（仍 FAIL） | 低 | 可在 `read_line_vec` 中检查整行字符 |
| R8 | 位序：notebook 与 `wk7/hw1/activation.txt` 的 header 写法不一致 | 低–中 | 问 TA（Q3） |
| R9 | Part5 配置未随新 corelet 端口更新（unittest 3 项失败） | Part5 范围 | Part5 任务处理 |
| R10 | `psum_bw=32` 未做功能验证 | 低 | 只交 16 bit 即可 |
| R11 | 阵列未流水化：69.6% 周期在等结果 | 只影响性能 | Part6 |
| R12 | 模板 header 禁止传播：zip 与仓库须保持 private | 合规 | 只拷到自己的 ieng6 账号 |

## 12. 需要问 TA 的问题

1. 2026 年的 `core_tb.v` 模板何时发布？和 2025 版有哪些不同（文件名、header 行数、inst 位定义）？评分时 TA 会把哪些文件名放进 `datafiles/`：`input.txt/weight.txt/psum.txt`，还是 2025 的 `activation_tile0.txt/weight_itile0_otile0_kij*.txt/out.txt`？会覆盖同名文件，还是清空目录？`acc_address.txt` 由谁提供？
2. Part4 的 `psum.txt` 应该是：(a) 累加 + ReLU 后的 16 个输出（我们目前的做法），(b) 累加后、ReLU 前，还是 (c) 像 HW_Code6 那样的每个 kij 的 raw psum？行数和顺序是什么？
3. 位序：每行 MSB 在左，row7…row0（激活/权重）、col7…col0（psum），row/col 0 在 LSB，与 HW_Code6 notebook 一致，对吗？`weight.txt` 若为单文件，是否按 kij 主序、每 kij 8 行（行 = 输出通道）？
4. `core` 能否比模板多一个控制位（`inst_relu`，作为 stage 7 的 ReLU 选择）？TA 会用我们的 `core_tb.v`，还是用自己的 TB 实例化我们的 `core`？
5. 评分机器上的 iverilog 版本，以及命令是否就是在 `sim/` 下运行 `iverilog -o compiled -c filelist` + `vvp compiled`？

## 13. 交付物

- 本报告；脚本 [scripts/](scripts/)（golden_tieback、regress、stage_probe、make_ieng6_zip）；日志 [logs/](logs/)
- ieng6 包：[ieng6/ece284_part34_ieng6.zip](ieng6/ece284_part34_ieng6.zip) + [ieng6/RUN_ON_IENG6.md](ieng6/RUN_ON_IENG6.md)（zip 内也有一份）
- 代码改动：`Part3_TB/core_tb.v`（B1、B2）、`Part3_TB/make_submission.py`（B3）
