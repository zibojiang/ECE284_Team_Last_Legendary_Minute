# 夜间工作报告 · 2026-11-02 → 11-03

分支：`overnight/2026-11-02`（从 `part6` @ `19a3b12` 创建，**未push**，未动 `main`，未改写历史，未stash/reset任何未提交内容）。
过程记录：[PROGRESS.md](PROGRESS.md) · 任务原文：[TASK.md](TASK.md) · 审计：[AUDIT.md](AUDIT.md) · 设计说明：[PART3_DESIGN.md](PART3_DESIGN.md)

所有数字均来自今晚实际运行（附日志链接）；标注"历史"的除外。

## 1. 一句话结论

**Part3/Part4 的最大评分缺口已补上：** 新的模板接口 `core`/`corelet` + 填完全部占位的课程 `core_tb.v`，七个阶段（含 SFU 累加写回、ReLU 写回），3 张真实图 × 两种文件命名全部零 mismatch，错误 psum / 错误 weight / 截断 psum 全部 FAIL；提交目录式 `sim/filelist`（相对路径）可从自己的 `sim/` 直接跑。原命令总线设计保留并回归通过。Part1 指标今晚复测一致。

## 2. 各 Part 状态（before → after）

| Part | 之前 | 现在 | 证据 |
| --- | --- | --- | --- |
| 1 VGGnet | 声称 test 91.79% / val 91.96%，误差<1e-5 | **复测一致**：test 9179/10000=91.79%，val 4598/5000=91.96%；features.27 = QuantConv2d 8→8，features.28 = Identity（BN已去）；28个4-bit量化器；sample0 prehook 恢复误差 3.15e-7。缺 notebook PDF | [rechecks/overnight-20261102](../../../Part1_VGGnet/artifacts/rechecks/overnight-20261102/) |
| 2 RTL | 命令总线 core，不兼容模板 | 模板接口 `core`/`corelet`（`inst[33:0]` + 1个额外位 `inst_relu`），复用已验证 L0/8×8 PE/OFIFO/SFU/HW7 SRAM；corelet 不含 SRAM；Verilog-2001 编译展开通过。旧设计更名 `cmd_core`/`cmd_corelet`，回归 PASS | [run_checks after](after/part2_checks.log) → `Part2_RTL/results/run-20261103T072119Z-1d9b81` |
| 3 TB | 只有自定义功能TB；模板适配🟡 | `Part3_TB/core_tb.v` = 模板（保留教授header），全部 `...` 已填，七阶段 + 读回 + 错误计数 + `CORE_TB_PASS/FAIL` 标记 | [core_tb.v](../../../Part3_TB/core_tb.v) |
| 4 Verification | 自定义格式 3 图零mismatch | 模板格式向量（2026命名 `input/weight/psum.txt` 与 2025命名 `activation_tile0/weight_itile0_otile0_kij*/out.txt`）+ manifest/SHA256；独立纯 Python golden 并与 Part1 三份 PyTorch 导出逐值交叉核对；每图 420 项检查（324 raw psum + 累加 + ReLU + 写回读回）零 mismatch | [template-tb 证据](../../../Part4_Verification/evidence/) |
| 5 FPGA | 输入包可生成，需重新综合 | **未动（按要求）**。新 corelet 端口与 Part5 SDC/Tcl 不一致 → 3 项 Part5 预检单元测试失败（正确地报告"配置过期"） | [after/unittest.log](after/unittest.log) |
| 6 Alpha / 7 Report | — | 未动；见第 7、8 节建议 | — |

## 3. 关键设计决定（详见 PART3_DESIGN.md）

