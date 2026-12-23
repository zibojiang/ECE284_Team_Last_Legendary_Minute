# Pipelined array RTL

这是本项目的单核基准：每拍送入一个新的输入向量。目录里维护原 Alpha2 的流式阵列、输出 FIFO 和 `corelet`。其余 PE、L0、SFU 和 SRAM 模块通过 filelist 复用 `Part2_RTL/rtl`。

- `filelists/core.f`：完整仿真核心，九个源文件。
- `filelists/corelet.f`：不含 SRAM 的综合核心，六个源文件。
- [验证入口](../../../Part3_Verification/pipelined/README.md)：三图、padding-skip、周期统计和错误注入。
- [FPGA 入口](../../../Part4_FPGA/pipelined/README.md)：Quartus 输入打包与历史结果。

从仓库根目录解析 filelist，一次编译只选对应设计。原理与历史 Alpha2 编号见 [设计说明](../../../docs/part6/alpha2/DESIGN.md) 和 [实验说明](../../../docs/part6/alpha2/README.md)。本次迁移保留 RTL 原始字节。
