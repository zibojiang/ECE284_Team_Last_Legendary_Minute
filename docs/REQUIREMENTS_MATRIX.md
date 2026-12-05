# ECE284 Fall 2026 要求与验收矩阵

> 2026-12-02 补充：2026-11-22 的新版课程说明（根目录 `ECE 284 Project Description.docx`）把下表的 Part1–Part6 归为 Part 1 的 Step 1–6，并新增 Part 2 视频帧差分处理。下表没有这一项；它由团队完成，说明与结果见 [Part8](../Part8_Differential/README.md)，团队新增的两个 +alpha 见 [Part6](../Part6_Alpha/README.md)。

> 当前入口更新（2026-11-07）：旧命令接口已退役，默认验证和提交包使用课程 `core/corelet`。当前结构见 [README](../README.md)，新运行见 [Part2 最新结果](../Part2_RTL/results/latest.json)。以下按日期保留历史验收记录，旧路径和数字不代表当前源码状态。

> **2026-11-02夜间更新（以此为准，下方表格旧行保留历史日期）：**
> - Part1：复测 test 9179/10000=91.79%、validation 4598/5000=91.96%、features.27 8→8 + features.28 Identity（去BN）、28个4-bit量化器、sample0 prehook恢复误差3.15e-7 → PASS。[复测输出](../Part1_Models/artifacts/rechecks/overnight-20261102/) · [审计](overnight/2026-11-02/AUDIT.md)。缺口：notebook PDF。
> - Part2：`core`/`corelet` 改为课程模板 `inst[33:0]` 接口（TB即控制器），复用已验证 L0/8×8 PE/OFIFO/SFU/HW7 SRAM；corelet不含SRAM；Verilog-2001（xvlog无`--sv`）编译展开通过。原命令总线设计更名 `cmd_core`/`cmd_corelet`，回归通过。[设计说明](overnight/2026-11-02/PART3_DESIGN.md)
> - Part3：使用课程 `core_tb.v` 模板，全部占位填写，七阶段 + 写回读回，错误计数与PASS/FAIL标记。[Part3_TB/core_tb.v](../Part3_Verification/core_tb.v)
> - Part4：模板格式 input/weight/psum 文本（2026与2025两种命名）由独立golden生成并与Part1 PyTorch导出交叉核对；3张图每图420项检查零mismatch；错误psum、错误weight、截断psum均FAIL；提交目录式相对filelist运行通过。[证据](../Part3_Verification/evidence/)
> - Part5（**2026-11-03更新**）：Quartus Prime 19.1.0 Lite，EP4CGX150DF31I7AD，top=corelet，综合+P&R+STA+功耗完成，0 errors。slow corner（Slow 1200mV 100C）Fmax **98.16 MHz**；20%输入活动率功耗 **163.87 mW**（dynamic 34.96 / static 118.87 / I/O 10.04 mW，confidence Low）。[结果](../Part4_FPGA/results/run-20261104T041133Z-41eec2/summary.md) · [报告](part5/2026-11-03/PART5_REPORT.md) · [Part5说明](../Part4_FPGA/README.md)。
> - Part3/4 在ieng6 Icarus Verilog 10.2 课程流程（`iverilog -o compiled -c filelist`，`vvp compiled`）实测：sample0/1/2、drop-in、2025命名、+check_intermediate 均PASS，3个负例均FAIL。[日志](part5/2026-11-03/step0_iverilog102/)

> Part2最新状态（2026-10-31）：依据当前Word SHA `059e8b8c…` 完成11-bit地址与原版2025 HW7 SRAM bank接入，完整core/独立corelet编译展开及当前Part1三图两模式raw/ReLU比对PASS。[说明](../Part2_RTL/README.md) · [报告](../Part2_RTL/results/run-20261101T010213Z-0a8af2/summary.json)。以下其他Part及早期来源记录保留各自日期；旧FPGA结果不适用于变更后的corelet。

Part1更新：2026-10-31，America/Los_Angeles；其余行保留2026-10-14迁移快照，并非此次重新审计。个人后续已取得的冻结Quartus结果不受旧Part5“环境阻塞”历史文字覆盖，团队对应来源另行核对。本表按用户确认的今年本地draft建立；后续工作在本团队仓库各Part中进行，最终ZIP布局仍按正式提交说明核对。

