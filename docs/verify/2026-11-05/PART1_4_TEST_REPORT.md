# ECE284 Part1–4 实际测试与审查报告

审查日期：2026-11-05（America/Los_Angeles）。对象：`ECE284_Team_Last_Legendary_Minute`，分支 `main`，HEAD `01907130f849d750bd48e9973ed78ad3b3737d19`。本报告仅覆盖 Part1–4。

## 结论

**当前模型和合法输入下的 RTL 计算结果通过本轮实际测试；尚不建议把整个工程标为“任何人拿到即可一键复现、无需修正”。** 本轮发现两个直接阻断默认入口的问题，以及输入校验、结果判定和跨平台分发问题。它们没有被混同为模型准确率下降或当前卷积算错。

- **Part1：模型及数值指标通过，一键 Notebook 入口失败。** 新测 validation 为 **4598/5000 = 91.96%**；真实前向 28/28 量化器执行 W4A4；目标层 8→8、无后置 BN；三张新捕获样本最大恢复误差 **5.681421271219733e-7**。默认 Notebook 在源码字节哈希检查处停止。
- **Part2：当前 RTL 的结构、编译和功能通过，原 `run_checks.py` 入口失败。** 失败原因是 HW7 SRAM 文件 CRLF/LF 字节差异。独立审计入口对来源做了单独核验，再直接编译未改动的当前 RTL，结果通过。
- **Part3：现有课程模板实现的七阶段通过。** 新 `core/corelet` 指令接口在 XSim 和 Icarus 中实际运行，含累加、ReLU 写回及读回。格式错误数据的处理存在可复现漏洞；未取得本地独立确认的 2026 项目模板，不能把 2025 参考模板来源写成今年新发布文件。
- **Part4：当前模型到文本向量、RTL 输出的数值闭环通过；自动验收器需要加强。** 当前真实数据零 mismatch，但验收器可接受部分不合法完成记录、忽略已发现的 Icarus 编译失败，并且没有强制核对每个输入文件的 manifest 哈希。

本轮不修复生产代码，不重新训练，不运行 Quartus，不测试 Part5–7，不 commit/push。新增内容为本审计目录及实际测试生成记录。现有 `Part2_RTL/results/latest.json` 被原测试入口更新为本次真实 FAIL；旧报告保留，未改成虚假的 PASS。

## 1. 要求、版本和来源

要求来自仓库根 `ECE 284 Final Project要求.docx`，当前 SHA256：
`e8b5eb5404286c6039ba96db8bde6ca7ec27c8ecfa6eec93944a1ec03ff9e893`。

完整提取见 [要求原文及段落号](part3/requirements_docx_paragraphs.txt)。判定使用正文：

- Part1：VGG16 W4A4，准确率 >90%，至少一层 8 输入/8 输出，移除其后 BN；恢复的含 ReLU 结果与真实下一层 prehook 比较。正文要求 `<1e-5`，success 行写 `<1e-3`，本轮两项都核对，按较严格值报告。
- Part2：完整 MAC array、activation/weight SRAM、psum SRAM、L0、OFIFO、累加/ReLU SFU；无 IFIFO；`core=corelet+SRAM`；连接完成且编译无错误。
- Part3：使用项目 core_tb 模板，通过 core 端口完成 L1 装载、权重经 L0 到 PE、激活到 L0、PE 执行、OFIFO 到 psum、SFU 累加写回、SFU ReLU 写回七阶段；RTL+TB 编译无错误。
- Part4：生成 `input.txt/weight.txt/psum.txt`，应用于 core_tb 完成七阶段，输出与期望值零验证误差。

Word 第261段开始明确标为“25Fall / 去年的 final project”，不据此强制今年采用往年七个目录名或扣分规则。Word 内嵌的历史 PASS 字符串也不作为本轮测试证据。

本轮固定 checkpoint 是 `Part1_VGGnet/artifacts/runs/vgg16_qat_w4a4_20261031_011045/best.pt`，SHA256：
`cff2ffd760d19baa81150bf85ad7c92f4207938f6af36553b16fb323e1f61160`。

新课程接口与旧命令接口明确区分：

