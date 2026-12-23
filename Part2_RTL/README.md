# Part2 · 课程接口 RTL

本项目的单核基准是流水线版 [designs/pipelined](designs/pipelined/README.md)，每拍送入一个新的输入向量。`rtl/` 是没有流水的初版 A，等一个向量算完才送下一个，不再作为对比基准。流水线版替换了阵列、OFIFO 和 `corelet`，其余六个文件直接取自 `rtl/`。

两者都使用 core / corelet 和课程 inst[33:0] 指令总线，另有 inst_relu 控制 SFU ReLU。Part3 testbench 安排每拍操作；旧命令接口及其专用测试、编译清单已经退役。

团队新增的硬件现已实质集成到 [designs/](designs/README.md)：`team_baseline`、`output_stationary`、`multicore`、`differential` 各含 RTL、独立 filelist、TB、输入及来源记录。统一运行入口为 [Part3_Verification/run_design.py](../Part3_Verification/run_design.py)，这些设计无需读取 `archive/Team_Repo/`。本项目的单核 RTL 和团队基线都是 32-bit psum，但接口及模块实现不同，使用各自的编译清单，不能混编。

## 模块与边界

下面列出 `rtl/` 的模块。流水线版使用独立 filelist 选择流式阵列和 OFIFO，验证与 padding-skip 位于 Part3，综合流程位于 Part4。

- [core.v](rtl/core.v)：完整核心，连接 corelet、保存输入/权重的 xmem、保存部分和的 pmem。
- [corelet.v](rtl/corelet.v)：计算核心，连接 L0、8×8 PE 阵列、OFIFO 和 SFU；Part4_FPGA 的综合顶层。
- [l0.v](rtl/l0.v)：八组权重向量和一组 activation 向量，每组 32 bit。
- [ws_array.v](rtl/ws_array.v)、[ws_pe.v](rtl/ws_pe.v)：64 个 weight-stationary PE；activation 向右、部分和向下传播。
- [ofifo.v](rtl/ofifo.v)：两项 256-bit 输出队列。
- [sfu.v](rtl/sfu.v)：八通道加法或 ReLU，在 corelet 中实例化两次。
- [sram.v](rtl/sram.v)、[sram_32b_w2048.v](rtl/sram_32b_w2048.v)：bank 适配层和课程原始 HW7 存储模型。

[core.f](filelists/core.f) 列出完整核心的九个源文件；[corelet.f](filelists/corelet.f) 列出不含 SRAM 的六个源文件，路径相对仓库根目录。文件和模块名已去掉原 course_ 前缀；归档报告及源码 hash 保留当时名称。

## 数值与时序

默认 bw=4、row=8、col=8、psum_bw=32、ACT_UNSIGNED=1。当前 Part1 使用 U4 activation（0..15）和 S4 weight（硬件 -8..7，导出权重 -7..7）。PE 也支持有符号 activation。

xmem 每字 32 bit，装八个 4-bit lane；pmem 默认每字 256 bit，装八个 signed-32 lane。lane 0 位于低位。内部阵列/OFIFO 每 lane 也是 signed-32，默认位宽下写 pmem 不截位；psum_bw 设得更小时，核心边界只保留低 psum_bw 位。SFU 按 psum_bw 回绕后执行可选 ReLU。所有测试向量必须满足所选位宽。

地址为 11-bit **字地址**，范围 0..2047。默认 xmem 用一个 SRAM bank（8 KiB），pmem 用八个 bank（64 KiB）。一次阵列执行产生一个空间位置、一个 kernel offset 的八通道结果；3×3 卷积的各 offset 由 SFU 累加后执行 ReLU。

l0_wr/load/execute 经过一拍译码寄存器；acc/ofifo_rd 按指令在下一上升沿作用。详细接口及存储映射见[设计说明](../docs/overnight/2026-11-02/PART3_DESIGN.md)（历史模块前缀对应当前短名称）。

## HW7 来源与存储行为

底层 SRAM 已与 Fall 2026 WK7 课程仓库核对，保留作者声明和分发限制。[来源记录](provenance/wk7_sram_2026.json) 保存 repository、commit、Git blob、原始及 LF hash；外部 checkout 路径仅用于追溯。

固定 LF SHA256：fb969e80d9706b63d518501d04ade58ef3e4aa59771eafe1b6f6205e00aa4669。来源校验仅允许 CRLF→LF，其他内容变更仍失败；运行快照继续记录逐字节 hash。此记录确认 HW7 来源，不代表已经获得新发布的 final-project testbench。

适配层将 en/we 转为低有效 CEN/WEN。读操作在上升沿记住地址，Q 组合地读取该地址；写入最后读过的地址会改变 Q。SRAM 没有复位，调用者必须先写后读。

## 验证入口

从仓库根目录执行（按本机安装修改路径）：

```powershell
& 'F:\Anaconda\python.exe' -B Part2_RTL/run_checks.py --vivado-bin 'F:\Vivado\Vivado\2018.3\bin'
& 'F:\Anaconda\python.exe' -B -m unittest Part2_RTL.tests.test_source_inputs -v
```

默认检查围绕当前接口：源码身份、完整 core / 独立 corelet 编译、SRAM 行为、数值边界、三张图的模板回归及错误输入检测。以该次 summary.json 记录的实际工具和完成范围为准。主 TB、独立 golden 与向量统一见 [Part3_Verification](../Part3_Verification/README.md)。

历史来源修复和旧接口证据保留：[2026-11-07 报告](results/hw7-sourcefix-20261107/REPORT.md)、[当时汇总](results/run-20261107T223208Z-ffc494/summary.json)。这些不能替代当前源码验证。rtl.zip 是旧接口快照，不是当前源码。
