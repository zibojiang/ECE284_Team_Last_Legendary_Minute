# Alpha1 · Padding-skip

当 activation / weight 的 zero-point 均为 0、padding 为整数 0 且无 bias 时，padding 区域对应的乘积恒为 0。调度可省去这些输入的执行和相关部分和累加，得到相同输出。

当前实现位于 [Alpha2 testbench](../../../Part3_Verification/pipelined/tb/core_tb_pipelined.v)，通过 +skip=2 启用。+skip=0 为完整流式调度，+skip=1 先去掉不会被最终累加的空间位置，+skip=2 再去掉 padding 零贡献项。

[run_alpha2.py](../../../Part3_Verification/pipelined/scripts/run_alpha2.py) 对相同三张图和 golden 比较这些模式，包含中间值、最终值、错误数据和周期统计。运行命令见 [Alpha2 README](../alpha2/README.md)。

原先依赖旧命令接口的两个 JSON 配置和入口已退役。旧 6606→4934 cycles 记录保存在[迁移证据](../../../Part3_Verification/evidence/migration-20261014/)中，仅用于历史追溯，不能与当前课程接口的周期口径直接比较。

当前展示使用 Alpha2 同口径结果：阶段 1–7 为 921 cycles，叠加 skip=2 为 653 cycles（[归档回归](../../../Part3_Verification/pipelined/results/verify-20261104T204101Z-4e4d7d/summary.md)）。硬件 RTL 相同，但实际活动率可能随调度改变；vectorless 功耗无法单独证明 padding-skip 的实际功耗收益。
