# 与 CPU、GPU 比较单次卷积延迟

**结论**　这次在 i7-14700KF 和 RTX 4080 SUPER 上实测了同一层。八核 FPGA 复用权重时需要 2,245 拍，按 100 MHz 换算为 **22.45 µs**。相对于 CPU 的 23.30 µs 和 GPU 的 30.70 µs，同一份输入的单次延迟比预计为 **1.04× 和 1.37×**。首次加载权重时需要 38.42 µs，慢于两个数据已驻留的软件基准。当前无法证明实板端到端更快。

**后续（2026-12-23）：** 接了 2 个 AXI DMA 的八核版已经在板上测过。权重常驻时，从启动 DMA 到结果写进 DDR 是 26.66 µs，到板上的 ARM 可以读结果是 28.96 µs，比上面的 CPU 慢，和 GPU 单次同步调用接近。ARM 把 32 KB 结果全部读完要到 47.32 µs。见 [8 核接 2 个 DMA](DUAL_DMA_REPORT.md)。

[交互式加速比计算器](results/platforms-v1/index.html) · [汇总表](results/platforms-v1/estimates.csv) · [计时配置与样本统计](results/platforms-v1/estimates.json) · [上一版硬件报告](LOCAL_ACCUM_REPORT.md)

## 比较的工作量

固定 CIFAR-10 导出样本 0 及训练后的 VGG16 `features.30` 权重。batch=1，输入 8×4×4，输出 512×4×4，卷积核 3×3，填充和步长均为 1，无偏置，卷积后取 ReLU。每次 589,824 个稠密 MAC。不含 BN、完整模型、量化打包和布局转换。

- RTL 按 U4 输入、S4 权重和 S32 累加运行。两个软件平台将相同的整数码精确表示为 FP32，关闭 TF32，用 PyTorch 运行 conv2d 与 ReLU。软件测量不代表原生 INT4 内核的极限性能。
- 输入、权重和两份期望结果均用 SHA-256 绑定到[同一组向量](vectors/features30_sample0/manifest.json)。软件在计时段前后分别对照 8,192 个卷积原值和 8,192 个 ReLU 值，RTL 按 tag 和像素重排后逐项核对。
- 软件延迟采用数据已驻留的单次调用墙钟时间。GPU 每次调用等待完成。FPGA 从首次 ALLOC 到末次 RELEASE 复位排空，包括接口加载、执行和读回，假设主机能持续供数。板级时钟、PS 调度、真实 DDR/DMA、额外等待和外部 I/O 时序均未验证。

## 计算方法

```text
T_fpga_estimate_us = RTL_cycles / clock_MHz + extra_board_us
speedup            = measured_software_median_us / T_fpga_estimate_us
break_even_us      = measured_software_median_us - RTL_cycles / clock_MHz
```

大于 1 表示该假设下硬件更快。分母的额外开销只包含尚未计入 RTL 周期的非重叠时间。若实板已直接测出从提交到结果可用的总时长，直接替换整个分母，避免重复加算传输。

| 512 通道同一请求 | RTL 周期 | 100 MHz 估算 | CPU / FPGA | GPU / FPGA |
|---|---:|---:|---:|---:|
| 旧四核，32 位写权重 | 6,241 | 62.41 µs | 0.37× | 0.49× |
| 新四核，首次加载 | 4,885 | 48.85 µs | 0.48× | 0.63× |
| 新四核，权重复用 | 4,201 | 42.01 µs | 0.55× | 0.73× |
| 新八核，首次加载 | 3,842 | 38.42 µs | 0.61× | 0.80× |
| 新八核，权重复用 | 2,245 | 22.45 µs | **1.04×** | **1.37×** |

八核权重复用时，相对 CPU 只有 **0.85 µs** 额外开销余量，相对 GPU 有 **8.25 µs**。即使板上达到 100 MHz，额外增加 1 µs 就会使 CPU 比值降到约 0.99×。若连续处理 N 张图并在首次加载后保留模型，每张图的平均 RTL 周期为 `(3842 + (N - 1) × 2245) / N`。在忽略额外开销的前提下，至少 19 张才能低于 CPU 中位数，至少 2 张才能低于 GPU 单次同步中位数。这里假设每张图完整提交并等待，不涉及跨样本并行。