本轮另只读核对团队根新增的`ECE 284 Final Project要求.docx`，SHA256 `72d60cf2848d08d4354d3592ef07574bea3ce28e0fb3d0043e10aae265708289`，Part1正文与下列标准一致。[今年课程要求](<../ECE 284 Final Project要求.docx>)。下面旧来源说明为10-14审计记录，未据此改写今年尚未确认的提交规则。

要求正文来自当前 `ECE 284 Final Project_Zibo Jiang.docx`，SHA256 `0fdf0840f9bf4e6d351e54e54c2601acfbfbbc500b651402c27f0754106b1848`。原路径的 `Fianl` 已由用户侧更正为 `Final`，内容哈希未变。新增 `ECE 284 Final Project要求.docx` 前 213 个正文段落相同，并明确将后附 Deliverables 标为 25Fall。用户已确认其为往年参考，不能据此采用旧七目录、2–5 页、15% 扣分或 ZIP 命名作为今年规则。[逐项来源审计](migration/requirements-source.json)、[来源说明](SOURCES.md)。

状态词：**只有目录**；**有源码但未运行**；**个人工程历史通过**；**已接入团队但未复验**；**团队本轮复验通过**；**未达到课程指标**；**环境阻塞**；**规则待确认**。这些状态可以同时成立，例如功能通过而准确率未达标。

