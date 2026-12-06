# 每核自主控制的多核变体

该变体增加可综合的本地 RTL 控制器，解决原多核实现需要主机逐拍发送所有微指令的问题。计算仍使用上一级来源固定的 `hardware/rtl/core.v` 和完整 8×8 WS 核；原始 wrapper、PE、存储模型和团队仓库均保持原样。

## 改动与执行方式

- `rtl/tile_sequencer.v`：一个核的有限状态机。主机装入数据并发送 START 后，控制器自行执行权重准备、输入搬运、阵列发射、部分和写回、SFU 累加和 ReLU。
- `rtl/autonomous_multicore.v`：单一主机事务入口、标签到物理核的分配、本地控制器与主机的存储访问隔离、结果读回及注册复位。
- 每核每个分块执行 **1,880 条本地微指令、324 次八通道向量计算**。本次不合并这些微指令，保持原始算术和 read/consume 节拍，便于把收益归因于自主并行执行。
- 主机仍每拍最多接受一条事务。可以一边为后续核加载数据，一边让已启动的核计算；没有为每核暗设额外主机命令口，也没有输入广播。

## 已支持的分块

本地状态机专用于当前验证的完整卷积分块：Cin=8、Cout=8、4×4 输出、3×3 kernel、padding=1、无 bias、W4A4、32-bit 部分和，最后执行 ReLU。上层用多个分块完成 32/64 输出通道任务，基准验证 1/2/4 核。

该控制器目前不是任意矩阵形状的指令处理器，也不直接承接 BERT 调度或 OS 核。改变形状或数据流需要扩展控制器并重新验证。

## 主机协议

输入为 `host_valid/host_ready` 加 `host_op[2:0]`、`host_tile[7:0]`、`host_addr[10:0]`、`host_data[31:0]`，仅在时钟上升沿 valid 和 ready 同时为 1 时接受事务。

- **0 / ALLOC**：为尚未驻留的 tile tag 分配空闲核，采用轮转选择；重复 tag、满员或复位中的核不接受分配。
- **1 / WRITE**：写该核私有 XMEM。输入地址为 0..35，九个 tap 的权重地址为 1024..1095。运行中和已经完成的核不能被主机写入。
- **2 / START**：在已分配的空闲核启动上述固定分块。主机必须先完成该分块的全部输入与权重写入；硬件不跟踪每个数据字是否已写完。
- **3 / READ**：从完成核的 PMEM[512..527] 读取最终 ReLU 输出。返回通道携带 valid、tile、地址和 256-bit 数据，使用原 SRAM 的一拍读时序。
- **4 / RELEASE**：释放已完成且阵列、L0、OFIFO 均排空的核；同核前一笔主机读取仍在返回时禁止释放。

返回通道与原接口一样没有 ready 反压，主机必须接收每个有效响应。内部 SFU 读取不进入主机返回通道；一次主机读取与其他核的内部读取可以同时发生。

分配和释放使用注册的每核 reset 脉冲，reset 期间不接收该核的新事务，避免释放判断与复位状态之间的组合反馈。运行中的协议错误由错误位暴露；控制器故障需 reset 清除。

## 存储与诊断

九个 tap 的 72 个权重字在 START 前写入原有的 2,048-word XMEM，使用已有容量；没有新增权重 SRAM。每个逻辑 tile 都重新加载全部输入和权重，加载计入性能窗口，不给多核跨批次缓存优惠。

`dbg_raw_*` 在 SFU 必需的 raw 读取/消费时记录检查事件，只供数值验证；不是主机可免费使用的输出传输。真正的推理输出仍通过 READ 逐个取回。`dbg_local_cmd_valid`、`dbg_execute` 等是观察信号，由 RTL 状态机产生，testbench 不驱动它们。应用可不连接诊断输出，使综合器剪除相应逻辑。

## 运行

从项目根目录使用 [新性能入口](../../../../Part3_Verification/multicore/run_autonomous.py)：

```powershell
python -B Part3_Verification/multicore/run_autonomous.py
python -B Part3_Verification/multicore/run_autonomous.py --output-channels 32 --seeds 7
```

运行器验证既有 core 的来源并在独立 work 中生成 SRAM 端口声明修复副本；原硬件文件不改动。新 RTL/TB 也冻结到该工作目录并记录 hash。详细结果与计时边界见 [自主控制性能报告](../../../../Part3_Verification/multicore/AUTONOMOUS_REPORT.md)。
