# 2026-12-23 · 项目现状

**8 核 + 2 个 DMA 已经上板，结果全部正确。** 8 个核分成两个簇，每个簇一个 AXI DMA，在 AX7020 上以 100 MHz 运行 VGG16 的 `features.30` 层（512 输出通道）。首次加载和权重常驻各跑 100 次：

| 项目 | 首次加载 | 权重常驻 |
| --- | ---: | ---: |
| 仿真周期 | 2,618 | 2,330 |
| 板上硬件周期（中位数） | 2,629 | 2,341 |
| 启动 DMA 到结果写进 DDR（中位数） | 29.19 µs | 26.66 µs |
| 启动 DMA 到 CPU 可以读结果（中位数） | 30.16 µs | 28.96 µs |

- 仿真里比 1 个 DMA 带 8 个核快 1.70 倍（首次加载）和 1.88 倍（权重常驻）。
- 整机占 XC7Z020 的 34,907 个 LUT（65.6%）和 32 个块 RAM（22.9%），建立裕量 0.488 ns。
- CPU 读结果前要作废 32 KB 的缓存。原来等 DMA 写完再做，要约 30 µs，比计算还长。现在在硬件计算时做，首次加载只多等 0.9 µs，权重常驻多等 2.3 µs。读结果也改快了，权重常驻时 CPU 全部读完从 110.17 µs 降到 47.32 µs。

周期、面积、时序和限制见[报告](Part3_Verification/multicore/DUAL_DMA_REPORT.md)，构建和上板的命令见 [Part4_FPGA/dual_dma](Part4_FPGA/dual_dma/README.md)。

从 2026-12-22 起，本项目只看两个设计：流水线单核（基准）和多核，部分和都是 32 位。其他设计的结果放进了存档：[早期设计和团队设计](docs/EARLIER_DESIGNS.md)、[16 位部分和](docs/PSUM16_ARCHIVE.md)。

**流水线单核**，每拍送入一个新的输入向量：

| 项目 | 结果 |
| --- | --- |
| 每层周期（阶段 1–7，8 个输出通道） | 921，跳过补零为 653 |
| Fmax（Cyclone IV GX，Slow 1200mV 100C） | 92.63 MHz |
| 总功耗（工具估算） | 178.41 mW |
| LE / 寄存器 | 6,928 / 4,132 |
| 回归 | [55 例](Part3_Verification/pipelined/results/verify-20261222T060604Z-993fa9/summary.md)，全部符合预期，其中 15 例是故意出错、必须报 FAIL 的（同一次运行里另外 15 例跑的是早期设计） |

**多核和单核的对比**，同一个卷积（8 输入通道、64 输出通道、3×3 卷积核、4×4 输出）：

| 设计 | 核数 | 周期 | 加速比 |
| --- | ---: | ---: | ---: |
| 流水线单核，跳过补零（基准） | 1 | 5,224 | 1× |
| 多核 | 1 | 2,660 | 1.96× |
| 多核 | 2 | 1,443 | 3.62× |
| 多核 | 4 | 977 | 5.35× |
| 多核，64 位权重写入 | 8 | 594 | 8.79× |
| 同样的 8 个核，分给 2 个数据口 | 8 | 442 | 11.82× |

这是同频假设下的 RTL 仿真周期，表里只有最后一行的设计上过板。多核没有跳过补零，两边送入相同的向量时，四核和八核是 6.07 倍和 9.98 倍。完整数据和计时范围见[对比报告](Part3_Verification/multicore/SPEEDUP_REPORT.md)。

还没有做的：

- 流水线单核没有上过板。
- 没有整个网络的帧率。板上只算过 VGG16 的一层，整网要算多少见[估算](docs/research/vgg16-full.md)。
- 板上只跑过裸机程序，没有测过 Linux，也没有测过别的程序同时访问 DDR 的情况。
- [报告草稿](Part5_Presentation_Report/README.md)还没有按“只看这两个设计”重写。

# 2026-12-21 · 基线 A 的部分和改为 32 位

