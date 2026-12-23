> 本文为历史实验报告。文中的频率、功耗和资源属于 16-bit psum 版本，只作存档，不再作为基准。本文的设计是没有流水的初版 A，换成 32-bit 后为 96.79 MHz、170.89 mW、5,749 LE。现在的单核基准是流水线版，见 [Part4 FPGA](../../../Part4_FPGA/README.md)。

# Part5 FPGA 报告 · 2026-11-03（ieng6）

分支 `part5/ieng6-2026-11-03`（从 `verify/part34-2026-11-03` @ `e8c3e61` 创建），已在本地commit，未push。
所有数字均来自今天在ieng6上生成的报告；没有实测的项写 TBD。Quartus run ID 用的是UTC时间
（`run-20261104T041133Z-41eec2`，对应本地 2026-11-03 20:11 PST）。

## 0. 结论（可直接用于报告/展示）

| 项目 | 数值 | 来源 |
| --- | --- | --- |
| 工具 / 器件 | Quartus Prime **19.1.0 Build 670 SJ Lite**；Cyclone IV GX **EP4CGX150DF31I7AD**；top = `corelet` | [flow.rpt](../../../Part4_FPGA/results/run-20261104T041133Z-41eec2/reports/course_corelet.flow.rpt) |
| 流程 | Analysis & Synthesis / Fitter / Assembler / Timing Analyzer / Power Analyzer 全部 successful，**0 errors** | 同上；[compile.log](../../../Part4_FPGA/results/run-20261104T041133Z-41eec2/reports/compile.log) |
| **slow corner Fmax** | **98.16 MHz**（Slow 1200mV 100C Model，Restricted Fmax 98.16 MHz） | [sta.summary / excerpts](../../../Part4_FPGA/results/run-20261104T041133Z-41eec2/reports/report_excerpts.txt) |
| 其他model | Slow 1200mV -40C：108.61 MHz；Fast 1200mV -40C：Quartus不出Fmax面板（setup slack 13.448 ns） | 同上 |
| 20 ns约束下 worst slack | setup 9.813 ns（Slow 100C）/ hold 0.166 ns（Fast -40C），TNS全为0；unconstrained paths全为0 | Multicorner Timing Analysis Summary |
| **功耗（20%输入活动率）** | **Total thermal 163.87 mW** = core dynamic 34.96 mW + core static 118.87 mW + I/O 10.04 mW | [pow.summary](../../../Part4_FPGA/results/run-20261104T041133Z-41eec2/reports/course_corelet.pow.summary) |
| 功耗置信度 | Low: user provided insufficient toggle rate data（vectorless估计，无仿真activity文件） | Power Analyzer Summary |
| 资源 | 4,743 / 149,760 LE（3%），combinational 4,517，registers 2,259，memory bits 0，Embedded Multiplier 9-bit 0，PLL 0，pins 1（clk）+ 453 virtual pins | [fit.summary](../../../Part4_FPGA/results/run-20261104T041133Z-41eec2/reports/course_corelet.fit.summary) |

汇总：[summary.md](../../../Part4_FPGA/results/run-20261104T041133Z-41eec2/summary.md) · [summary.json](../../../Part4_FPGA/results/run-20261104T041133Z-41eec2/summary.json)

## 1. Step 0：真实评分环境（ieng6, Icarus Verilog 10.2）sanity check

用当前HEAD重新组装提交目录（`Part3_TB/make_submission.py`），用
`docs/verify/2026-11-03/scripts/make_ieng6_zip.py` 打包（57项），解包后逐个 `cmp` 确认 `hardware/verilog/` 下
10个 `.v` 与仓库 `Part2_RTL/rtl` + `Part3_TB/core_tb.v` 完全一致（[sha256](step0_iverilog102/verilog.sha256)）。
随后在 `hardware/sim/` 按课程流程运行。结果与 [RUN_ON_IENG6.md](../../verify/2026-11-03/ieng6/RUN_ON_IENG6.md) 的期望逐行一致：

