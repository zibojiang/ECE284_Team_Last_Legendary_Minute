# 四核 W4A4 卷积的加速比与实现代价

**总收益为 18.65×，其中固定四核和主机策略后，本地累加贡献 1.40×。** 前者以项目原始直接命令单核为比较基准，涵盖调度、输入复用、计算核变化和增加核心。后者只切换每核的累加数据通路和配套时序器。下表中速度比按“对照周期 ÷ 新版周期”计算，均假设同频。不同对照的数字不能相加。

## 主要结果

| 相同任务下的两端 | 对照周期 | 新版周期 | 加速比 | 回答的问题 |
|---|---:|---:|---:|---|
| 64 通道，直接命令单核 → 新四核 | 18,224 | 977 | **18.65×** | 整套系统优化 |
| 64 通道，直接命令四核 → 新四核 | 16,592 | 977 | **16.98×** | 固定 256 个 PE 的架构优化 |
| 64 通道，直接命令单核 → 新单核 | 18,224 | 2,660 | **6.85×** | 不增加 PE 的收益 |
| 64 通道，新单核 → 新四核 | 2,660 | 977 | **2.72×** | 纯多核扩展，效率 68.1% |
| 64 通道，四核融合流式 → 新四核 | 1,506 | 977 | **1.54×** | 从上一份融合报告到本版 |
| 64 通道，四核输入驻留，PMEM → 本地累加 | 1,365 | 977 | **1.40×** | 两端各 764 次主机事务，减少 28.42% 周期 |
| 真实层，8 个独立 64 通道任务，直接命令单核 → 新四核 | 145,792 | 7,816 | **18.65×** | 两端均重新加载 8 次输入，分别累加 8 次实测周期 |
| 真实层，单次 512 通道任务，四核输入驻留，PMEM → 本地累加 | 8,673 | 6,241 | **1.39×** | 两端各 5,860 次主机事务，减少 28.04% 周期 |

**适合答辩的表述**　对 VGG16 的 `features.30` 卷积样本，将相同 512 个输出通道按相同的 8 组任务提交，四核设计相对原始单核实现 18.65× 同频 RTL 加速。保持四核、输入复用和主机协议不变，一次提交全部 512 通道时，本地累加将周期减少 28.04%，四核 BRAM 用量从 68 块降到 8 块。

[合成数据逐组对照](results/local-v1/comparison.csv) · [真实层分组实测](results/local-split-v1/summary.json) · [整层对照](results/local-f30/comparison.csv) · [原始基准](PERFORMANCE_REPORT.md) · [融合调度](FUSED_REPORT.md)

## 比较口径

- 基线采用团队设计 B 的 32 位部分和、共享直接命令入口和已有板级工作副本修复。传统单核包含一个 8×8 阵列，新四核包含四个同尺寸阵列。本项目的流水线单核不在这个比较里，与它的对比见[加速比报告](SPEEDUP_REPORT.md)。CPU 和 GPU 也未参与。
- 输入为无符号 4 位，权重为有符号 4 位，32 位有符号累加。Cin=8，输出空间 4×4，3×3 卷积，步长和填充均为 1，无偏置。每个分块计算 8 个输出通道。合成数据使用 7、23、284 三个种子，每种配置的周期均一致。
- 从首次 ALLOC 到最后 RELEASE 后复位排空，包含输入、权重、计算、主机最终读回和释放。初始复位、仿真文件 I/O、主机软件、DDR、DMA 均不计时。raw 是调试观测值，主机正常读回 ReLU。所有时间数字都来自 RTL 周期，未测整板时延、功耗或完整网络推理。
- 直接命令和融合流式的 32/64 通道数字取自原项目归档，运行器复核来源、输入和参考输出摘要，并重解析计数器。四核驻留两版、真实样本两种划分均重新仿真。原直接命令测试平台支持 4 或 8 个分块，所以真实样本比较分两种提交方式。**不能用 145,792 除以 6,241 报告同口径加速比。**

### 核数和调度的影响