**吞吐量另计。** 同一 GPU 在 CUDA Graph 中把 64 个独立 batch=1 前向连续执行，设备事件时间折合每次 **8.48 µs**。这说明连续提交时 GPU 有明显优势。不能将单次同步的 1.37× 写成持续吞吐加速比。

## 软件平台实测

Windows 11，Intel Core i7-14700KF，RTX 4080 SUPER，PyTorch 2.14.0+cu130，驱动 617.42。CPU 比较 1、2、4、8、20 线程，两个平台均比较 NCHW 和 channels_last。GPU 另比较 eager 与 CUDA Graph。每组先预热 100 次，独立启动三个进程依次测量，每次 5×100 个计时样本。合并相同配置的 1,500 个计时样本，按中位数在每类中选择最快配置。P95 用最近秩。原始记录见[第 1 轮](results/host-f30-v1/summary.csv)、[第 2 轮](results/host-f30-v2/summary.csv)、[第 3 轮](results/host-f30-v3/summary.csv)，各轮 `summary.json` 内保留逐次时间。

| 路径 | 最快配置 | 中位数 | P95 |
|---|---|---:|---:|
| CPU 数据驻留 | 8 线程，channels_last | 23.30 µs | 26.10 µs |
| GPU 数据驻留，单次同步 | CUDA Graph，NCHW | 30.70 µs | 32.70 µs |
| GPU 权重驻留，传输入输出 | CUDA Graph，NCHW | 78.90 µs | 114.00 µs |
| GPU 传输入、权重和输出 | CUDA Graph，channels_last | 74.40 µs | 115.80 µs |
| GPU 数据驻留，连续执行 | CUDA Graph，NCHW，每组 64 次 | 8.48 µs/次 | 9.28 µs/次 |

GPU 传输用预分配的锁页主机内存，拷贝输入和 ReLU 结果，完整传输还拷贝权重。两种传输测试选中了不同布局，轮次间也有波动。不能将两行相减推断权重传输成本。主表使用软件数据驻留时间作为较强的参考，真实系统比较还需要对齐两端的传输边界。

## 硬件改进与代价

[主机接口](../../Part2_RTL/designs/multicore/packed_weights/rtl/autonomous_multicore.v) 采用 64 位写数据，每拍在偶数权重地址写两个相邻的 32 位字，低字在前。512 通道的权重传输由 4,608 次降至 2,304 次，同样四核首次加载比上一版减少 21.73% 周期。带宽增加是该收益的一部分。这里只实现了 RTL 事务接口，尚未实现板级 AXI DMA。

[存储核心](../../Part2_RTL/designs/multicore/packed_weights/rtl/core.v) 每核保留 16 个权重槽。地址按 `(tag-1)>>2` 分槽，tag 为 1–64。按相同核心顺序、模型和标签映射复用。每张图都重新广播 36 个输入字，权重命中后零次写入。替换模型时需全局复位或重新装载变更的权重。部分写入、错序写入、错误标签等情形具有启动或写入保护。时序器每块仍忙 234 拍。冷、热任务分别需要 3,556、1,252 次主机事务。

八核的改动还包括独立的[累加地址计数器](../../Part2_RTL/designs/multicore/packed_weights/indexed/core.v)。主机读地址与累加器更新解耦，按实际弹出的向量递增，保持每块 144 次更新。两种八核在相同仿真条件下的计数和输出一致。Vivado 2018.3 在 xc7z020clg400-2 上得到如下布线后结果。

| 实现 | LUT | FF | BRAM | 100 MHz 建立裕量 | 保持裕量 |
|---|---:|---:|---:|---:|---:|
| [四核打包](results/packed-ooc/c4/summary.json) | 14,936 | 9,304 | 8 | +0.094 ns | +0.059 ns |
| [八核初版](results/packed-ooc/c8/summary.json) | 29,871 | 18,586 | 16 | −1.134 ns | +0.057 ns |
| [八核物理优化](results/packed-ooc/c8-opt/summary.json) | 29,938 | 18,609 | 16 | −0.946 ns | +0.064 ns |
| [八核独立地址及物理优化](results/packed-ooc/c8-idx/summary.json) | 29,895 | 18,682 | 16 | **+0.028 ns** | +0.066 ns |