- 当前课程路径：`Part2_RTL/rtl/core.v` + `corelet.v`，`inst[33:0]` + `inst_relu`，默认 16-bit psum，四个 psum SRAM bank；使用 `Part3_TB/core_tb.v`。
- 保留的命令路径：`cmd_core.v` + `cmd_corelet.v`，32-bit psum，八个 psum SRAM bank；使用旧数值和完整层 TB。

当前 `core.v` SHA256 为 `35b2d8e378463886bcfb7d62dbcb8d2d0a0e72e63d57d846abfaf4a5447da0de`，`corelet.v` 为 `e21f200d54ae7b07084a823454643b63198c6fbbbd2b1d6dd9206391474846e0`。其余源码前后哈希见实际执行 JSON。本报告没有把旧命令接口的通过结果替代新课程接口结果，也不引用旧 FPGA 数字证明本轮版本。

## 2. 本轮实际执行结果

### Part1：模型、准确率、真实量化和新导出

详见 [Part1 机器结果](part1/result.json) 和 [Part1 详细审查](part1/findings.md)。

- 完整 validation 仅运行一次：4598/5000，91.96%；loss 0.5255859438717365。评估保留 fake quant，模型状态没有被评估修改。
- 28/28 个权重/激活量化器在真实前向中被调用，确实改变输入，并与整数编码乘 scale 一致。目标为 `features.27`，权重形状 `[8,8,3,3]`，bias=False，后接 Identity/ReLU；下一卷积 prehook 为 `features.30`。
- 现有训练记录为 200 个完整 epoch；45,000/5,000 train/validation 不重叠；best=epoch178、val91.96%，last=epoch200、val91.50%；checkpoint 内历史与日志一致。本轮没有优化器步进。
- 固定 validation 位置0/1/2重新运行 FP32 模型、捕获和导出，共384个输出值。最大误差分别为 `3.1485723184232484e-7`、`5.681421271219733e-7`、`2.143024744327704e-7`，均 `<1e-5` 和 `<1e-3`。
- 13 个不同单元测试通过。首轮两项因沙箱 Temp 写入失败，改用审计目录的临时目录后重跑这两项通过；未修改模型或测试源文件，未重复计数。
- **test=9179/10000=91.79% 是既有结果，不是本轮新测。** 已核对其 checkpoint 哈希及源码语义对应关系；本轮没有反复使用 test 调参或选模型。

模型的13个卷积加单个 `Linear(512,10)` 分类头与用户 HW3 及当前课程 `ece284fa26/software/models/vgg.py` 的 CIFAR VGG16 实现一致，不能仅按 ImageNet 的三层 FC 形式判它“不是 VGG16”。课程依据见 [当前课程模型](<F:/projects/zynq_research/ECE 284/homework/ece284fa26/software/models/vgg.py:20>)。

### Part2：真实入口失败与独立硬件测试

首先原样执行 `Part2_RTL/run_checks.py`：**FAIL，进入编译前即停止**，原文为 `HW7 source differs from supplied original`。见 [原入口执行记录](commands/part2.json) 和 [完整日志](commands/part2.log)。

随后在独立审计脚本中验证：当前 SRAM 仅把26行 LF 改成 CRLF；规范化后 SHA 与提供的 HW7 原文件和历史固定 SHA 三者相等。没有改写生产文件，也没有修改原入口的校验。编译器接收当前磁盘上的 RTL，得到：

- 课程 `core`、不含 SRAM 的课程 `corelet`，以及旧命令接口 core/corelet 均新编译、展开通过；未报告编译/展开警告或错误。
- SRAM：263 checks，6个边界地址、8个 bank、2048深度。
- 旧命令 core 集成：1353 checks、31 vectors、271 commands；含9个核位置及8通道 ReLU 顺序检查。
- 独立算术：3584个 PE 标量、768个 core 标量、24个 SFU 标量通过。
- 使用**本轮 Part1 新导出**进行旧命令路径的3图×2调度测试，共768 raw +768 ReLU，零 mismatch。
- SRAM/core 两个故意错误期望值被拒绝。新课程路径的功能结果见下一节，不能用以上旧接口计数替代。

证据：[直接 HDL 测试结果](part2/direct_hdl_result.json)、[审计脚本](run_part2_direct.py)。这里的 PASS 表示实际 RTL 测试通过，不意味着原 `run_checks.py` 已被修复；原入口失败继续保留。

### Part3/4：当前课程路径的两种仿真器和提交式运行