| 运行 | 命令 | 结果 | 日志 |
| --- | --- | --- | --- |
| 版本 | `/usr/bin/iverilog -V` | Icarus Verilog version 10.2 (stable) | [iv_version.txt](step0_iverilog102/iv_version.txt) |
| 编译 | `iverilog -o compiled -c filelist` | rc=0，**无任何输出**（无warning） | [iverilog_compile.log](step0_iverilog102/iverilog_compile.log)（0字节） |
| sample 0 | `vvp compiled` | **PASS** `CORE_TB_PASS errors=0 checks=64`，16行 Data matched，`CORE_TB_CYCLES total=8385` | [sample0.log](step0_iverilog102/sample0.log) |
| sample 0 全中间检查 | `vvp compiled +check_intermediate` | **PASS** `errors=0 checks=420`，`total=9681` | [log](step0_iverilog102/sample0_intermediate.log) |
| sample 1（整目录替换） | `vvp compiled` | **PASS** `errors=0 checks=64` | [log](step0_iverilog102/sample1.log) |
| sample 2（整目录替换） | `vvp compiled` | **PASS** `errors=0 checks=64` | [log](step0_iverilog102/sample2.log) |
| sample 2（TA式同名覆盖3个文件） | `vvp compiled` | **PASS** `errors=0 checks=64` | [log](step0_iverilog102/sample2_dropin.log) |
| 2025命名（activation_tile0/weight_*kij*/out.txt） | `vvp compiled` | **PASS** `errors=0 checks=64` | [log](step0_iverilog102/sample0_2025names.log) |
| 负例：psum.txt翻转1位 | `vvp compiled` | **FAIL（符合预期）** ` 8-th output featuremap Data ERROR!!`，`CORE_TB_FAIL errors=4 checks=64` | [log](step0_iverilog102/neg_bad_psum.log) |
| 负例：另一张图的psum | `vvp compiled` | **FAIL（符合预期）** `CORE_TB_FAIL errors=64 checks=64` | [log](step0_iverilog102/neg_other_image_psum.log) |
| 负例：缺psum.txt | `vvp compiled` | **FAIL（符合预期）** `CORE_TB_FAIL errors=1 reason=missing_expected_file`，立即退出 | [log](step0_iverilog102/neg_missing_psum.log) |

结论：评分环境（iverilog 10.2）下Part3/4无问题，因此继续做Part5。`make_submission.py` 中的XSim部分在ieng6上未运行（没有 `xvlog`，脚本在组装完成后输出 `SUBMISSION_FAIL tool not found: xvlog`），XSim结果仍以 [VERIFY_REPORT](../../verify/2026-11-03/VERIFY_REPORT.md) 为准。

## 2. 改了什么

**重要发现：** 任务描述里的 `Part5_FPGA/config/compile.tcl`、`corelet.sdc`、`Part5_FPGA/scripts/prepare_course_quartus.py`，
以及29项单元测试套件（`Part4_Verification/tests/`），都**不在git里**：所有分支和历史中都没有，本clone的
`Part5_FPGA/` 只有一个1行README。它们只存在于Windows工作副本（日志中的路径是 `F:\projects\...`）。因此本次在ieng6上
参考旧ieng6运行（只读）`~/ece284-corelet-reset0-20261014-a69562d2/compile.tcl`、`corelet.sdc` 和
`~/ece284-corelet-powerpins-20261017-b260769a/`（逐位POWER赋值的经验），针对新corelet**重新编写**。
旧运行的任何数字都没有混入本次结果。

