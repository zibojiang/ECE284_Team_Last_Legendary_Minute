# 融合调度的每核时序器

本变体只替换每核的本地时序器：把 [autonomous 时序器](../autonomous/rtl/tile_sequencer.v) 一段接一段、段内逐条等待的指令计划，改成读、推入、弹出、发射、写回相互重叠的流水计划。其余全部沿用：共享主机入口与 wrapper [autonomous_multicore.v](../autonomous/rtl/autonomous_multicore.v)、来源固定的 `hardware/rtl/core.v`、8×8 WS 阵列、PE、L0/OFIFO、SFU 和各 SRAM 的 RTL 均未改动，算术、存储映射和主机协议不变。

[rtl/tile_sequencer.v](rtl/tile_sequencer.v) 与原时序器同模块名、同端口，是替换件；两个文件只能择一编译。

## 调度改了什么

1. **只发射会被读取的位置。** 原计划每个 tap 把带 padding 的 6×6 共 36 个输入位置全部送入阵列，而 4×4 输出只用到其中 16 个，另外 20 个向量的结果从未被读取。现在每个 tap 只发射这 16 个。卷积本身的 MAC 数不变（每分块 9,216），阵列实际执行的 MAC 由 20,736 降到 9,216。
2. **读、推入、弹出三级重叠。** 每拍发出一次 XMEM 读，该字下一拍 push 进 L0，再下一拍 pop：权重字装载，激活字发射。相邻 token 的三级重叠，一拍内可以同时携带 XMEM 读、L0 push、L0 pop 和 PMEM 写。
3. **tap 之间不等阵列排空。** 每个 tap 是 24 个 token：8 个权重字后跟 16 个激活字。权重装载 token 带着目标列号，与激活向量走同一组寄存器逐列前进，先发射的向量在每一列都先于新权重到达，只靠流内次序就能保证旧向量用旧权重。原计划在每个 tap 的权重装载和发射之后各等一次 `array_busy` 归零。
4. **部分和边算边写回。** OFIFO 一有完整向量就写入 `PMEM[tap×16+pixel]`，同时后续向量继续发射。向量按发射次序离开 OFIFO，写回计数本身就是地址。
5. **SFU 每拍一次 PMEM 访问。** 每个像素 12 拍：九次 tap 读背靠背，随后写 raw 和并读回；上一像素的 ReLU 及其写回与下一像素的累加共用节拍。原计划每像素 23 拍。

除 `ofifo_valid`（只由 FIFO 寄存器决定）外，没有状态输入组合反馈到指令输出；`array_busy` 端口保留但不再使用。

## 一个分块的时间线

START 后控制器忙 **428 拍**，每一拍都发出本地指令：

- **操作数流 218 拍**：9 个 tap × 24 个 token 共 216 次 XMEM 读，加两级流水排空；部分和的写回在这段时间内同步进行。
- **写回收尾 16 拍**：操作数流结束时仍在阵列和 OFIFO 中的向量继续写回。
- **SFU 194 拍**：16 个像素 × 12 拍，加末尾像素的 ReLU 与写回 2 拍。

原分阶段时序器同一分块为 2,150 拍（权重 351、激活搬运 648、发射 459、写回 324、SFU 368）。两段现在都贴着各自单端口存储器“每拍一次访问”的节奏：操作数流受 XMEM 读口约束，SFU 受 PMEM 口约束。

每分块的微操作数量由工作负载决定，测试平台逐项计数并强制相等：

| 每分块 | 原分阶段 | 融合 |
| --- | ---: | ---: |
| 控制器忙碌拍数 | 2,150 | 428 |
| 发出本地指令的拍数 | 1,880 | 428 |
| XMEM 读 / L0 push | 396 | 216 |
| 权重字装载 | 72 | 72 |
| 八通道向量发射 / OFIFO pop | 324 | 144 |
| PMEM 写（部分和 + raw + ReLU） | 356 | 176 |
| PMEM 读（tap 部分和 + raw 读回） | 160 | 160 |
| SFU 累加 / 清零 / ReLU | 144 / 16 / 16 | 144 / 16 / 16 |

## 支持范围、存储与故障

与 autonomous 版本相同，本地状态机专用于完整卷积分块：Cin=8、Cout=8、4×4 输出、3×3 kernel、padding=1、无 bias、W4A4、32-bit 部分和，最后执行 ReLU。它不是任意形状的指令处理器。

主机侧存储映射不变：36 个带 padding 的输入字在 `XMEM[0..35]`，72 个权重字在 `XMEM[1024..1095]`，最终 ReLU 输出在 `PMEM[512..527]`。内部部分和改放在 `PMEM[0..143]`。主机事务（ALLOC / WRITE / START / READ / RELEASE）及其约束见 [autonomous 说明](../autonomous/README.md)。

每个字进入 L0 后下一拍即被取走，L0 只起一级流水的作用。push 遇到 L0 满、pop 遇到 L0 未就绪，或者已发射的向量迟迟没有到达 OFIFO，控制器都会进入故障状态并拉起 `error`，不会静默挂起或给出错误的 DONE；故障需 reset 清除。

`phase` 诊断编码：3 为操作数流，4 为写回收尾，5 为 SFU，6 为完成，15 为故障。`dbg_raw_*` 仍是 ReLU 必需的那次 raw 读回上的注册观察事件，只供数值检查，不是主机输出通道。

## 综合状态

单核 OOC 综合通过（Vivado 2018.3，`xc7z020clg400-2`；零 latch、零 black box、零组合环）：本时序器 172 LUT / 305 触发器，autonomous 时序器 203 / 285，两者都含 261 个诊断用的 raw 观察寄存器。

2 核和 4 核综合时，Vivado 在共享 wrapper 与计算核之间报告一个组合环告警（LUTLP-1），换回 autonomous 时序器同样出现。本时序器不用 `array_busy` 生成指令，环路不经过它的逻辑，但也无法靠它消除。成因、影响和修复方向见 [报告的综合一节](../../../../Part3_Verification/multicore/FUSED_REPORT.md)；修复之前多核配置不能进入布局布线。

一次小范围[试验](../../../../Part3_Verification/multicore/results/fused-20261208/checks/wrapper-loop-experiment/summary.json)把 wrapper 副本里 WRITE / START / READ 的接受条件单独写出：配本时序器时 1 / 2 / 4 核综合都没有组合环，抽查仿真的周期和读回不变；配 autonomous 时序器时每个核还剩一个它自己的环。这份候选 wrapper 没有被采用，本目录和 `autonomous/rtl/` 中的设计文件都没有改动。

## 运行

从项目根目录使用 [run_fused.py](../../../../Part3_Verification/multicore/run_fused.py)：

```powershell
# 默认：融合时序器，Cout=32,64 × seeds=7,23,284 × cores=1,2,4。
python -B Part3_Verification/multicore/run_fused.py --tag my-fused

# 同一硬件，主机改为“有空核就装载、最老分块完成就读回”的连续顺序。
python -B Part3_Verification/multicore/run_fused.py --host-policy stream --tag my-fused-stream

# 原分阶段时序器在同一测试平台上的对照。
python -B Part3_Verification/multicore/run_fused.py --sequencer staged --tag my-staged-reference
```

运行器对计算核来源做校验，在独立 work 目录生成 SRAM 端口声明修复副本，冻结新 RTL/TB 并记录 hash。周期、加速比、验证矩阵、综合代价和适用范围见 [融合调度报告](../../../../Part3_Verification/multicore/FUSED_REPORT.md)。