`Part2_RTL/rtl` 的 `psum_bw` 默认值由 16 改为 32。流水线版、两个 testbench、数值边界检查、课程向量、Quartus 输入检查和 AX7020 自检工程同步修改。PE 的算术没有变；psum SRAM 由 4 个 bank（32 KiB）变为 8 个（64 KiB），写入时不再截位。

当前向量是 [course-template-psum32](Part3_Verification/vectors/course-template-psum32/)，数值与原 16-bit 向量逐个相等。原向量保留在 `course-template-best/`，历史证据仍指向它。

全部回归先在 Icarus 11.0 上通过，随后在本机用 Vivado 2018.3 XSim 和 Icarus 10.1 重跑并归档。各阶段周期数与 16-bit 版本相同。到 2026-12-22，Quartus、AX7020 构建和实板也都用 32-bit 源码重新跑过：

| 项目 | 结果 | 证据 |
| --- | --- | --- |
| XSim 总验收 | 通过；课程模板 22 例在 XSim 和 Icarus 上都符合预期 | [run-20261222T060240Z-dcfd3d](Part2_RTL/results/run-20261222T060240Z-dcfd3d/summary.json) |
| 流水线回归（Icarus 10.1） | 70 例全部符合预期；阶段 1–7 为 8,256（基线）、921（流水线）、653（流水线加 `+skip=2`）周期 | [verify-20261222T060604Z-993fa9](Part3_Verification/pipelined/results/verify-20261222T060604Z-993fa9/summary.md) |
| AX7020 自检仿真 | base 和 corrupt 两种 ROM 在 Icarus 和 XSim 上都符合预期（corrupt 版应在 sample 0 上失败） | [p32sim](Part4_FPGA/ax7020/evidence/p32sim/summary.json) |
| Quartus 19.1 | 基线和流水线版都编译成功，0 errors | [基线](Part4_FPGA/results/run-20261222T205234Z-4ab797/summary.md) · [流水线](Part4_FPGA/pipelined/results/run-20261222T205235Z-4b2388/summary.md) |
| AX7020 构建 | 50 MHz 和 100 MHz 时序都收敛 | [p32b50](Part4_FPGA/ax7020/evidence/p32b50/summary.json) · [p32b100](Part4_FPGA/ax7020/evidence/p32b100/summary.json) · [p32c50](Part4_FPGA/ax7020/evidence/p32c50/summary.json) |
| AX7020 实板 | base 版在 50 MHz 和 100 MHz 下各跑 7 次自检，0 失配；corrupt 版（50 MHz）在 sample 0 上按预期失败，其余样本通过 | [p32hw50](Part4_FPGA/ax7020/evidence/p32hw50/summary.json) · [p32hw100](Part4_FPGA/ax7020/evidence/p32hw100/summary.json) · [p32hwc50](Part4_FPGA/ax7020/evidence/p32hwc50/summary.json) |

Quartus 对比（corelet，EP4CGX150DF31I7AD，Slow 1200mV 100C，20% 输入活动率）：

| | 基线，16-bit | 基线，32-bit | 流水线，16-bit | 流水线，32-bit |
| --- | --- | --- | --- | --- |
| Fmax | 98.16 MHz | 96.79 MHz | 99.03 MHz | 92.63 MHz |
| 总功耗 | 163.87 mW | 170.89 mW | 168.44 mW | 178.41 mW |
| LE | 4,743 | 5,749 | 5,269 | 6,928 |
| 寄存器 | 2,259 | 2,917 | 2,806 | 4,132 |

16-bit 时流水线版的 Fmax 略高于基线，32-bit 时低于基线。流水线版现在的最差路径是 `sfp` 寄存器到输出 `pmem_d`，其中包含 2 ns 的外部 I/O 预算。

AX7020 对比（基线 A 加自检工程，Vivado 2018.3 布线后）：

| | 50 MHz，16-bit | 50 MHz，32-bit | 100 MHz，16-bit | 100 MHz，32-bit |
| --- | --- | --- | --- | --- |
| WNS | 10.513 ns | 8.849 ns | 1.468 ns | 1.461 ns |
| LUT | 4,057 | 4,599 | 4,053 | 4,670 |
| FF | 4,213 | 4,345 | 4,213 | 4,420 |
| BRAM Tile | 16.5 | 30.5 | 16.5 | 26.5 |