- 模板强制模块名 `core`/`corelet`，所以新设计占用这两个名字；原命令总线设计只改模块名为 `cmd_core`/`cmd_corelet`（`diff --strip-trailing-cr` 确认逻辑未变）。它还**不是**新 core 之上的 wrapper（模板 core 没有 psum 读出口），做板级 host 接口时需要再做。
- `inst[33:0]` 与模板完全一致；额外 1 位 `inst_relu`（stage 7 的 ReLU 选择），TB 中和其他 inst 位一样打一拍寄存。ififo 位忽略；l0_rd 接受但无作用。
- 时序：SRAM 与 `acc/ofifo_rd` 在 inst 后一个沿生效；`l0_wr/load/execute` 在 corelet 内再打一拍，与 HW7 读延迟对齐（一条指令里"读 xmem + l0_wr"即可）。`A_xmem[10]` 区分写 L0 的权重槽还是激活寄存器。
- 阵列一次处理一个 activation 向量（约17拍，不流水），OFIFO 深度2，所以 TB 对每个 nij 交错执行 stage 3→4→5，并在 negedge 等 `ofifo_valid`（不假设固定延迟）。
- psum SRAM 映射：raw `kij*36+nij`，累加 `512+onij`，ReLU `768+onij`。
- **psum_bw=16 足够**：|单kij psum| ≤ 8×15×8 = 960，|累加| ≤ 9×960 = 8640 < 32767；今晚实测每图 max |psum| = 225/302/200。阵列/OFIFO 保持已验证的 signed-32，写 psum SRAM 时截断（无损）。`psum_bw` 为参数（2..32）。
- 位序（需向 TA/2026 模板确认）：每行 MSB 在左，row7…row0 / col7…col0，row/col 0 在最低位。
- `psum.txt`/`out.txt` = 最终 ReLU 输出；若期望文件含负数 lane，则视为未 ReLU 的累加值，在 stage 6 比较。
- 文件名（审查后修订）：每个角色只允许存在一个可接受的名字——activation `input.txt|activation.txt|activation_tile0.txt`，weight `weight.txt|weight_itile0_otile0_kij0..8.txt`，expected `psum.txt|out.txt`；同一角色出现两个名字就直接 `CORE_TB_FAIL reason=ambiguous_...`，**绝不静默忽略 TA 放进来的文件**。`#` 开头的行与空行一律跳过（表头行数不限，CRLF 可）。提交目录 `datafiles/` 用 Part4 命名 `input.txt/weight.txt/psum.txt`，2025 命名一份放 `datafiles_2025_names/`。
- **模板 header 写明不得传播：仓库必须保持 private**；`core_tb.v` 与提交目录不要放到任何公开位置。

## 4. 改动的文件

新增：
- `Part2_RTL/rtl/core.v`、`corelet.v`（重写为模板接口版本）；`cmd_core.v`、`cmd_corelet.v`（旧设计改名）
- `Part2_RTL/filelists/cmd_core.f`、`cmd_corelet.f`（`core.f`/`corelet.f` 内容不变，现在指向新设计）
- `Part3_TB/core_tb.v`、`Part3_TB/make_submission.py`
- `Part4_Verification/scripts/gen_template_vectors.py`、`run_template_tb.py`；`Part4_Verification/vectors/course-template-best/`
- 证据：`Part4_Verification/evidence/template-tb-*`、`submission-*`；`Part2_RTL/results/run-20261103T*`；`Part1_VGGnet/artifacts/rechecks/overnight-20261102/`；`docs/overnight/2026-11-02/`
修改：
- `Part2_RTL/rtl/course_sram.v`（参数错误分支 `$fatal` → `$display`+`$finish`，Verilog-2001）
- `Part2_RTL/run_checks.py`（指向 cmd_* 并新增模板 core/corelet 无 `--sv` 编译展开）、`Part2_RTL/scripts/prepare_part1_vectors.py`（DEFAULT_SOURCE 指向改名后的 `notebook_runs/20261031`，hash 相同）
- `Part2_RTL/tb/tb_part2_integration.sv`、`Part3_TB/tb/tb_course_vgg.sv`、`tb_course_numeric.sv`、`Part3_TB/filelists/*.f`（实例化 `cmd_core`）
- README：根 `README.md`、`PROJECT_STATUS.md`、`docs/REQUIREMENTS_MATRIX.md`、Part1/2/3/4 README

提交说明：Part2–4 原本整体是 untracked，提交时只按路径加入了我新建/修改的文件以及让分支可自行编译所需的 RTL/filelist；`ece284fa25-main/`、.docx、数据集、checkpoint、`work/` 均未加入。