| 文件 | 内容 |
| --- | --- |
| `Part5_FPGA/scripts/prepare_course_quartus.py`（新） | 从 `Part2_RTL/rtl/corelet.v` 的ANSI header**自动推导**端口：parameter表达式宽度（`[bw*row-1:0]`、`[psum_bw*col-1:0]`）用模块parameter默认值通过受限AST求值，不手工维护端口表。RTL文件集合取自 `Part2_RTL/filelists/corelet.f`。同时校验config：part必须恰为EP4CGX150DF31I7AD、19.1版本门禁、`NUM_PARALLEL_PROCESSORS` ≤4、禁止POWER赋值用通配符、SDC为20.000 ns时钟且input/output的min/max delay齐全。输出 `Part5_FPGA/work/run-*/`（git-ignored），含 rtl/、compile.tcl、corelet.sdc、ports.tcl、manifest.json（sha256） |
| `Part5_FPGA/config/compile.tcl`（新） | 基于旧版：版本/part/family检查、assignment名检查、`set_parameter`、virtual pin、逐位20% toggle（reset 0/0）、multicorner STA、`execute_flow -compile`，并检查4个rpt非空。文件中不出现任何端口名，全部来自生成的 `ports.tcl` |
| `Part5_FPGA/config/corelet.sdc`（新） | `create_clock -name corelet_clk -period 20.000 [get_ports {clk}]`（沿用20 ns预算，课程未规定时钟）、`derive_clock_uncertainty`、所有非时钟端口 2 ns max / 0 ns min 的input/output delay；端口占位符由脚本从RTL填入 |
| `Part5_FPGA/config/reg2reg_sta.tcl`（新） | 补充视图：在同一post-fit数据库上把所有virtual-pin路径设为false path，再出reg-to-reg Fmax（不替代官方sta.rpt） |
| `Part5_FPGA/scripts/summarize_quartus.py`（新） | 从报告表格**原样复制**数值到 summary.json/summary.md；复制 `*.summary`、flow.rpt、关键表格摘录、全部warning |
| `Part5_FPGA/tests/test_prepare_course_quartus.py`（新） | 15项测试：端口推导、参数宽度、新增端口自动出现、inout/缺reset被拒、缺input min/output max被拒、时钟周期被改被拒、part后缀替换被拒、19.1门禁、线程上限、通配符POWER被拒、包内容/manifest/拒绝重用、报告解析 |
| `Part5_FPGA/.gitignore`（新） | `work/` |
| 文档 | `Part5_FPGA/README.md`、`README.md` 状态表、`PROJECT_STATUS.md`、`docs/REQUIREMENTS_MATRIX.md` |

**没有修改Part2 RTL**：Quartus没有发现综合问题（Analysis & Synthesis 0 warnings），所以不需要重跑Part3/4回归。

关于“29项测试全部通过”：29项套件不在本仓库，**在ieng6上无法运行，也就无法确认**。原来失败的3项Part5预检
（missing input min delay、part suffix substitution 等）的语义已在新的15项测试中覆盖，15/15通过。
你在Windows上pull本分支时，这些路径（`Part5_FPGA/config/`、`scripts/`）可能和Windows上的未跟踪文件冲突，git会拒绝覆盖。
请先备份或比对Windows版本，再决定保留哪一份。另外，Windows版的 `Part4_Verification/tests/test_course_quartus_inputs.py`
依赖旧的 `prepare_course_quartus` 接口，需要改为调用新脚本，或者删除（由 `Part5_FPGA/tests` 代替）。

## 3. 运行的命令与PASS/FAIL

Python：ieng6的 `/usr/bin/python3` 是3.6.8，仓库脚本需要≥3.7（`from __future__ import annotations`、`text=True`），
因此使用 `/software/Python/python-3.11.3/bin/python3.11`（下表记为 `$PY`）。

