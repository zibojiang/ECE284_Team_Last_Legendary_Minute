# Part3 · Verification

本目录将原 Part3_TB 与 Part4_Verification 合并，集中保存 testbench、独立整数参考模型、测试向量、仿真校验和提交打包工具。硬件源码仍由 Part2_RTL 的 filelist 选择。

## 目录与数据流

```text
Part3_Verification/
  run.py                    初版 A 的模板 / 数值回归入口
  run_design.py             团队各硬件设计的统一入口
  make_submission.py        把初版 A 打包成课程提交的格式（目前不用）
  core_tb.v                 初版 A 的七阶段 testbench
  pipelined/                单核基准（流水线版）的 testbench 和回归
  sim_tools.py              工具发现、进程、日志及 filelist 辅助
  tb/                       数值边界 testbench
  filelists/                数值测试编译清单
  model/                    独立整数卷积与 lane 编码
  scripts/                  向量生成、仿真驱动与结果校验
  tests/                    golden、来源和工具逻辑测试
  vectors/                  固定输入、参考答案及原始 manifest
  evidence/                 归档验证结果
  work/                     可重建仿真与打包产物（Git 忽略）
```

主流程：Part1 模型整数导出 → 独立 Python golden → 模板向量 → core_tb 驱动 Part2 core → Python 和 TB 校验结果。

[core_tb.v](core_tb.v) 保留课程七阶段：写入 activation/weight、装载权重、装载 activation、执行阵列、OFIFO 写回、SFU 累加、ReLU 与结果读回。RTL 清单见 [Part2 core.f](../Part2_RTL/filelists/core.f)。

## 运行

从仓库根目录执行；按本机安装修改工具路径：

```powershell
$py = 'F:\Anaconda\python.exe'
$vivado = 'F:\Vivado\Vivado\2018.3\bin'
& $py -B -m unittest discover -s Part3_Verification/tests -v
& $py -B Part3_Verification/run.py --vivado-bin $vivado
& $py -B Part3_Verification/run.py --numeric --vivado-bin $vivado --check-failure-paths
& $py -B Part3_Verification/scripts/run_fault_tests.py --tag my-faults
```

`run.py` 默认调用 [run_template_tb.py](scripts/run_template_tb.py)，覆盖三张图、两种文件命名、完整中间值及坏输入检测。完整套件每个模拟器 22 例：10 个正常输入、12 个预期失败。XSim 为主，PATH 有 Icarus 时同跑；实际范围以每次 summary 为准。

`--numeric` 必须放在 run.py 后的第一个参数位置，调用 [verify_course_numeric.py](scripts/verify_course_numeric.py)，检查有符号/无符号编码、累加回绕、SFU 加法与 ReLU，并支持错误注入。

[run_fault_tests.py](scripts/run_fault_tests.py) 按课程命令运行 33 个文件级用例和 7 个 RTL 变异，用来确认正常输入能通过、损坏的输入和被改坏的 RTL 都会失败。32 位 RTL 在 Icarus 10.2 上的结果见 [fault-tests-32b-icarus102](evidence/fault-tests-32b-icarus102/summary.json)。

[make_submission.py](make_submission.py) 从当前 RTL、TB 和向量生成 hardware/{verilog,datafiles,sim}，从生成包内验证正常数据通过、损坏 golden 失败、替换样本通过。包里是初版 A，不含流水线版和团队设计。本项目不需要提交给助教，这个脚本目前不用。

## 流水线与 padding-skip

单核基准（流水线版）和 padding-skip 使用 [pipelined](pipelined/README.md) 下的 TB、完整回归及周期分析工具。其硬件 filelist 位于 Part2_RTL/designs/pipelined；Quartus 打包器位于 Part4_FPGA/pipelined。

## 团队架构验证

### 单阵列 WS / OS 数据流性能

[dataflow](dataflow/README.md) 使用同一卷积张量比较单个 8×8 阵列的 WS、OS in-place 与 OS tap-wise。入口为 `python -B Part3_Verification/dataflow/run_compare.py`。32 输出通道任务分别为 4,916 / 3,244 / 5,996 周期；[性能报告](dataflow/PERFORMANCE_REPORT.md) 解释原位部分和累加的收益、展开输入的成本和各阶段瓶颈。三者有相同有效 MAC 数及计时边界；这是独立于多核实验的新匹配基准，不测实际 FPGA 频率。

### 多核同负载性能

[以流水线单核为基准的加速比](multicore/SPEEDUP_REPORT.md)把流水线版和多核放在同一个卷积上比较，部分和都是 32 位：四核是最快的流水线单核的 5.35 倍，八核是 8.79 倍。入口为 `python -B Part3_Verification/multicore/run_speedup.py`。下面几段里的“单核”是多核测试平台自带的单核配置，计算核来自团队基线 B。