## 5. 运行过的命令与结果

| # | 命令（仓库根） | 结果 | 日志 |
| --- | --- | --- | --- |
| B1 | `python -B -m unittest discover -s Part4_Verification/tests -v`（改动前） | PASS 29/29 | [baseline/unittest.log](baseline/unittest.log) |
| B2 | `python -B Part2_RTL/run_checks.py --vivado-bin ...`（改动前） | **FAIL（原有问题）**：Part1 导出目录改名导致找不到 | [baseline/part2_checks.log](baseline/part2_checks.log) |
| B3 | 同上加 `--source-dir Part1_VGGnet/artifacts/notebook_runs/20261031` | PASS | [baseline/part2_checks_sourcedir.log](baseline/part2_checks_sourcedir.log) |
| B4 | `Part3_TB/run.py --manifest ...vgg-one-epoch... --compare-padding-skip --check-performance --check-failure-paths` | PASS | [baseline/part3_vgg.log](baseline/part3_vgg.log) |
| B5 | `Part3_TB/run.py --numeric --check-failure-paths` | PASS | [baseline/part3_numeric.log](baseline/part3_numeric.log) |
| P1 | `evaluate --split validation` / `--split test`（pytorch env，Part1_VGGnet 下） | 91.96% / 91.79% | [rechecks](../../../Part1_VGGnet/artifacts/rechecks/overnight-20261102/) |
| P2 | `export_layer --split validation --sample-index 0` | 误差 3.15e-7 < 1e-5 PASS | 同上 `export-sample0/manifest.json` |
| P3 | 模型结构检查（strict load + 打印 features.25–31） | PASS | 同上 `structure.txt` |
| G1 | `python -B Part4_Verification/scripts/gen_template_vectors.py` | GENERATOR_PASS 3 图（交叉核对全部通过） | [vectors manifest](../../../Part4_Verification/vectors/course-template-best/manifest.json) |
| T1 | `python -B Part4_Verification/scripts/run_template_tb.py --vivado-bin ...` | TEMPLATE_TB_PASS 14/14 符合预期 | [template-tb-20261103T071821Z-3d9544](../../../Part4_Verification/evidence/template-tb-20261103T071821Z-3d9544/summary.json) |
| S1 | `python -B Part3_TB/make_submission.py --vivado-bin ...` | SUBMISSION_PASS（正例 PASS，坏 psum FAIL；iverilog 未安装未跑） | [submission-20261103T071952Z-f55e61](../../../Part4_Verification/evidence/submission-20261103T071952Z-f55e61/) |
| A1 | 改动后 `unittest discover` | 26/29：3 项 `test_course_quartus_inputs`（Part5 预检）失败，原因是 corelet 端口已变而 Part5 配置未同步（今晚不动 Part5） | [after/unittest.log](after/unittest.log) |
| A2 | 改动后 `Part2_RTL/run_checks.py`（默认 source，已修正路径） | PASS，含新增"模板 core/corelet Verilog-2001 编译展开" | [after/part2_checks.log](after/part2_checks.log) → `Part2_RTL/results/run-20261103T072119Z-1d9b81` |
| A3 | 改动后 Part3 vgg（cmd_core） | PASS | [after/part3_vgg.log](after/part3_vgg.log) |
| A4 | 改动后 Part3 numeric（cmd_core） | PASS | [after/part3_numeric.log](after/part3_numeric.log) |
| A5 | 改动后 `run_template_tb.py` | TEMPLATE_TB_PASS 14/14 | [template-tb-20261103T072500Z-3681d0](../../../Part4_Verification/evidence/template-tb-20261103T072500Z-3681d0/summary.json) |
| A6 | 改动后 `make_submission.py` | SUBMISSION_PASS | [after/submission.log](after/submission.log) |
| R1 | 独立子代理审查（fresh clone 复跑 + 向量重生成比对） | clone 中 14/14、SUBMISSION_PASS、60 个向量文件 SHA256 一致；1 个真 bug + 7 项风险，见第 6 节 | — |
| C1–C6 | 审查修复后全套：[after2/run_after2.sh](after2/run_after2.sh) | unittest 26/29（同样 3 项 Part5 预检）、run_checks PASS（`run-20261103T074353Z-48cd61`）、Part3 vgg PASS、numeric PASS、**模板 TB 22/22**、**SUBMISSION_PASS（含 README 命名 drop-in PASS、坏 psum FAIL）** | [after2/status.txt](after2/status.txt) · [template-tb-20261103T074735Z-16597b](../../../Part4_Verification/evidence/template-tb-20261103T074735Z-16597b/summary.json) · [submission-20261103T074904Z-eee801](../../../Part4_Verification/evidence/submission-20261103T074904Z-eee801/) |