实际工具为 Vivado XSim 2018.3、Windows Icarus Verilog 10.1。编译使用 Verilog-2001；课程 corelet 不含 scratchpad SRAM，无 IFIFO。`inst_relu` 是已记录的新增控制位，当前正文未禁止额外端口。当前16-bit psum 对 U4×S4、8通道×3×3的最坏绝对累加上界8640足够，不因从旧32-bit路径改为16-bit就认定溢出。

原样运行现有模板 runner：**22种用例，每种由 XSim 和 Icarus 各运行一次，共44次仿真全部符合预期。**

- 10个正例/仿真器：3图×2套命名且检查中间结果，另有两套默认模式、另一张图按 README 文件名替换，以及注释/空行/CRLF格式。
- 12个负例/仿真器：改坏期望、权重、激活，截断期望文件，换入另一张图的期望值，文件名歧义等，全部被正确拒绝。
- 六次带中间结果的正例，每次420个向量检查，覆盖324个 raw 部分和、16个累计值、16个最终值以及累计/ReLU SRAM 写回读回。每个向量包含8个通道。默认模式64项检查。计数重复命名和仿真器，不能写成44个不同样本。
- 所有本轮真实仿真原生退出码为0；负例由 FAIL/错误检查判断。下面关于非零退出码误判的发现来自单独的工具故障探针，不能冒充真实仿真器本轮出错。

见 [22用例×双仿真器报告](template/template-tb-20261105T204312Z-d26b8c/summary.json) 与 [入口日志](commands/template.log)。

提交式目录测试也实际通过：新组装 `hardware/verilog,datafiles,sim/filelist`，从其 `sim/` 使用相对路径编译；XSim 正例通过、损坏 psum 被拒绝、换入另一张真实图通过；Icarus `iverilog -o compiled -c filelist` + `vvp compiled` 通过，并生成 VCD。见 [提交式执行记录](commands/submission.json) / [日志](commands/submission.log)。这只是本地可复现实验，没有上传或提交课程作业。

此外只在全新私有副本中重跑7种 RTL 变异：权重位错误、输出通道交换、漏加一个核位置、关闭 ReLU、写回置零、激活错误有符号解释、FIFO读指针卡住。每种在默认/中间结果两种模式各跑一次，**14/14 均被检测出**。真实源码前后哈希一致。见 [RTL 故障注入结果](rtl_fault_tests.json)。

### Part4：独立参考与新模型数据关联

详见 [Part4 机器结果](part4/result.json) 和 [独立参考核验](part4/audit-reference.json)。独立审计使用 NumPy 整数运算，未导入被审计生成器的 golden 算法来生成答案。

- 所有3个原生样本的 raw、ReLU、逐核位置部分和匹配；两套模板命名的输入、权重、324×8 raw、16×8累计、16×8 ReLU及144个累加地址逐一解包比较，零差异。
- 当前工作树 source/vector 的声明哈希全部匹配。三图累计范围分别为 `[-127,225]`、`[-132,302]`、`[-93,200]`。
- 本轮新 CPU 导出的24个数据文件与当前声明来源逐字节相同；由新导出重新生成的60个模板文件也与当前 RTL 刺激逐字节相同。因此本轮模型执行与当前课程 RTL 数据有真实关联。
- 25个 Part4 单元测试通过；没有把 Part5 预检测试算入本轮。

证据：[新捕获→现有模板的数据关联](part4/fresh-linkage.json)、[新生成日志](part4/fresh-generator.log)、[单元测试](part4/unittest.log)。

## 3. 发现的问题及修复验收建议

### F01 · P1 · 默认 Notebook Run All 被源码字节哈希检查阻断

位置：`Part1_VGGnet/ECE284_Part1.ipynb:164–165`，调用位于311附近。原函数实测抛出 `ValueError: Source does not match the checkpoint: software\\__init__.py`。

12个原始字节哈希均不同；LF规范化后10个一致，另两个 `uniform.py/train.py` 与可核验的训练原源码仅注释/格式不同，Python AST 相同。模型计算并未因此改变，但用户按 README 直接 Run All 会失败。

建议：定义可复现的源码版本/规范化规则，并为已审查的注释修改建立可追溯记录，保留原始字节哈希；不能直接关闭来源校验。验收应包括当前 Windows checkout 和 LF checkout 都能通过来源检查，真实量化逻辑改动仍会被阻止。证据：[源码来源检查](part1/source_provenance.json)、[实际失败日志](part1/source_probe.log)。

