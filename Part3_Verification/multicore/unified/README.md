# 统一四核 RTL 的验证与复现

[实验结论](../../../docs/research/unified.md) · [硬件协议](../../../Part2_RTL/designs/multicore/unified/README.md) · [布线结果](../results/unified-ooc/README.md)

独立选核器的 [XSim 回放和复现](../../../docs/research/selector.md)另外核验了 576 次硬件决策。仅验证此归档可用 `python -B Part3_Verification/multicore/unified/run_selector.py --tag unified-selector-xsim --verify`。

从仓库根目录运行。验证归档只需 Python 3.10 或更高版本及标准库。重新仿真需要 Icarus Verilog 和 vvp。本次使用 Icarus Verilog 10.1。绘图可选，需要 Matplotlib。

## 检查归档

```powershell
$u = 'Part3_Verification/multicore/unified'
python -B "$u/export_ffn.py"
python -B -m unittest discover -s $u
python -B "$u/collect.py" --tag unified-check --verify
python -B "$u/report.py"
python -B "$u/phase_study.py" --verify
python -B "$u/history.py" --verify
python -B "$u/calendar_model.py" --verify --scan
```

[report.py](report.py) 逐份重验四个批次的日志、测试台、输入指纹和输出向量，再输出 24 对完整算子的双核、四核对照。加 `--plot docs/research` 重画论文插图。后三个命令检查模型研究，其中大规模位置扫描耗时较长。

| 归档 | 测试内容 |
|---|---|
| [unified-v1](../results/unified-v1/timings.csv) | 5 种时序 × 2 种核数 × 3 层，加一次 1→2→4 核的小规模切换和两次故意出错的对照 |
| [unified-long](../results/unified-long/timings.csv) | 每 1,024 条命令为一组，3 层 × 2 种核数 |
| [unified-edge](../results/unified-edge/timings.csv) | 两层 FFN 各两个在模型上探索得到的位置，各跑双核和四核 |
| [unified-clock](../results/unified-clock/timings.csv) | FFN2 采用固定时钟时间表的两个相位，各跑双核和四核。保留[实际编译的测试台](../results/unified-clock/calendar_tb.sv) |
| [unified-check](../results/unified-check/timings.csv) | 修正启动脚本的错误识别后，复跑切换和两项负对照，独立保存 |

每份 `run.json` 列出命令、工具版本及源文件哈希。源码哈希按 LF 归一化，向量、日志和读回文件另有逐字节哈希。`launcher.txt` 是该批次实际使用的启动脚本快照，只用于核对记录。`evidence.json` 按任务和输出类型记录读回文件，内容相同的文件按 SHA-256 去重。校验时根据标签和行号重排，逐个检查 32 位有符号数，拒绝缺行、重复、未知值和额外记录。计时表来自仿真日志，逐项比对独立时序模型后才导出。

本机 Icarus 在 `$fatal` 后仍可能返回 0。最早一批的启动器按退出码判断，误报了两次按预期触发的故障注入。其余任务在同一线程池中跑完。收集器重读原始日志，仅接受指定路径、层号和位置的故障。常规测试必须有唯一的通过标记、没有错误且计数完全一致。更新后的启动器也执行同样检查。可对照[原值错误](../results/unified-check/bad1/vvp.log)和[主机读回错误](../results/unified-check/bad2/vvp.log)。

## 重跑硬件仿真

下列示例将新工作放入 `Part3_Verification/work/unified`，验证后写入 `Part3_Verification/multicore/results`。每次使用新标签，避免覆盖归档。首次可只跑 quick。若工具不在 PATH 中，可指定 `--iverilog-bin`。

```powershell
$u = 'Part3_Verification/multicore/unified'
foreach ($suite in 'quick','main','long','edge','clock') {
    $tag = "unified-repeat-$suite"
    python -B "$u/run_unified.py" --suite $suite --tag $tag --workers 4
    if ($LASTEXITCODE -ne 0) { throw "Simulation failed for $tag" }
    python -B "$u/collect.py" --tag $tag
    if ($LASTEXITCODE -ne 0) { throw "Collection failed for $tag" }
    python -B "$u/collect.py" --tag $tag --verify
    if ($LASTEXITCODE -ne 0) { throw "Verification failed for $tag" }
}
```

main 与 long 可合并为 `--suite all`。每个批次只编译一次，单个仿真进程内用一个 DUT 连续执行选中的模式。完整三层序列只在开始时全局复位。quick 的 12 次拒绝检查覆盖输入尚未就绪、错误模式、重复标签、中途加入广播等情况，单独的协议预检在计时前复位。切换测试每层只取四个输出块，不纳入完整任务延迟。

## 真实整数参考

卷积沿用 [features.30 样本 0](../vectors/features30_sample0/manifest.json)。FFN 使用 [SST-2 样本 130 的历史指纹](../../../Part1_Models/bert_tiny/results/rtl_real.json)和两个独立的整数算子用例。[导出器](export_ffn.py)可从 [FFN1](vectors/ffn1/manifest.json) 和 [FFN2](vectors/ffn2/manifest.json) 反解出原始算子描述、输入、权重、常量和输出，按原格式计算指纹，并逐行重算整数点积。验证归档不依赖外部训练目录。

原始五个文件若另有保存，可执行 `python -B "$u/export_ffn.py" --cases <cases根目录> --out <新目录>`。预期相对路径为 `sst2/s0130/08_L0.ffn1` 和 `sst2/s0130/09_L0.ffn2`。两个层的输入分别加载，软件重定标与量化不计入当前周期。