| # | 命令 | 结果 |
| --- | --- | --- |
| 1 | `quota -s`（开始） | 972M / 5120M |
| 2 | `python3 -B Part3_TB/make_submission.py ...` | FAIL：Python 3.6 SyntaxError，改用 `$PY` |
| 3 | `$PY -B Part3_TB/make_submission.py --out-root <scratch>/sub` | 组装完成；随后 `SUBMISSION_FAIL tool not found: xvlog`（ieng6没有Vivado，符合预期） |
| 4 | `$PY -B docs/verify/2026-11-03/scripts/make_ieng6_zip.py --hw .../hardware --out <scratch>/pkg.zip` | PASS（57 entries） |
| 5 | `cmp` 包内10个 `.v` 与仓库源文件 | PASS（全部相同） |
| 6 | `iverilog -o compiled -c filelist`；9次 `vvp compiled ...` | PASS（见第1节，6正3负均符合预期） |
| 7 | `git checkout -b part5/ieng6-2026-11-03` | PASS |
| 8 | `$PY -B -m Part5_FPGA.scripts.prepare_course_quartus --check-only` | PASS：`virtual=453 toggle20=195 inactive=1 rtl=6` |
| 9 | `$PY -B -m unittest -v Part5_FPGA.tests.test_prepare_course_quartus` | PASS 15/15（第一次用 `unittest discover` 时因namespace package报ImportError，改为按模块运行） |
| 10 | `$PY -B -m Part5_FPGA.scripts.prepare_course_quartus` | PASS → `Part5_FPGA/work/run-20261104T041133Z-41eec2` |
| 11 | `cd <pkg> && nohup /software/quartus-lite/quartus/bin/quartus_sh -t compile.tcl > compile.log 2>&1`（后台，单个编译，4线程） | PASS：exit 0，04:11:39Z–04:13:33Z（1分54秒）；`COURSE_SETTINGS_ACCEPTED`，全部18个assignment名OK |
| 12 | `quartus_sta -t reg2reg_sta.tcl`（第1次） | FAIL：调用 `get_available_operating_conditions` 前未建timing netlist（脚本bug，非设计问题） |
| 13 | 同上（第2次） | FAIL：应使用 `foreach_in_collection` |
| 14 | 同上（第3次） | PASS：0 errors, 0 warnings |
| 15 | `$PY -B -m Part5_FPGA.scripts.summarize_quartus Part5_FPGA/work/run-20261104T041133Z-41eec2` | PASS → `Part5_FPGA/results/run-20261104T041133Z-41eec2/` |
| 16 | `quota -s`（Quartus后） | 996M / 5120M（work包24 MB，results 0.3 MB） |

没有调用 `prep`，Quartus 19.1按完整路径直接运行即可。

## 4. 时序细节

| Timing model（名称取自报告） | Fmax | Restricted Fmax | Setup slack | Hold slack | Min pulse width slack |
| --- | --- | --- | --- | --- | --- |
| **Slow 1200mV 100C Model**（最慢） | **98.16 MHz** | **98.16 MHz** | 9.813 ns | 0.396 ns | 9.733 ns |
| Slow 1200mV -40C Model | 108.61 MHz | 108.61 MHz | 10.793 ns | 0.325 ns | 9.726 ns |
| Fast 1200mV -40C Model | 无Fmax面板 | — | 13.448 ns | 0.166 ns | 9.484 ns |

这是工业级器件（I7），slow corner是 **100C**（不是商业级常见的85C）。另有一个 -40C slow model。

最差路径（Slow 100C）：`course_ofifo:u_ofifo|read_ptr → pmem_d[118]`，data delay 4.685 ns，clock skew −3.482 ns。
这是 register → corelet输出端口（virtual pin，2 ns output delay）路径，skew来自时钟树延迟，而外部端口按理想时钟建模。
也就是说，官方Fmax包含了corelet边界上的I/O预算假设。

补充视图（同一数据库，切断全部virtual-pin路径，[reg2reg](../../../Part4_FPGA/results/run-20261104T041133Z-41eec2/reports/reg2reg/)）：
reg-to-reg Fmax 为 113.61 MHz（Slow 100C）、130.06 MHz（Slow -40C）、237.93 MHz（Fast -40C）。
最差路径是PE内MAC链：`rows[4].cols[4].pe|act_out[1] → rows[4].cols[5].pe|psum_out[8]`。

说明：Fitter只按20 ns约束优化，约束更紧时报告的Fmax**可能**不同，这一点**未测（TBD）**，不能据此宣称更高频率。

## 5. 功耗细节（20% input activity）

- 设置（取自 Power Analyzer Settings）：Default Power Input I/O Toggle Rate 20.0%；Default Power Toggle Rate 12.5%（默认值，
  只对没有其他来源的节点生效）；Use vectorless estimation On；Use Input Files Off；Device Power Characteristics TYPICAL；
  ambient 25 °C，自动计算的junction温度 25.9 °C；Board model None。