### F02 · P1 · Part2 默认回归入口因 SRAM 换行变化提前退出

位置：`Part2_RTL/run_checks.py` 的 `HW7_SHA` 和 main 内首个 SRAM hash 检查。当前 raw SHA=`bbb4d499...`，CRLF→LF 后=`fb969e80...`，与原始 HW7 文件一致。没有硬件内容差异。

建议：对引用源采用字节保持的 Git 属性，或在明确记录 raw SHA 的同时采用统一 LF 内容哈希。验收：原始入口在两类 checkout 都能进入编译、完成全部检查；改变 SRAM 真实语义仍应被拒绝。证据：[原始失败](commands/part2.log)、[独立核对及编译](part2/direct_hdl_result.json)。

### F03 · P2 · 本地 rtl.zip 与当前被测试的 RTL 不一致

`Part2_RTL/rtl.zip` 内 `core.v/corelet.v/course_sram.v` 与当前文件即使规范化换行仍不同；缺少重命名后的 `cmd_core/cmd_corelet`。其中 core 保留旧命令接口。该 ZIP 是预先存在的本地未跟踪文件，不等于当前 Git 中的正式提交包；风险在于直接把它发给队友或用于提交。

本轮实际将 ZIP 中9个 RTL 文件提取到独立目录，与当前 core_tb 一起编译：**Icarus 退出码6，缺少 `inst/inst_relu/ofifo_valid/D_xmem/sfp_out/reset` 六个端口，并有4个缺少参数的警告。** 因此它确实不能作为当前课程路径的交付源码。

建议：明确标为旧归档，或从已验收版本重新生成独立交付包并验证。不要将此 ZIP 的旧 core 与当前课程 core_tb 混用。原始文件未更改。证据：[归档比对](archive_check.json)、[实际编译结果](part3/archive_probe.json)、[编译日志](part3/archive_probe.log)。

### F04 · P2 · core_tb 对部分畸形输入存在假通过或矛盾标记

位置：`Part3_TB/core_tb.v:205–206,311–314,628–631`。本轮在未改动 RTL/TB 上实际复现：

- 把128-bit期望行前面加一个有效位，形成129-bit数据，读入时静默截断，仍打印 PASS，无 FILE_ERROR。
- 在16个正确输出后追加非二进制行，打印 FILE_ERROR，却没有计入最终 errors，随后又打印 CORE_TB_PASS。现有 Python runner 会因 FILE_ERROR 拒绝它，但直接按课程 Icarus 流程只看 PASS 行的使用者可能误判。
- 第37行多余 activation 被忽略，未进行严格完整长度检查。

建议：解析时核对实际二进制位数和记录数，所有解析错误统一计入最终失败；全程只产生一个一致的最终状态。验收：上述坏文件必须明确 FAIL，正常注释/空行/CRLF继续 PASS。证据：[真实仿真探针](part3/parser_probes.json) 与同目录各 case `.log`。

### F05 · P2 · Python runner 的完成判定不足，可能漏报工具失败

位置：`Part4_Verification/scripts/run_template_tb.py:134–150,199,208–215,225`；`Part3_TB/make_submission.py:53–55,97–98,127–130` 有类似问题。

对实际 runner 的工具调用作隔离 mock 后可复现：仿真器返回37，或输出 `CORE_TB_PASS errors=19 checks=0`，仍能得到最终 exit0/statusPASS。可用 Icarus 编译失败返回17时，runner 将其略过，仍可总体 PASS。部分重复/伪造 PASS 字串和 PASS 后 fatal 也未被严格拒绝。

这些是**验收器故障注入测试，不是本轮真实 RTL 仿真发生了上述错误**。本轮44次真实运行的退出码、检查数和编译状态已另外逐项审阅，均符合预期。

建议：正例要求工具成功退出、唯一精确 PASS 行、errors=0、预期检查数；发现工具但编译失败时整体失败或明确降级为未完成。负例仍需明确预期错误标记，不能仅凭非零退出码通过。证据：[runner 探针](part4/audit-reference.json) 和 `part4/probe-*.log`。

### F06 · P2 · 模板 runner 未核对实际刺激文件与 manifest 的关联

