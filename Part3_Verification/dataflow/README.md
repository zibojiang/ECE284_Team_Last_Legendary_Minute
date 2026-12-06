# 单个 8×8 阵列：WS 与两种 OS 调度

本目录使用同一卷积张量、同一整数 golden、同一阵列规模与精度，测量完整 core 接口周期。比较对象是 WS、OS in-place、OS tap-wise；结果和瓶颈解释见 [性能报告](PERFORMANCE_REPORT.md)。

## 统一条件

- 一个 8×8 阵列，64 个 PE；U4 激活、S4 权重、32-bit 有符号部分和。
- Cin=8，输出 4×4，3×3 卷积，padding=1，最后执行 ReLU；Cout=32/64，种子 7/23/284。
- FIFO 深度统一为 16，XMEM 为 32-bit 单口、PMEM 为 256-bit 单口。OS 额外具有 IFIFO，因此不声称总面积或总缓冲容量相同。
- 所有输入/权重装载、阵列控制、排空/卸载、部分和处理、ReLU、最终输出读回和分块末尾 idle 均计时。只有最初 reset 不计入。
- 输入事先按各自硬件接口布局打包，CPU 打包和实际 PS/DDR/DMA 时间不计入；所有打包后扩展数据的 SRAM 写入均计入。结论是接口级 RTL 周期比较。

WS 每个 tap 只计算 16 个有效输出像素。OS 每个像素块含 8 个像素，按 72 个归约项计算两个像素块。三种调度每个八输出通道分块都执行 144 次阵列向量发射，即 9,216 次 dense MAC；包括相同的 padding 零值运算，没有一方额外跳过零值。

WS 和 OS tap-wise 将各 tap 结果写入 PMEM，再由 SFU 合并。OS in-place 保留阵列中的部分和，完成所有 tap 后才卸载，因此不需要这一步 SFU 跨 tap 累加。两种 OS 使用同一份 RTL，只改变合法调度。

## 运行

从项目根目录执行，Python 3.10+、Icarus Verilog（本机使用 10.1）：

```powershell
# 默认18组：Cout32/64 × 三个种子 × WS/OS in-place/OS tap-wise。
python -B Part3_Verification/dataflow/run_compare.py --tag my-dataflow

# 单个八输出通道分块的三模式 smoke。
python -B Part3_Verification/dataflow/run_compare.py --output-channels 8 --seeds 7 --tag my-smoke

# 独立解析/整数布局与计数检查。
python -B -m unittest discover -s Part3_Verification/dataflow/tests -v

# 使用上次编译的真实TB，分别注入raw/ReLU golden单比特错误。
python -B Part3_Verification/dataflow/check_failure_detection.py Part3_Verification/dataflow/results/my-dataflow/summary.json

# 可选图表，需要 matplotlib。
python -B Part3_Verification/dataflow/plot_results.py Part3_Verification/dataflow/results/my-dataflow/summary.json
```

工具路径可用 `--iverilog-bin F:/iverilog/bin` 指定。`--jobs 1/2/3` 控制独立仿真进程数，默认 3；该参数只影响宿主机等待时间，不影响任何 RTL 时钟或计数。每次使用新 tag，禁止覆盖证据。

`results/<tag>` 保存输入、读回、日志、CSV/JSON、源码 hash；`Part3_Verification/work/dataflow/<tag>` 保存可重建的编译副本并由 Git 忽略。新证据和源码通过 `.gitattributes` 保留字节，避免换行转换破坏 hash。

fixture 目录中的 `fixture.json` 和 `acc_addr.hex` 保留共享多核生成器的原始格式，便于核对相同数学输入；其中旧调度的发射量和地址表不适用于本实验。本实验的布局、有效 MAC 数和计时指标以 `dataflow_fixture.json`、运行日志及顶层 `summary.json` 为准。

## 源码与验证

- [run_compare.py](run_compare.py)：验证来源、分别编译 WS/OS、运行三种调度、严格检查计数及逐值结果。
- [vectors.py](vectors.py)：由同一张量生成两种物理布局；复用已有独立空间卷积参考，并用解包后的 OS 图像再次交叉检查。
- [dataflow_perf_tb.v](tb/dataflow_perf_tb.v)：直接驱动 core 接口，逐边沿计数；11 个互斥阶段加总必须等于总周期，检查 FIFO、错误状态及超时。
- [测试](tests/test_dataflow.py)：手算边界样例、S4 极值、布局损坏拒绝和真实计数记录的负向解析检查。

WS 源于 [team_baseline](../../Part2_RTL/designs/team_baseline/README.md)，OS 源于 [output_stationary](../../Part2_RTL/designs/output_stationary/README.md)。乘加、基础 FIFO、L0、OFIFO、SFU 和 SRAM 模型的来源字节相同。运行器只在 work 副本中应用已有 SRAM 显式 wire 端口修复，不修改来源 RTL 或团队仓库，也不使用多核自主控制器。

raw 检查利用 ReLU 必需的 PMEM 读取；最终 ReLU 输出逐个通过 PMEM 端口读取。两者均有 TB 逐 lane 检查及 Python 按 tag/pixel 重组后的独立比较，没有用内部算术信号代替最终输出。