四版 DSP 均为 0。第三版在同一布线上改用 80 MHz 复查通过。主表八核使用最后一版。该版仅有 28 ps 建立裕量，88 个输入与 2,517 个输出没有外部延迟约束。OOC 通过只能证明此次独立模块的内部时序满足目标，集成时还要复核板级时钟和 I/O。

另一个可与此前工作对比的结果是 64 通道、seed 7、同样首次加载下，原始直接命令单核用 18,224 拍，旧四核用 977 拍，新四核用 797 拍，八核用 594 拍。**相对原单核为 30.68×**，包含核心数、控制器、写带宽和累加器的改变。这个数字只描述该合成硬件基准。[四核及八核记录](results/packed-v1/summary.json) · [独立地址版记录](results/packed-idx/summary.json)

## 正确性与网络接入

八次 RTL 仿真，每次在同一实例连续执行两个任务，共 145,408 次整数值对照，零差异。每次仿真结束后再检查 10 次应被拒绝的请求。合成数据第二次更换输入，512 通道平台对比固定样本 0。另有[四核 raw 模式](results/packed-bn-v1/summary.json)依次输入样本 0、1，第二张图在不写权重的情况下完成。测试依据不同的 `RAW_OUTPUT` 构建，不能把 ReLU 模式的布线数据当成 raw 版本实测。

实际 VGG16 中应先 BN 后 ReLU。启用 `--raw-output` 后主机可以直接取回有符号卷积原值。[接入检查](results/packed-bn-v1/bn_check.json)使用实际主机读回，将结果反量化，再在 CPU 进行 BN、ReLU 及余下分类。两张图片的最终 logits 与对应软件路径完全一致。该检查从 `features.30` 的输入开始，未测完整网络推理时间，也不能由两个样本推断测试集准确率。

## 复现

从仓库根目录运行。离线核验和交互报告仅需 Python 标准库。完整测试使用本机的 PyTorch 环境。

```powershell
$mc = 'Part3_Verification/multicore'
$py = 'F:\Anaconda\envs\pytorch\python.exe'
& $py -B -m unittest discover -s "$mc/tests"
python -B "$mc/verify_packed.py"
python -B "$mc/compare_platforms.py" --out "$mc/results/my-comparison"
& $py -B "$mc/check_packed_bn.py" --results "$mc/results/packed-bn-v1"
```

重新采集软件时间时，先让仿真、综合和其他重负载任务退出。若只测一个进程，可把这一个结果目录传给 `--host`。

```powershell
foreach ($i in 1,2,3) {
    & $py -B "$mc/bench_host.py" --threads 1,2,4,8,20 --tag "my-host-$i"
}
python -B "$mc/compare_platforms.py" --host "$mc/results/my-host-1" "$mc/results/my-host-2" "$mc/results/my-host-3" --extra-us 1 --out "$mc/results/my-host-comparison"
```

重新仿真需要 Icarus Verilog 和 vvp。运行器选择对应的同名 RTL 模块，核验输出后再写入汇总。保留旧标签，复跑时换用新标签。

```powershell
python -B "$mc/run_packed.py" --tag my-packed --jobs 4
python -B "$mc/run_packed.py" --indexed --cores 8 --channels 64,512 --tag my-indexed
python -B "$mc/run_packed.py" --raw-output --cores 4 --channels 32 --tag my-raw
python -B "$mc/run_packed.py" --raw-output --alternate --cores 4 --channels 512 --tag my-bn
& $py -B "$mc/check_packed_bn.py" --results "$mc/results/my-bn"
$work = 'Part3_Verification/work/packed_weights'
& "$mc/results/packed-ooc/c8-idx/replay.ps1" -SourceRoot "$work/my-indexed" -OutputDirectory "$work/my-route"
```

已有主测量记录保留了各自运行时的脚本快照。后续脚本增加备用图片、独立地址版本和编译参数核验，同时修正了合成第二张图更换权重后的临时元数据。核验器按实际向量哈希、编译命令、日志、逐字读回和布线源文件摘要确认结果。

## 实板判定方法

优先测八核权重复用。先验证已集成的 AXI、时钟及 DMA，在 CPU、GPU 和板上统一以输入就绪到结果可用为边界。预先驻留权重时单列第一次写入的代价，再分别统计后续单次延迟和多张连续吞吐。计入软件调度、缓存同步和数据搬运，记录实际时钟及每轮输出。只有将实板中位延迟代入公式后，才能对外报告板级加速比。