| Part | 今年要求 | 实现路径 | 团队入口 | 证据 | 个人历史状态 | 团队接入状态 | 团队本轮复验 | 缺口 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 · VGGnet | W4A4；至少一个8→8 Conv，移除其后BN；准确率>90%；含ReLU的psum_recovered对真实下一层prehook | [当前队友工程](../Part1_Models/)、[Part1入口](../Part1_Models/README.md) | 在该子工程cwd用`python -m software.training.evaluate`加载固定best；无需重新训练 | [原完整test记录](../Part1_Models/artifacts/runs/vgg16_qat_w4a4_20261031_011045/evaluation_test.json)、[Part1复现入口](../Part1_Models/ECE284_Part1.ipynb)，best SHA cff2ffd7…，12源码SHA匹配训练记录 | 旧14.14%/85.98%个人模型保留历史，不作为当前基线 | 当前本地已有200轮run、best178/last200、数据和原导出；无commit/push | **2026-10-31软件指标通过**：validation91.96%、test91.79%；实际28/28 W/A4、8→8/no-BN；32图CPU/GPU原生FP32误差均<1e-5 | 当前checkpoint的packed-hex转换及三图两模式整层RTL已在Part2回归通过；官方模板接口兼容与其他Part仍另验收 |
| 2 · RTL | 完整core连接MAC阵列、activation/weight SRAM、psum SRAM、L0、OFIFO、SFU；corelet排除SRAM；编译无错 | [Part2 RTL](../Part2_RTL/rtl/)；11-bit地址、64PE、1+8个原版2025 HW7 bank | `python Part2_RTL/run_checks.py --vivado-bin ...` | [当前实际报告](../Part2_RTL/results/run-20261101T010213Z-0a8af2/summary.json)；source/data hash全程不变 | 原冻结FPGA数字仍只对应原版本 | 当前完整core与独立corelet闭包可编译展开，无编译警告；无IFIFO | **实现和功能验收PASS**：263 SRAM检查、1353 core检查、signed/U4数值回归、3图×2模式768 raw+768 ReLU全等、4负向探针 | SRAM来源明确为用户提供的2025参考；2026指定文件是否另有版本待确认。旧inst模板兼容属于Part3；此corelet需后续独立FPGA验收 |
| 3 · TB | 使用课程 `core_tb.v` 模板；经 core 端口完成七阶段；全部 RTL+TB 无编译错误 | [完整层 TB](../Part3_Verification/tb/tb_course_vgg.sv)、[编码边界 TB](../Part3_Verification/tb/tb_course_numeric.sv)、[filelists](../Part3_Verification/filelists/) | `python -m Part4_Verification.scripts.verify_course_vgg --manifest Part4_Verification/vectors/vgg-one-epoch/manifest.json` | [新编译/整层运行](../Part3_Verification/evidence/migration-20261014/team-vgg-summary.json)；模板差异见 [来源审计](migration/requirements-source.json) | 自有七阶段 TB 功能历史通过；官方模板兼容未验收 | TB/filelist 接入并引用 Part2，不复制 RTL | **团队本轮功能复验通过**：公共端口七阶段、三真图两模式及边界 TB；独立含空格路径副本重新编译 PASS；正式模板兼容仍待确认 | **功能验证与正式模板兼容分别判定**；今年模板未找到，旧模板也不能直接连接当前 cmd 接口 |
| 4 · Verification | 真实 input/weight/psum 文本；独立 golden；完整输出与数量检查；零 mismatch | [整数参考](../Part3_Verification/model/course_integer.py)、[验证器](../Part3_Verification/scripts/verify_course_vgg.py)、[三张真实图](../Part3_Verification/vectors/vgg-one-epoch/) | 上述验证入口加 `--compare-padding-skip --check-failure-paths --check-performance` | [团队 run](../Part3_Verification/evidence/migration-20261014/team-vgg-summary.json)、[独立副本](../Part3_Verification/evidence/migration-20261014/portable-vgg-summary.json)、[执行汇总](../Part3_Verification/evidence/migration-20261014/execution-summary.json) | 新模型三图每模式 384 raw+384 ReLU 全等；两模式各 7 类负向检查历史通过 | 接入小型真实向量、独立参考、验证器、测试；模型权重不是该回归依赖 | **团队本轮复验通过**：三真图每模式384 raw+384 ReLU、全部零 mismatch；每模式7项负向正确拒绝；三合成形状每模式104 raw+104 ReLU；另 numeric 四项负向通过；独立副本三图两模式通过 | 本轮仅证明已导出向量→RTL；新训练模型日后必须重新 capture/export/验证；今年 HW7 文件格式待核对 |
| 5 · FPGA | EP4CGX150DF31I7AD；Quartus Prime 19.1；corelet 顶层；综合+P&R；slow-corner 频率；20% 输入活动率功耗 | [配置](../Part4_FPGA/config/)、[准备入口](../Part4_FPGA/scripts/prepare_course_quartus.py)，引用 Part2 corelet 及依赖 | `python -m Part5_FPGA.scripts.prepare_course_quartus`；正式实现命令以该 Part README 为准 | [本轮输入检查](../Part4_FPGA/evidence/migration-20261014/local-input-summary.json)、[独立副本](../Part4_FPGA/evidence/migration-20261014/detached-preflight.json)；个人 SSH 阻塞仅为历史 | **2026-11-03完成**（ieng6 Quartus 19.1）：Slow 1200mV 100C Fmax 98.16 MHz；20%输入toggle 163.87 mW；4,743 LE；见上方更新与 [结果](../Part4_FPGA/results/run-20261104T041133Z-41eec2/summary.md)。（本行其余为2026-10-14历史） | 接入可重建输入，不复制综合产物或 TB 进综合 filelist | **团队本轮本地检查通过**：4项输入测试、prepare、12文件独立副本；`LOCAL_TOOL_NOT_FOUND`，正式实现仍 `NOT_RUN`；本轮未重试 SSH | 配置存在≠Quartus 接受配置；仍需准确器件和版本、完整实现、slow corner/活动率/功耗报告；目标时钟≠实现频率 |
| 6 · Alpha | 本组方案；正确性；同基线与计量边界的收益和代价；解释适用范围 | [Alpha1 配置与说明](../Part6_Alpha/Alpha1_PaddingSkip/)、Part3 调度、[性能分析](../Part3_Verification/model/course_performance.py) | 同 Part4 入口加 `--compare-padding-skip --check-performance --check-failure-paths` | [团队新 A/B](../Part3_Verification/evidence/migration-20261014/team-vgg-summary.json)、[独立副本 A/B](../Part3_Verification/evidence/migration-20261014/portable-vgg-summary.json)；个人历史单独保留 | 三图两模型、三种合成形状历史通过；padding-skip 为 host/TB 调度原型，未改 DUT | 复用唯一 RTL 与验证框架，baseline 可切回；未复制第二套工程 | **团队本轮复验通过（仿真范围）**：三图均6606→4934拍，22212→16404字节；1×1为1116→812拍，2×3/3×2均2946→1958拍；独立副本三真图结果一致 | Alpha1：缺正式频率、功耗、实板及生产 host 开销；课程是否接受该阶段省略仍待确认，不作整系统能效结论。**Alpha2（流式阵列，2026-11-04）已补**：[Alpha2](../Part6_Alpha/Alpha2_PipelinedArray/README.md) 每层8256→921拍（8.96×）、bit-exact、Fmax 99.03 MHz（基线98.16）、168.44 mW、5,269 LE；70例iverilog回归全部符合预期（[报告](part6/alpha2/ALPHA2_REPORT.md)）；功耗vectorless、未上板 |
| 7 · Presentation/Report | 各 Part 的实现、结果、推论；突出 Alpha；汇总准确率/频率/功耗/验证/收益；一般最多 4 页，图表较多可到 5 页 | [材料入口](../Part7_Presentation_Report/README.md) | 尚无最终报告或展示文件 | 本轮状态/来源文档仅作为写作依据，不是最终报告 | 尚未形成可提交最终报告 | **只有说明/草稿标识**，未生成假 PDF | 不适用：未提交最终文稿 | 报告待完成；展示 XX/YY/ZZ 分钟待通知；报告需提交，draft 说明演示文稿本身无需提交 |