**最终有效结果以 C1–C6 为准**（审查修复之后）。

模板 TB 周期（XSim，`CORE_TB_CYCLES`，TA 默认模式）：stage 1–5 共 7951 拍，stage 6 累加 225 拍，stage 7 ReLU 80 拍，读回 129 拍，总 8385 拍。

## 6. 独立审查（子代理，fresh clone，scratch 目录）

审查对象：commit `3e0c1b4`。子代理从本地分支 clone 到 scratch 目录重跑：`run_template_tb.py` 14/14、`make_submission.py` PASS；从 Part1 导出重新生成的 60 个向量文件与 manifest 的 SHA256 逐字节一致。核对通过的点：累加对齐（j 读、j≥1 acc、9 次加、晚一拍写回）、HW7 读延迟与 decode 打拍、weight slot→lane 映射、reset 不动 SRAM、TB 在 posedge 后采样处 sfp 不变（无竞争）、16-bit 证明、`inst[33:0]` 与模板一致、HW7 SRAM 与课程文件一致、cmd_* 只改名。

发现与处理：

| # | 发现 | 处理 |
| --- | --- | --- |
| 1 | **真 bug（已复现）**：TA 按课程 README 命名放入 `activation.txt/weight.txt/psum.txt`（或只换 weight+psum）时，旧 TB 只认 `input.txt` 判断方案，于是读了我们自带的 2025 文件，**错误 psum 也 PASS** | 已修：按角色分别解析文件名，歧义直接 FAIL；提交目录改用 Part4 命名；新增 drop-in 正例（README 命名的另一张图 → PASS）、换入另一张图 psum → FAIL、两种歧义 → FAIL |
| 2 | 2026 weight.txt 布局是猜测（固定 3 行表头） | 已改为 `$fgets` 逐行读，任意 `#` 注释/空行跳过（含每个 kij 一行注释的格式）；顺序（kij 优先）仍需向 TA 确认 |
| 3 | iverilog 10.2 从未编译过（2-D net 数组、generate 内带初值的 signed wire） | 无法在本机解决（未安装）→ Needs Zibo |
| 4 | 负例太窄：单比特 weight 翻转可能对结果不可见（审查者找到一个 kij8 的例子） | 已修：独立 Python oracle 先确认每个损坏确实改变结果，再要求 TB FAIL；weight 损坏覆盖两个 kij，另加 activation 损坏 |
| 5 | 设计偏差：stage 3/4/5 按 nij 交错；busy 时的 execute 被静默丢弃 | 已在设计说明中写明；TB 用 watchdog 捕获；作为 Alpha（流水化）候选 |
| 6 | stage 6 的 "Data matched" 行里 ReLU 由 TB 计算 | 已在该行注明；硬件 ReLU 在 stage 7 与读回中检查 |
| 7 | `core.v` 参数检查文字不准（psum_bw 需为 4 的倍数） | 已改 |
| 8 | 生成器在仓库外 `--source-dir` 时崩溃；长 Windows 路径会让 XSim/copytree 失败 | 生成器已修；长路径为工具限制，记入风险 |

修复后重跑见 [after2/](after2/)。

## 7. Needs Zibo（只有你能做的）