[multicore](multicore/README.md) 提供独立的 1/2/4 个 8×8 核性能基准：统一卷积数据、整数 golden、阶段周期、加速比和并行效率。入口为 `python -B Part3_Verification/multicore/run_perf.py`；[2026-12-05 性能报告](multicore/PERFORMANCE_REPORT.md) 包含 18 组实测结果和共享命令入口瓶颈分析。

新增的 [autonomous RTL](../Part2_RTL/designs/multicore/autonomous/README.md) 在每个核内实现真实控制状态机，START 后独立生成逐拍控制，外部数据仍经过同一个 host 入口。使用 `python -B Part3_Verification/multicore/run_autonomous.py` 重跑相同输入与权重；[自主控制版本报告](multicore/AUTONOMOUS_REPORT.md) 记录新旧架构的对比、主机间隔与协议验证。32 输出通道任务的 1/2/4 核为 9,120 / 4,818 / 2,667 周期，四核相对该版本单核加速 3.4196×、并行效率 85.49%。这些是同频假设下的 RTL 周期结果；新增设计仅有单核 OOC 综合，尚无布局布线或上板频率数据。

[fused RTL](../Part2_RTL/designs/multicore/fused/README.md) 在此基础上只替换每核时序器，把读、发射和写回重叠执行，并且只发射会被读取的向量。使用 `python -B Part3_Verification/multicore/run_fused.py` 重跑相同输入与权重；[融合调度报告](multicore/FUSED_REPORT.md) 记录三代设计的对比、两种主机顺序、故障注入和综合结果。32 输出通道任务的 1/2/4 核为 2,232 / 1,374 / 945 周期，相对原始直接命令单核为 4.08× / 6.63× / 9.64×；主机改用连续顺序后四核为 891 周期（10.23×）。同样是 RTL 周期结果：单核 OOC 综合通过，2/4 核综合发现共享 wrapper 的一个组合环告警（autonomous 版本同样存在），尚未修复。

```powershell
python -B Part3_Verification/run_design.py --design team_baseline --check-only
python -B Part3_Verification/run_design.py --design team_baseline
python -B Part3_Verification/run_design.py --design output_stationary
python -B Part3_Verification/run_design.py --design multicore
python -B Part3_Verification/run_design.py --design differential --prepare-only
```

实际源码与配套 TB 位于 [Part2_RTL/designs](../Part2_RTL/designs/README.md)。`--check-only` 校验来源与独立 filelist；`--tool-dir` 指定 Icarus 目录。差分 `--prepare-only` 生成向量、编译完整帧 TB 并运行小型控制测试；完整帧回放需 `--design differential -- --differential`。这些设计的默认日志位于 Part2_RTL/work/designs/。

## 向量、golden 与通过条件

[gen_template_vectors.py](scripts/gen_template_vectors.py) 校验 Part1 导出 manifest/hash，用独立整数循环生成 golden，并逐值核对中间与最终输出。已有向量的 RTL 验证无需 checkpoint、CIFAR 数据集或 PyTorch。

[course-template-psum32](vectors/course-template-psum32/) 保存三图，每图有 v2026 与 v2025 两种命名格式，psum 每 lane 32 bit、每行 256 位。默认 psum_bw=32；重新生成应写入新工作目录：

```powershell
& $py -B Part3_Verification/scripts/gen_template_vectors.py --out Part3_Verification/work/new-template-vectors
```

课程模板的 psum 默认是 16 bit。如果拿到 16-bit 格式的 psum 文件，编译时覆盖 testbench 参数，RTL 会一起切换：`iverilog -Pcore_tb.psum_bw=16 …`。[course-template-best](vectors/course-template-best/) 是 16-bit 存档，不再使用，见 [16 位存档](../docs/PSUM16_ARCHIVE.md)。

每个输入角色必须恰好有一种合法命名。正常输入必须出现 CORE_TB_PASS 且 errors=0；错误输入必须按预期失败。仅模拟器退出码不能证明功能通过。完整检查包含 420 项，默认 TA 模式包含 64 项；统计窗口在日志中分别记录。

[course_integer.py](model/course_integer.py) 提供独立整数卷积与打包逻辑，[tests](tests/) 覆盖输入身份、数据损坏和失败路径。流式性能比较使用 [Alpha2](../docs/part6/alpha2/README.md)。

## 归档与来源

原 vectors 和 evidence 的文件字节、hash 及历史路径记录保留。冻结 manifest 中旧目录名记录生成时的来源；当前运行器使用新目录，并继续保留 Part1 旧路径的明确映射与内容校验。旧 vgg-one-epoch 目录用于历史追溯。

本次合并与运行检查见 [验证合并记录](../docs/integration/VERIFICATION_MERGE.md)。课程模板和 HW7 文件的原作者声明仍适用；包含这些文件的提交包用于私有仓库和课程私下提交。