- 赋值方式：195个输入位逐位设置 `POWER_TOGGLE_RATE_PERCENTAGE 20` 和 `POWER_STATIC_PROBABILITY 0.5`。20%指每个
  `corelet_clk` 周期0.2次翻转，即50 MHz下10 Mtransitions/s，不是占空比。`reset` 设为0/0。`clk` 由SDC给定（100 Mtransitions/s）。
- 报告核对（Signal Activities）：167位来源为 "Node assignment"，10.000 Mtransitions/s，static probability 0.500。
  其余28位 `inst[3..5]`、`inst[7..16]`、`inst[18..32]` 被Warning 215008忽略：它们是core.v使用的SRAM控制位和未用指令位，
  corelet内部不读取，综合后已删除，不影响功耗。
- Confidence Metric：169个信号的toggle来自node/clock assignment，8,487个（98.0%）来自vectorless估计，所以confidence为Low。
  这是20%输入活动率方法本身的性质，没有仿真activity文件。
- 分块（Thermal Power Dissipation by Block Type，total）：Combinational cell 12.33 mW，Clock control block 11.85 mW，
  Register cell 10.79 mW，I/O 2.50 mW（见 report_excerpts.txt）。
- 功耗以core static为主（118.87 mW）。static是大器件（150K LE）的固有漏电，与设计规模基本无关。

## 6. Warnings 及处理

| 阶段 | Message | 处理 |
| --- | --- | --- |
| map | 0 warnings（无inferred latch、无截断警告） | — |
| fit | Critical Warning 169085：1个pin（`clk`）没有确切位置；Warning 15714、169177：I/O assignment不完整 / 2.5–3.3 V接口提示 | 保留：这是只做corelet的fit，没有板级pinout，由Fitter自行放置唯一的时钟pin |
| fit | Warning 292013：LogicLock需订阅 | Lite版提示，未使用LogicLock |
| sta | 0 warnings；Unconstrained clocks/ports/paths 全为0；所有 `get_ports` 均匹配（无"could not be matched"） | — |
| pow | Warning 215007 + 28 × 215008：未用 `inst` 位的toggle赋值被忽略 | 预期内，见第5节 |
| pow | Warning 215044：未选board thermal model | 保留，使用默认热模型 |

旧run（2026-10）中的168条 Critical Warning 136017（通配符POWER赋值被忽略），本次因逐位赋值已**不再出现**。

## 7. 报告/展示中Part5应该怎么写

- 写法：“corelet（不含SRAM：L0 + 8×8 WS PE阵列 + OFIFO + SFU）在 Cyclone IV GX EP4CGX150DF31I7AD 上用 Quartus Prime 19.1 完成
  综合和布局布线，0 errors。slow corner（Slow 1200mV 100C）下 Fmax = **98.16 MHz**。在20%输入toggle rate下，功耗 total thermal
  = **163.87 mW**（core dynamic 34.96 mW、core static 118.87 mW、I/O 10.04 mW）。资源为 4,743 LE（3%）、2,259 registers，
  不使用M9K和DSP（4-bit乘法由Quartus映射到LE）。”
- 需要注明的方法学：
  1. 宽总线端口设为virtual pin（只有clk是物理pin）；I/O按2 ns/0 ns预算约束，最差路径位于corelet→pmem_d输出边界。
  2. 20%是toggle rate（每周期0.2次翻转），逐位作用于全部数据/指令输入，reset不翻转；内部节点为vectorless传播，confidence Low。
  3. static功耗主要来自器件本身。比较不同设计时，core dynamic（34.96 mW）更能反映设计差异。
- 可以作为补充提到：reg-to-reg Fmax 113.61 MHz（Slow 100C），关键路径是PE MAC链。
- 不要写：更紧约束下的Fmax（TBD），也不要写板级实测功耗或频率（没有做）。不要沿用 `~/ece284-corelet-*` 旧corelet运行的任何数字。
- Part6 Alpha若改动RTL，需要用同一流程（`prepare_course_quartus` → `compile.tcl` → `summarize_quartus`）重跑，才能做同口径对比。