两张表里的 16-bit 数字来自 2026-11 的归档运行，只描述当时的源码，不能用来描述当前源码。

# 2026-12-04 · 简历项目目录整合

报告目录已从 Part7_Presentation_Report 改为 [Part5_Presentation_Report](Part5_Presentation_Report/README.md)，顶层五个功能目录连续编号。当前目录、文件完整性及运行入口的全项目检查见 [PROJECT_FILE_AUDIT.md](docs/integration/PROJECT_FILE_AUDIT.md)。

后续目录收尾已将 Alpha2 的硬件、验证、综合分别移至 Part2/3/4 的 pipelined 目录，Alpha3 板级工程移至 Part4_FPGA/ax7020。Part6、Part8 说明分别位于 docs/part6、docs/part8；团队快照位于 archive/Team_Repo。个人仓库直接在 main 维护，发布版本以 GitHub main 的提交记录为准；运行结果见 [扩展整合检查](docs/integration/EXTENSIONS_REORGANIZATION.md)。

项目名称确定为 **Versatile and Scalable Systolic Array Accelerator**。本次修改和整合位于个人项目 `F:\projects\zynq_research\ECE284_Team_Last_Legendary_Minute`；团队项目 `F:\projects\zynq_research\ece284-final-project` 仅作为只读来源。

已将 `Part1_VGGnet` 改名为 `Part1_Models` 并纳入 BERT-tiny；团队 WS、OS、多核和差分源码位于 `Part2_RTL/designs/`，团队 FPGA 工程位于 `Part4_FPGA/team/`。新版入口见 [目录说明](README_STRUCTURE.md)、[整合记录](docs/integration/REORGANIZATION.md) 和 [本次验证](docs/integration/VALIDATION.md)。

原 `Part3_TB` 与 `Part4_Verification` 已合并为 `Part3_Verification`，相关 Python 导入、filelist、下游 Alpha2/Alpha3 入口和文档路径一并更新。合并后的运行检查见 [验证目录合并记录](docs/integration/VERIFICATION_MERGE.md)。

下面是按日期保留的历史记录，其中“尚未整合”“只在 Team_Repo”以及旧路径描述均按当时状态理解。归档性能数字不因本次目录变更而成为新测量。

# 2026-12-02 更新 · 并入团队新增的工作

本仓库以我自己完成的实现（Part1–Part7）为基础。2026-12-02 把团队在组内仓库（GitHub 的 CreamPumpkinCat/ece284-final-project）新增、本仓库原来没有的工作并入。Part1–Part6 原有的源码、向量和归档结果没有改动。

并入的工作及其位置：

- 课程新版说明（根目录 ECE 284 Project Description.docx，2026-11-22）的 Part 2 差分处理 → [Part8_Differential](docs/part8/README.md)：硬件 Y0 与期望完全一致，课程帧上 Y1–Y3 对 8-bit 参考零误差；四帧 8 遍降为 5 遍，调度周期 118,896 → 75,402；Quartus 65.88 MHz、190.80 mW、6,593 LE。
- +alpha output-stationary → [Alpha4](docs/part6/alpha4/README.md)：69.96 MHz、192.36 mW、7,559 LE；AX7020 上 50/100 MHz 通过。
- +alpha 多核 → [Alpha5](docs/part6/alpha5/README.md)：1/2/4 核 62.09 / 58.99 / 55.01 MHz；2 核在 AX7020 上 50/100 MHz 通过。
- +alpha BERT-tiny 映射 → [Alpha6](docs/part6/alpha6/README.md)：RTL 不改，W4A4 BERT-tiny 的全部 22 个矩阵乘法在阵列上执行；SST-2 82.45%、AG News 93.03%；10 个真实句子 921,280 个结果在 RTL 仿真中零不匹配。
- 团队设计的 Quartus 运行和上板结果 → 汇总在[早期设计和团队设计](docs/EARLIER_DESIGNS.md)和 [Alpha3](docs/part6/alpha3/README.md) 的说明里。