1. **安装 Icarus Verilog**（TA 用 iverilog 10.2 编译 `filelist`）。我没有安装任何工具。装好后跑 `run_template_tb.py` 与 `make_submission.py`（脚本发现 PATH 上的 `iverilog/vvp` 会自动一起跑）。
2. **Part5**：确认是否按第 8 节同步 Part5 配置并跑 Quartus 19.1（今晚按要求没动 Part5）。
3. **仓库保持 private**（模板衍生文件）；确认 GitHub 上的可见性。
4. 向 TA 确认：2026 模板文件名/格式、数据文件位序（row0 在 LSB 还是 MSB）、`psum.txt` 是 ReLU 后还是累加值、是否允许 core 多一个控制位（`inst_relu`）。
5. 决定分支如何合并：本分支在 `part6` 之上，包含之前未提交的大量 Part2–4 工作中被我修改的文件。

## 8. 未完成 / 从哪里继续

- **Part5（第一步）**：新 corelet 端口为 `clk, reset, inst[33:0], inst_relu, xmem_q[31:0], pmem_q[127:0], pmem_d[127:0], ofifo_valid, sfp_out[127:0]`。需要：(a) `Part5_FPGA/scripts/prepare_course_quartus.py::read_ports` 支持 `[psum_bw*col-1:0]` 这种参数表达式宽度（或改为数字宽度）；(b) `Part5_FPGA/config/corelet.sdc` 的 input/output delay 端口列表；(c) `Part5_FPGA/config/compile.tcl` 的 VIRTUAL_PIN 列表与 20% toggle-rate 列表（输入：`inst[*] inst_relu xmem_q[*] pmem_q[*]`；reset 维持 0 toggle）。然后 `python -m Part5_FPGA.scripts.prepare_course_quartus` 应恢复 29/29，再跑 `quartus_sh -t compile.tcl` 取 slow-corner Fmax 和功耗。
- iverilog 实测（见上）。
- 2026 模板发布后 diff 适配。
- `cmd_core` 改成新 core 之上的 host wrapper（板级演示用）。

## 9. Part6 Alpha 选项（按性价比排序）

| # | 方案 | 工作量 | 预期收益 |
| --- | --- | --- | --- |
| 1 | **阵列流水化执行**（每拍进一个 activation 向量，OFIFO 加深或边执行边读） | 中（2–4 天） | 高：stage 1–5 的 7951 拍预计可降一个数量级（需实测）；正好用模板 TB + 向量验证；周期收益直观 |
| 2 | **AX7020 板上演示**（Zynq XC7Z020：PS 通过 AXI-Lite/BRAM 驱动 corelet，PL 用 BRAM 替代 HW7 SRAM，跑同一组向量对比） | 中高（1 周） | 高：展示效果最好；但不属于课程 Cyclone IV 流程，需单独时序/资源 |
| 3 | 多层 / 多图 / tiled 验证（生成器已按图参数化；加 tiling 地址生成） | 低–中 | 中：课程明确列为 alpha 选项，风险低 |
| 4 | 稀疏/零跳过（已有 padding-skip 调度 −25.3% 周期，历史数据；扩展到 ReLU 零值） | 中 | 中：已有基础，需硬件代价数据 |
| 5 | 2-bit / 4-bit SIMD（PE 内拆分乘法） | 中高 | 中：需重新训练 2-bit 模型 |
| 6 | WS/OS 可重配置 | 高 | 中：工作量大，验证面大 |

## 10. 风险

- iverilog 与 XSim 行为差异（`$fopen` 带前导 NUL 的文件名、`%b` 读入、`$test$plusargs`）未实测。
- 2026 模板可能改变文件名/格式/位序或 inst 位定义。
- 额外的 `inst_relu` 端口：若 TA 用他们自己的 TB 实例化 core，该输入悬空（X）会影响 stage 7。
- Part5 结果需在新 corelet 上重新获得；旧冻结 FPGA 数字不能沿用。
- 阵列未流水化：周期数偏高（正确性不受影响）。
- Windows 长路径：审查者在很深的 scratch 路径下运行时 xelab 崩溃（rc=0xC0000409）、copytree 报 WinError 3；改用短路径后通过。请在较短的 ASCII 路径下运行。
- 根 `README.md` 在本分支提交时一并包含了你之前未提交的修改（该文件原本就是 modified 状态）；`README_STRUCTURE.md` 与旧 Part 占位删除没有动、没有提交。