| 输出通道 | 核数 | 原直接命令 | 融合流式 | 融合流式 + 输入驻留 | 本地累加 + 输入驻留 | 相比原单核 | 只改累加方式 |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 32 | 1 | 9,112 | 2,232 | 2,124 | 1,348 | 6.76× | 1.58× |
| 32 | 2 | 8,568 | 1,246 | 1,175 | 787 | 11.58× | 1.49× |
| 32 | 4 | 8,296 | 891 | 780 | 586 | 15.55× | 1.33× |
| 64 | 1 | 18,224 | 4,464 | 4,212 | 2,660 | 6.85× | 1.58× |
| 64 | 2 | 17,136 | 2,362 | 2,219 | 1,443 | 12.63× | 1.54× |
| 64 | 4 | 16,592 | 1,506 | 1,365 | 977 | 18.65× | 1.40× |

每列是整项任务的周期。用 64 通道解释总收益，原单核到新单核有 6.85×，新单核扩展到四核有 2.72×。两项按未舍入数相乘得到 18.65×。固定核数时，直接命令版本包含填充位置的多余计算和大量逐拍命令，因而同样的阵列数也会出现很大的速度差。

## 两项改动

1. **同一输入只写一次。** [广播主机](run_broadcast.py) 的 `resident` 模式在首次分配全部物理核心后发出 36 次 WRITE_ALL。同一个任务后续的输出通道复用各核 XMEM 中相同的 6×6 填充输入。单核释放时 XMEM 保留数据，权重仍逐块装载。新任务、切换输入或无法保证数据保留时要重写输入。该复用策略由主机驱动，不能假设任意工作负载可跳过输入加载。
2. **输出 FIFO 弹出时直接累加。** [核心](../../Part2_RTL/designs/multicore/local_accum/rtl/core.v) 用每核 16×256 位分布式 RAM 存每个像素的 8 个 32 位和。[时序器](../../Part2_RTL/designs/multicore/local_accum/rtl/tile_sequencer.v) 按卷积核位置和像素顺序接收 144 个部分和向量，第一轮覆盖旧值，后面八轮累加。最后一轮提供完整 raw，完成后主机对地址 512–527 读回 ReLU。每块保留 216 次 XMEM 读、72 个权重向量、144 个执行向量和 9,216 次稠密 MAC，省去原来 176 次内部 PMEM 写、160 次内部 PMEM 读及 194 拍独立 SFU 阶段。控制器忙碌时间从 428 降至 234 拍。

两个同名新模块必须成对替换。运行器复用 [broadcast wrapper](../../Part2_RTL/designs/multicore/broadcast/rtl/autonomous_multicore.v)、原 corelet、阵列和 32 位 SRAM 的既有工作副本，移除 128 位 PMEM SRAM。每次运行的 `summary.json` 保留实际编译清单与哈希。避免将不同架构的同名模块一起编译。

## 正确性和限制

[整层向量](vectors/features30_sample0/manifest.json) 来自 W4A4 检查点和 CIFAR-10 导出样本 0，权重为 512×8×3×3。输入与权重使用真实量化码，参考输出用独立标量卷积生成。重新导出核对了四个 HEX 文件的字节。三份软件样本共 24,576 个值，反量化卷积与 PyTorch 的最大绝对误差约 1.38×10⁻⁷。

**VGG16 需要先做 BN 再做 ReLU。** 样本 0 上若把已经截断的输出送入 BN，再做 ReLU，有 2,451/8,192 个位置相对正确顺序的差异超过 10⁻⁵。这里独立检查卷积原值和现有主机 ReLU 功能。完整网络部署仍需把 raw 接入主机或在截断前实现 BN，并重新验证精度。现有数据不支持整网 FPS 或精度提升的结论。

| 测试 | 仿真数 | 验证内容 |
|---|---:|---|
| [合成数据](results/local-v1/summary.json) | 36 | 两版 × 3 种核数 × 2 种通道数 × 3 个种子 |
| [整层](results/local-f30/summary.json) | 2 | 64 个分块连续调度，每版核对 raw 和 ReLU 各 8,192 个值 |
| [分组](results/local-split-v1/summary.json) | 16 | 8 个连续通道组，逐组运行原始单核和优化四核 |
| [主机停顿](results/local-gap/summary.json) | 2 | 每次事务间隔 3 拍，四核 3,281 → 3,087 拍 |
| [协议检查](results/local-proto/summary.json) | 4 | 单核及四核非法请求拒绝、正确读回及四核并发访问 |