位置：`Part4_Verification/scripts/run_template_tb.py:165–179`。程序读取样本名称并记录 manifest 自身 SHA，但不校验所声明的每个输入文件及捕获来源 SHA。

把样本0的整套输入和期望一致地换成样本1，数学 oracle 仍通过；保留旧 manifest 会出现8个声明哈希不一致，但工具 mock 下 runner 仍总体 PASS。这会让“测试了三个不同声明样本”成为未经核验的说法。本轮已在独立审计中核对全部哈希及新捕获，所以本轮数据结论不受此缺口影响。

建议：普通运行先验证 checkpoint→capture manifest→每个向量文件；故意破坏数据的负例使用明确独立流程。验收：一致替换但不更新 manifest 应在仿真前失败。证据：`part4/probe-stale-manifest.log`、[独立审计结果](part4/audit-reference.json)。

### F07 · P2 · 原生/历史向量在 LF checkout 中无法通过来源哈希

当前 Windows 原生十进制文件使用 CRLF，manifest固定其 raw hash；Git对象中的文件为 LF，相关目录缺少保持字节的属性。使用实际 `git cat-file blob HEAD:path` 导出的字节，在全新副本运行当前生成器会失败：`GENERATOR_FAIL sample_00000/input.txt SHA256 differs from its manifest`。旧 `vgg-one-epoch` preflight 同样失败。

当前 `course-template-best` 自身的 `.gitattributes` 已保护其60个模板文件，其 Git对象哈希通过，因此**直接运行已生成的课程模板向量与从原生数据重新生成是不同的分发路径**。

建议：为所有 hash-pinned 原生文本建立一致字节策略，并在独立 LF 环境验证生成与仿真。不要仅在本机工作树验证。证据：[跨平台字节探针](part4/audit-portability.json)、[原始 Git 字节生成器失败日志](part4/git-blob-generator.log)。

### F08 · P3 · 部分来源元数据与环境说明过时

模板 manifest 记录的生成器 SHA为 `1744b5c...`，当前为 `089ca46d...`，LF规范化后仍不同。历史变动仅涉及来源路径记录，本轮重新生成60个数据文件逐字节相同，因此不是数值问题。部分 README 仍称本机未安装 Icarus，而本轮实际执行了 Windows Icarus 10.1。

建议：重新生成或补记经过核验的生成器版本关联；更新环境说明，保留旧记录的历史身份。

## 4. 修复顺序及验收边界

1. 先修 F01/F02/F07 的来源与换行规则，保证 Notebook、Part2入口和原生向量生成在实际交付环境可运行；同时处理旧 rtl.zip 的混用风险。
2. 修 F04/F05/F06，要求坏文件、错误工具退出及数据来源不一致均被明确拒绝；保留本轮正常样本结果。
3. 使用修复后的正式入口重跑本轮代表性正例/负例及提交式目录测试；再更新各 Part 的“可一键复现”状态。无需为这些问题重新训练模型或更改 MAC 算术。

本轮合法向量的通过结果不是所有输入组合的形式化证明。当前三张图验证的是选定8→8卷积层，不是整个 VGG 网络硬件推理。功能仿真的时钟周期和测试耗时不是 FPGA Fmax、布局布线时序或功耗。Part5/Alpha/最终报告中的其他声明未在本轮重审。

## 5. 执行与保全

测试命令、退出码、日志路径和源码前后 SHA 可在以下入口复查：

- [Part1：新验证、新导出、单元测试及来源](part1/result.json)
- [Part2：原始入口失败](commands/part2.json)；[当前 RTL 直接测试](part2/direct_hdl_result.json)
- [Part3/4：双仿真器模板回归](commands/template.json)；[提交式相对路径测试](commands/submission.json)
- [独立参考、来源、跨平台及 runner 测试](part4/result.json)
- [七种 RTL 故障的14次检查](rtl_fault_tests.json)
- [进程结束快照](process_snapshot.json)

生产模型、checkpoint、RTL、testbench、训练日志和向量未被修改；原测试入口生成的新失败报告及 latest 指针变化被保留。其余 Git 原有未跟踪内容未删除或提交。初次沙箱下 CIM/Icarus 启动受限，实际 EDA 经主机执行完成；原生环境错误没有计作设计失败。所有本轮验证与仿真实验均已结束；本轮未启动训练或远端任务，未查询远端进程状态。