## 数值验收边界

当前已达标模型为上述cff2ffd7…；32张新validation图及原始全局索引、CPU/GPU逐图结果见本轮审计。下面描述的1-epoch三张test图属于10-14迁移历史，不是新模型证据。

Part1 正文写误差 `<1e-5`，成功标准写 `<1e-3`；两者都保留，内部先以**最大绝对误差严格小于 1e-5**自检。捕获链是 `features.27 Conv → features.28 Identity → features.29 ReLU → features.30 forward_pre_hook`。不得用下一层内部 fake quant 后值或自算浮点卷积替代实际 prehook。

当前目标为 8→8、3×3、stride1、padding1、dilation1、groups1、无 bias。A 为 uint4 0…15，W 为 signed4 −7…7（−8 编码未被本 QAT 使用），zero-point 均为 0，round ties-to-even。全网第一层 A 为 signed4 以处理归一化 RGB；classifier 的浮点 bias 保留并在元数据披露。RTL psum 为 signed32；当前目标整数范围不会溢出。迁移不改这些定义。

已接入的三图来自 1 epoch best，固定 CIFAR-10 test indices 0/1/2；原始恢复最大误差依次为 `8.135273574794155e-7`、`1.7462640045096123e-7`、`1.519664962756906e-7`。这些是历史捕获/导出证据；本轮若只重跑向量→RTL，不称重新测得 PyTorch prehook。准确率 14.14% 属于 5,000 张 validation，不能称最终 test 准确率或 >90% 验收。

## 模板与七阶段

本轮在本地 ECE 284 资料树有限查找 `core_tb`、`HW7/hw7` 及 SRAM Verilog 文件，匹配均位于往年资料。不能由此断言今年课程服务器没有模板。可读到的 2025 教师模板以 `inst[33:0]`、`D_xmem`、`sfp_out`、`ofifo_valid`、`reset` 连接 core；当前 core 使用 `cmd_valid/cmd_ready`、操作码/地址/data、`busy/done/error`、`rd_valid/rd_data`。参数和控制协议也不同，因此不直接兼容；没有靠重命名 TB 伪装兼容。

基线保留以下七阶段：L1 写权重/activation → 经 L0 装载 PE kernel → L0 activation 装载 → PE 执行 → OFIFO 写 psum SRAM → SFU 累加并回写 → SFU ReLU 并回写。另有初始化和 raw/final 检查读回。Alpha 省略确定为补零的中间计算/搬运命令；验证器仍使用相同 DUT、向量和完整 golden，原七阶段基线可独立运行。

## 性能和课程完成度

完整层周期从首条权重写入的接受拍计到最后一个 ReLU 输出读回完成拍，首尾计数；包含输入/权重初始写入、psum 初始化、raw 检查、SFU、最终读回及命令间隙，排除复位和首命令前空拍。命令占用与空隙的互斥分解不能再与重叠的 SRAM/array/MAC 统计相加。SRAM 字节数是两个实际端口事务，不是外部 DRAM 或全系统流量。

个人历史 `tb_cycles` 6611/4939 含复位/启动开销，不能与完整层 6606/4934 混用。仿真主机耗时、cycle 数、目标时钟、实现频率、板级延迟分别记录。未实现的频率/功耗/资源应为空或待测，不以估值填充课程表。

本表与 [PROJECT_STATUS](../PROJECT_STATUS.md)、[迁移记录](MIGRATION_2026.md)共同使用。迁移完成与功能回归通过均不表示全部课程目标完成。