总计 60 次仿真，129,024 次整数值比较，零差异。计数包含不同实验重复检查的值。额外将 32 通道 seed=7 的第一个 raw 参考值最低位翻转，四核测试平台在首块像素 0、lane 0 检出 −126 与 −125 不一致。故障注入和协议检查均未计入加速比。

## FPGA 实现代价

Vivado 2018.3，`xc7z020clg400-2`，4 核，10 ns，独立模块综合、布局、布线。两份 RTL 清单分别与仿真实际使用的 13 个和 12 个 Verilog 文件哈希相符。资源比较的对照是四核广播融合版。

| 布线后指标 | [四核 PMEM 对照](results/local-ooc/fused/summary.json) | [四核本地累加](results/local-ooc/local/summary.json) | 变化 |
|---|---:|---:|---:|
| BRAM 块 | 68 | 8 | −88.24% |
| LUT | 13,325 | 13,859 | +4.01% |
| FF | 11,052 | 8,964 | −18.89% |
| DSP | 0 | 0 | 持平 |
| 建立时间裕量 | +0.314 ns | +0.153 ns | −0.161 ns |
| 保持时间裕量 | +0.055 ns | +0.066 ns | +0.011 ns |

新设计内部 100 MHz 时序通过，20,568 条可布网络全部布通，组合环检查为零。仍有 RTSTAT-10 和 ZPS7-1 告警，56 个输入、1,397 个输出未设置外部延迟，未绑定板级时钟源和分区引脚。最慢路径从 OFIFO 计数器到 raw_data 寄存器，9.725 ns 中布线占 6.561 ns。见[时序报告](results/local-ooc/local/timing.rpt)和[资源报告](results/local-ooc/local/util.rpt)。以上无法确定实板最高频率。

## 下一步优先优化权重传输

整层 6,241 拍里有 5,860 次主机事务，占 93.90%。其中 4,608 次是权重写，占总周期的 73.83%。维持每拍一笔事务和相同事务量时，即使完全消除空闲周期，额外加速的理论上限也只有 6,241 ÷ 5,860 ≈ 1.065×。主机每次停顿 3 拍时，64 通道本地累加的优势已缩至 1.063×。

下一步优先验证每拍打包多个 32 位权重字，配套 XMEM 分银行写入或预装常驻权重。保留当前 6,241 拍版本作对照，分别报告首次加载、后续样本复用和实际 DMA 时间。把板级 I/O、时钟和 BN 纳入验证后，再评估增加核心的价值。

## 复现

从仓库根目录运行。离线核验只用 Python 标准库，RTL 使用 Icarus Verilog 和 vvp。已存在的标签会被拒绝，以免覆盖旧证据。

```powershell
python -B -m unittest discover -s Part3_Verification/multicore/tests -v
python -B Part3_Verification/multicore/verify_local_accum.py
python -B Part3_Verification/multicore/run_local_accum.py --tag my-matrix --jobs 4
python -B Part3_Verification/multicore/run_local_accum.py --tag my-layer --features30 --cores 4
python -B Part3_Verification/multicore/run_features30_split.py --tag my-split --jobs 4
python -B Part3_Verification/multicore/run_local_accum.py --tag my-stall --host-gap 3 --channels 64 --seeds 7 --cores 4
python -B Part3_Verification/multicore/run_local_accum.py --tag my-protocol --protocol-check --channels 32 --seeds 7 --cores 1,4
```

`results/<tag>` 存储日志与读回，`Part3_Verification/work/local_accum/<tag>` 保存实际编译的工作副本。预置真实层向量无需 PyTorch。具备原始 `best.pt`、导出样本和 PyTorch 环境时可重新生成到新目录。

```powershell
python -B Part3_Verification/multicore/export_features30.py --root . --vectors Part3_Verification/work/my-sample
```

先运行上面的 `my-matrix`，再在 PowerShell 下用生成的源码复跑 Vivado。复现脚本按哈希校验输入，如 Vivado 安装路径不同可传入 `-Vivado`。原始日志中的机器路径仅用于记录运行环境。

```powershell
$work = 'Part3_Verification/work/local_accum'
$ooc = 'Part3_Verification/multicore/results/local-ooc'
& "$ooc/fused/replay.ps1" -SourceRoot "$work/my-matrix" -OutputDirectory "$work/my-old-route"
& "$ooc/local/replay.ps1" -SourceRoot "$work/my-matrix" -OutputDirectory "$work/my-new-route"
```