这些工作的源码与证据以快照形式放在 [Team_Repo](archive/Team_Repo/README.md)：组内仓库五个分支各一份，共 2,146 个文件，逐文件与组内提交核对一致。Alpha4、Alpha5、Alpha6 和 Part8 四个目录只放说明。

这四项是团队在团队基线 RTL（psum 32 bit；67.91 MHz、184.76 mW、6,200 LE）上完成的，没有移植到本仓库的 Part2_RTL，对比基准是团队基线，不是下面 Part5 的 98.16 MHz。团队基线也在快照里，但只是这些设计依赖的底座，本项目的基线仍是 Part1–Part5。

本机复跑（Icarus 10.1）：团队基线、output-stationary、多核和差分的仿真步骤均通过，差分两个方法的日志与团队提交的日志逐行相同；BERT-tiny 映射的 67 个单元测试通过 66 个，剩下一个是依赖组内仓库 git 状态的来源检查。Quartus、上板、训练和 10 个句子的完整 RTL 仿真没有复跑，数字来自快照内归档的报告。命令、结果和运行限制见 [Team_Repo/README](archive/Team_Repo/README.md#本机复跑记录2026-12-02)。

根目录的进度报告（ECE284 Progress Report_Last Legendary Minute.docx）以本仓库的结果为基础：Part 1 各行是我这套实现的数字，Part 2 各行和 Alpha 4、5、6 是团队新增工作的结果。团队海报（根目录的 Final v10 PDF）用的是团队基线的数字和另一套 alpha 编号，对应关系见 [Part6 的说明](docs/part6/README.md)。

2026-12-03 补充：[Part7 的报告草稿](Part5_Presentation_Report/README.md)已按上述内容更新，包括 LaTeX 源码、Overleaf 压缩包和 PDF，共 4 页。报告同样以本仓库的结果为基础，团队新增的部分在文中标为 design B。Word 草稿仍是 2026-11-04 的版本。

以下 2026-11-08 及更早的记录保持原样。

---

# 当前工程状态 · 2026-11-08 GitHub / ieng6 同步

Git 同步范围包括当前源码、测试工具、必要的 Part1 整数导出与 Part4 向量、HW7 来源记录、根目录需求文档、选定验收证据及 Part7 报告草稿。数据集、模型权重、编译缓存、工作目录和本地参考资料集合保留在 Git 之外。[同步与复现指南](docs/IENG6_WORKFLOW.md)区分 Windows/XSim 验证和 ieng6/Quartus 流程。

2026-11-08 已确认 ieng6 的历史 Part5 工程与完整报告仍存在；远端当前源码仍有旧 `course_` 命名及旧命令模块。当前 Windows 的六模块 Quartus 输入预检通过，但尚未对清理后的源码重新运行 Quartus。旧 Part5 98.16 MHz / 163.87 mW 数字仍属于原运行。

[本轮 AX7020 GUI 证据](Part4_FPGA/ax7020/evidence/gui-20261108-base50/summary.md)：50 MHz 实现 WNS 10.513 ns、WHS 0.043 ns；用户 VIO 截图确认 sample 0/1、inter=1 均为 420 checks、9681 cycles、0 mismatches、0 watchdog。该记录不把尚未提供本轮证据的其他样本/模式算作通过。

## 2026-11-07 主线整理与回归

当前基线只保留课程 `core/corelet`：9 个 RTL 源文件。旧命令接口、专用集成/VGG 测试、编译清单和对应性能模型已清理；数值检查迁移到当前指令接口，保留独立 PE/SFU 检查并增加 signed-16 回绕后 ReLU 验证。Alpha1 的可执行入口统一到 Alpha2 的 padding-skip 模式。旧通用离线转换工具与历史报告用于追溯，旧 `rtl.zip` 不用于当前提交。

本次已完成的检查：

- Python 单元测试 44 项通过（Part4 20、Part5 15、Part2 来源检查 9）。
- [最终 Part2 验收](Part2_RTL/results/run-20261108T072434Z-a7ce1e/summary.json)：当前 core/corelet Verilog-2001 编译展开通过；SRAM 263 项；PE 3584、当前 core 768、SFU 24、16-bit wrap/ReLU 24 个标量结果匹配；源码和输入快照稳定。
- 课程模板 22 个用例在 XSim 与 Icarus 各跑一遍，全部符合预期；核验三张 Part1 导出及两种命名、正常结果和预期失败。
- [Alpha2 新回归](Part3_Verification/pipelined/results/verify-20261108T071620Z-0985c6/summary.md)：70 例全部符合预期，包含基线、流水化、padding-skip、兼容调度及错误注入。
- [当前提交目录验收](Part3_Verification/evidence/submission-20261108T072411Z-f375c6/summary.json)通过；[源码包](Part3_Verification/evidence/submission-20261108T072411Z-f375c6/hardware-source.zip)包含 9 个 RTL、core_tb、数据及相对 filelist，不含 EDA 缓存。上述两项从原 work 逐字节归档；work/ 本身可重建且不入 Git。
- Part5 输入预检通过。本次没有重新运行 Quartus、训练或实板下载；历史面积/频率/功耗和实板记录仍对应各自冻结源码。最终材料入口见 [Part7](Part5_Presentation_Report/README.md)。

以下保留历史记录，按日期和源码快照解读。

---

# ECE284 团队工程状态 · 最新更新2026-11-04（Part6 Alpha2）

**2026-11-04（分支 `part6-alpha2-pipelined`，已push）：Part6 Alpha2 流式脉动阵列完成。** Part6目录重组为 `Alpha1_PaddingSkip/`、`Alpha2_PipelinedArray/`（Alpha3实板在另一分支）。Alpha2只改 `corelet`（端口与inst编码不变）并新增 `course_ws_array_stream`、`course_ofifo_stream`，其余模块按相对路径复用；TB `core_tb_pipelined.v` 只替换kij循环。iverilog 10.2：每层 stage1–7 **8256 → 921 cycles（8.96×）**，stage1–5 7951 → 616，MAC利用率 4.1% → 52.6%；`+skip=2`（叠加padding-skip）653。70例回归全部符合预期（基线12例不变PASS、Alpha2 24例PASS、兼容3例PASS、7负例FAIL、7个RTL变异+1个调度变异FAIL）。Quartus 19.1（同Part5流程）：**Fmax 99.03 MHz**（Slow 1200mV 100C；基线98.16），5,269 LE（+11%）、2,806 reg（+24%）、0 memory bit、**168.44 mW**（+2.8%）；推导：每层latency 84.11 → 9.30 µs，50 MHz下每层能量 27.06 → 3.10 µJ。[Alpha2](docs/part6/alpha2/README.md) · [报告](docs/part6/alpha2/ALPHA2_REPORT.md)。

## 2026-11-03（Part5）

**2026-11-03（分支 `part5/ieng6-2026-11-03`，未push）：Part5完成。** ieng6 Quartus Prime 19.1.0 Build 670 Lite，EP4CGX150DF31I7AD，top=`corelet`，map/fit/asm/sta/pow 全部 successful、0 errors。最慢timing model **Slow 1200mV 100C：Fmax 98.16 MHz**（Slow 1200mV -40C 108.61 MHz；Fast model 无Fmax面板），20 ns约束下 setup/hold worst slack 9.813/0.166 ns。20%输入toggle（195位逐位赋值，reset 0）：**total thermal 163.87 mW**（core dynamic 34.96 / core static 118.87 / I/O 10.04 mW），confidence Low（vectorless）。资源 4,743 LE、2,259 reg、0 memory bits、0 multiplier。补充：切断virtual-pin路径后reg-to-reg Fmax 113.61 MHz（Slow 100C）。RTL未修改。同日在ieng6用Icarus Verilog 10.2按课程流程复跑Part3/4：6正例PASS、3负例FAIL。[结果](Part4_FPGA/results/run-20261104T041133Z-41eec2/summary.md) · [Part5报告](docs/part5/2026-11-03/PART5_REPORT.md)。

注意：原 `Part5_FPGA/config`、`scripts/prepare_course_quartus.py` 与29项单元测试套件不在git中（仅存在于Windows工作副本），本次在ieng6依据RTL重新编写；合并前请对照Windows上的未跟踪文件。

## 2026-11-02（夜间）

**2026-11-02夜间（分支 `overnight/2026-11-02`，未push）：Part3/Part4课程模板适配完成。** 新 `core`/`corelet` 采用课程 `core_tb.v` 的 `inst[33:0]` 接口（另加1位 `inst_relu`），[Part3_TB/core_tb.v](Part3_Verification/core_tb.v) 为填完全部占位的模板TB，七阶段（含SFU累加写回、ReLU写回）。[模板格式向量](Part3_Verification/vectors/course-template-best/) 3张图×两种命名零mismatch，错误psum/weight与截断psum均FAIL；提交目录式相对 `filelist` 从 `sim/` 运行通过。原命令总线设计更名为 `cmd_core`/`cmd_corelet`，其回归（run_checks、Part3 run.py）仍通过。Part1复测 test 91.79%、validation 91.96%、恢复误差3.15e-7。详情：[夜间报告](docs/overnight/2026-11-02/MORNING_REPORT.md) · [审计](docs/overnight/2026-11-02/AUDIT.md) · [设计说明](docs/overnight/2026-11-02/PART3_DESIGN.md)。

未完成：Part5端口列表同步+Quartus（3项Part5预检单元测试因此失败）；iverilog未安装、未实测。

## 2026-10-31及更早记录

**Part2更新（2026-10-31）：实现与编译/功能验收通过。** 地址通路11-bit，L1一个/psum八个原版2025 HW7 SRAM bank；XSim2018.3完整core及独立corelet编译展开通过。当前Part1固定best的3图×baseline/padding-skip，768 raw＋768 ReLU全部匹配，4项负向探针通过。[Part2说明](Part2_RTL/README.md) · [实际报告](Part2_RTL/results/run-20261101T010213Z-0a8af2/summary.json)。课程2025 core_tb模板适配仍属于Part3待办；变更后的corelet不能沿用旧冻结版Part5数字。

**后续工作主目录为本团队仓库，按Part分别开发。** 本轮采用`Part1_VGGnet`的已训练模型；旧个人工程保留为历史，不自动迁移、commit或push。

Part1当前：固定best178（SHA `cff2ffd760d19baa81150bf85ad7c92f4207938f6af36553b16fb323e1f61160`）实际复现validation4598/5000=91.96%、test9179/10000=91.79%；28/28量化器真实W4A4，8→8/后置BN移除通过。固定32图CPU/GPU原生FP32最大恢复误差7.82e-7/1.14e-6，严格1e-5通过。**Part1软件验收通过；当前权重已在本次Part2回归完成三图完整层RTL比对。** 下一项是Part3课程模板接口适配。

[Part1复现入口](Part1_Models/ECE284_Part1.ipynb) · [Part1运行入口](Part1_Models/README.md)。当前团队HEAD为19a3b12、分支part6且已有dirty状态；本轮不切分支、不回滚旧差异，未提交。其余Part未在本轮重审；下方10-14“无Quartus结果”等文字仅是旧迁移快照，不覆盖后来个人已验收的冻结FPGA结果。

## 以下为2026-10-14迁移历史原文

**本轮已完成目录迁移、选择性接入和团队环境功能回归；课程尚未全部达标。**

本地分支：`chore/align-2026-project`，从干净的 `docs/team-workflow` 创建；HEAD仍为 `b0ad8623d31ba41dabe339c991ec94cd1717bce6`。本轮修改均未暂存、未commit、未push，remote未改。个人工程只读。七个Part是团队开发结构，最终ZIP布局仍待今年正式说明；Word末尾2025 Deliverables不作为2026确认规则。

完整的“要求、路径、入口、证据、个人历史、团队接入、本轮复验、缺口”见 [验收矩阵](docs/REQUIREMENTS_MATRIX.md)。[迁移记录](docs/MIGRATION_2026.md) 包含旧目录逐项处理和52条导入映射；[机器可查hash清单](docs/migration/import-manifest.json) 记录实际工作树来源，不能仅用个人工程HEAD代替文件版本。

## 各Part验收状态

| Part | 团队本轮已验证 | 尚缺的课程证据 / 状态 |
| --- | --- | --- |
| 1 VGGnet | 模型/QAT/训练/恢复入口已接入；12个Torch模型与resume门禁测试通过；训练、恢复、导出CLI导入通过 | **未达到准确率指标**：历史validation为707/5000=14.14%，要求>90%。本轮未加载checkpoint、训练、重新提取prehook或导出。模型/数据集正式来源待确认；历史三样本严格`<1e-5`误差证据不是本轮重测。 |
| 2 RTL | 唯一8个RTL源位于Part2；core/corelet层次保留；两种TB从真实filelist重新编译/elaborate成功；完整层及signed/unsigned结果匹配 | 本轮覆盖的源码与功能通过；与今年正式教师接口和最终硬件实现的验收仍需补齐。 |
| 3 TB | 真实filelist、启动入口及控制阶段已接入；新编译通过；正/负向仿真通过 | **规则待确认**：可获取的2025 `core_tb.v` 与当前命令接口不同，不能直接兼容。缺今年模板，未通过改名宣称兼容。 |
| 4 Verification | 3张真实图×2模式；每模式384 raw+384 ReLU，全量检查零mismatch；3种合成形状×2；14次RTL负向探针；数值边界3584 PE/768 core/24 SFU及4个失败检查；29个标准库测试通过 | 当前导入向量→RTL闭环通过。模型训练/新capture→导出未在团队重跑；独立队友实现尚未接入。 |
| 5 FPGA | EP4CGX150DF31I7AD、corelet、SDC和Quartus重建配置接入；4个输入契约测试通过（已计入29项）；独立副本预检通过 | **环境阻塞**：本机未找到Quartus 19.1。本轮未SSH，未综合/布局布线/STA/功耗；无slow-corner频率、资源和20%活动率实测报告。配置存在不等于实现完成。 |
| 6 Alpha | Alpha1：复用同一Part2 RTL、向量和golden的padding-skip A/B在团队重测通过；每真图6606→4934拍，22212→16404B。**Alpha2（2026-11-04）**：流式阵列，每层8256→921拍（8.96×），bit-exact；Quartus 99.03 MHz / 168.44 mW / 5,269 LE；70例回归全部符合预期（[报告](docs/part6/alpha2/ALPHA2_REPORT.md)） | Alpha1仍无硬件代价数据。Alpha2有频率/功耗/面积实测；功耗为vectorless（Low），未上板；stage 6/7未优化；权重双缓冲仅分析未实现。 |
| 7 Presentation / Report | 已有职责/草稿说明、证据入口和页数边界 | **仅组织骨架，未完成最终材料**；一般≤4页，图多可至5页，展示时间待通知。没有虚构最终报告。 |

## 本轮可复查的结果

[本轮执行摘要](Part3_Verification/evidence/migration-20261014/execution-summary.json) 将实际工具命令、输入hash、完整结果和小型原始日志关联起来。`work/`中的数据库、波形和缓存不进版本；证据归档约2.91MB，包含真实trace、正向性能events、编译/elaborate/仿真控制台，不依赖旧compiled文件。

- [团队完整层回归](Part3_Verification/evidence/migration-20261014/team-vgg-summary.json)：baseline及padding-skip各3张真实图、1×1/2×3/3×2合成形状和7类错误探针。预期错误为坏golden、缺失、截断、非法字符、额外记录、X、Z；即使XSim native exit为0，runner也按错误标记拒绝。
- [数值边界回归](Part3_Verification/evidence/migration-20261014/numeric-summary.json)：signed/unsigned编码及SFU溢出/ReLU覆盖，外加注入mismatch、截断、X/Z四种失败检查。
- [独立位置回归](Part3_Verification/evidence/migration-20261014/portable-vgg-summary.json)：37个必要输入文件复制到目录含空格的新位置；无`.git`、checkpoint、数据集或旧EDA数据库，从另一个cwd且清空PYTHONPATH运行，新编译后3张真图两模式通过。这里没有重复跑合成形状和负向探针。
- 独立位置首跑暴露XSim的绝对DATA参数空格解析错误，已保留[失败原始记录](Part3_Verification/evidence/migration-20261014/portable-space-failure-summary.json)。最小修复只把4种刺激按原字节及hash暂存至run内相对路径，之后团队完整回归和独立位置回归重新通过；RTL、TB、golden、算法及计时边界未改。

本轮统一周期从首条权重写入被接受，到最后输出读回完成（含首尾），包含raw验证读回和TB命令间隙；不含最初5拍reset/startup。因此TB总计6611/4939，统计窗口为6606/4934，降低约25.31%。访问量统计32bit L1和256bit psum SRAM全部读写，降低约26.15%。不能将这些周期换算为已实现Fmax、功耗或实板延迟。合成1×1为1116→812拍，2×3及3×2为2946→1958拍。

## 2026-10-14 的历史运行命令

以下保留当时实际执行的命令，其中目录、参数和旧测试已退役，不作为当前复现入口。当前命令见 [根 README](README.md#run-locally)、[Part3 验证](Part3_Verification/README.md) 和 [Part4 FPGA](Part4_FPGA/README.md)。

```powershell
Set-Location 'F:\projects\zynq_research\ECE284_Team_Last_Legendary_Minute'

& 'F:\Anaconda\python.exe' -B -m unittest discover -s Part4_Verification/tests -v

& 'F:\Anaconda\python.exe' -B Part3_TB/run.py --manifest Part4_Verification/vectors/vgg-one-epoch/manifest.json --vivado-bin 'F:\Vivado\Vivado\2018.3\bin' --check-performance --compare-padding-skip --check-failure-paths

& 'F:\Anaconda\python.exe' -B Part3_TB/run.py --numeric --vivado-bin 'F:\Vivado\Vivado\2018.3\bin' --check-failure-paths

& 'F:\Anaconda\envs\pytorch\python.exe' -B -m unittest Part4_Verification.tests.course_vgg_qat_test Part4_Verification.tests.course_vgg_resume_test -v

& 'F:\Anaconda\python.exe' -B -m Part5_FPGA.scripts.prepare_course_quartus
```

最后一条仅准备/核查Quartus输入，**不会启动综合**。正常输出为本地输入PASS、`LOCAL_TOOL_NOT_FOUND`、`NOT_RUN`；这与FPGA课程完成状态不同。训练/恢复、外部数据和模型准备见 [Part1说明](Part1_Models/README.md)，本轮未执行其中训练命令。

## 来源、依赖和下一次PR

运行代码不读取个人工程或课程资料路径；Part2为唯一基础RTL，Part3/4/5/6通过仓库内明确引用复用。原manifest、历史日志和证据中的旧绝对路径保留为来源记录，当前runner不从这些路径取输入。工具需外部安装；数据/checkpoint需显式准备，不存在已建立的团队共享下载地址。约107MB的best/last权重只记录身份与hash，未复制或加载；不以小向量回归冒充模型/导出重跑。旧checkpoint的严格resume来源检查仍保留，代码迁移后不能绕过hash门禁冒充等价resume。

旧7个Part根目录实际只有20个README/.gitkeep，无队友实现；已逐文件清点、在团队目录外hash核对备份后清理。LICENSE及原README协作章节保持不变。下一次PR应包含：旧占位清理、新7个Part的选择性代码/向量、相对路径和filelist适配、单独说明的空格路径修复、来源与本轮证据、状态文档；排除数据集/checkpoint、`work/`工具缓存和外部备份。当前尚未创建PR或执行任何提交。

**下一步优先补齐Part1准确率>90%的证据**：以确认后的课程模型/数据与受控checkpoint为基础继续收敛并复测。当前14.14%是最明确的硬性指标缺口，不能由RTL零mismatch或Alpha周期收益替代。
