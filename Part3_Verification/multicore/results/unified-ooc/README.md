# 统一四核的 Vivado 布线结果

2026 年 12 月 15 日，Vivado 2018.3 对 [unified_cluster](../../../../Part2_RTL/designs/multicore/unified/rtl/unified_cluster.v) 做模块级独立实现（OOC）。目标器件为 `xc7z020clg400-2`，单时钟周期 10 ns。顶层保留四个物理核、结果端口和 1,024 位原始输出观察端口。

**已约束的内部路径达到 100 MHz 目标**。实际系统仍需验证时钟树、主机接口及存储系统。此次没有生成比特流、编程硬件或测量板上频率。

| 检查 | 结果 | 依据 |
|---|---|---|
| 布线 | 22,408 条可布线网络全部完成，布线错误 0 | [网络状态](route_status.rpt) |
| 逻辑环 | 综合后和布线后 LUTLP-1 均为 0，组合环和锁存器环均为 0 | [综合检查](synth_loops.rpt) · [布线检查](loops.rpt) · [时序检查](checks.rpt) |
| 建立与保持 | WNS +0.596 ns，WHS +0.066 ns，TNS 和 THS 均为 0。两类检查各 47,866 个端点，失败 0 | [时序报告](timing.rpt) · [时钟](clocks.rpt) |
| 布线后资源 | 13,999 LUT（26.31%），10,086 FF（9.48%），8 RAMB36E1（5.71%），0 DSP | [资源报告](util.rpt) · [分层报告](util_hier.rpt) · [综合阶段资源](synth_util.rpt) |
| 存储推断 | 每核 2,048×32 位的 xmem 使用 2 块 RAMB36E1，16×256 位的 sums 推断为 256 个 RAM16X1D。全设计共 2,224 个 LUT 用于分布式 RAM，64 个用于移位寄存器 | [综合日志摘录](run-excerpts.txt) · [布线后的 BRAM 实例](metrics.txt) |

最紧的建立路径从第 2 号核（从 0 编号）输出 FIFO 的第 5 号通道计数寄存器到该核的 `occupied` 寄存器，共 9 级逻辑。数据路径耗时 9.120 ns，其中逻辑 1.508 ns、布线 7.612 ns，布线占 83.47%。后续若需要压缩周期，应先检查核释放决策与输出队列状态之间的连线。在该次布局中，最紧的建立路径没有经过乘加单元。

## 约束和告警

- [端点检查](checks.rpt)显示内部未约束端点为 0。56 个输入和 1,374 个输出没有设置接口延迟。未绑定 `HD.CLK_SRC` 和 `HD.PARTPIN_LOCS`，不能据此确定集成后的时钟偏斜、外部路径时序或最高频率。
- [完整 DRC](drc.rpt)记录两类警告。RTSTAT-10 涉及 1,325 条没有可布线负载的网络，包括原始输出等顶层信号。ZPS7-1 提醒 Zynq 集成时需要 PS7。布线完成比例只统计需要布线的网络。
- [日志摘录](run-excerpts.txt)保留了存储推断表、完成标志和代表性告警。Common 17-741 指出本地 Tcl 库不可写，Vivado 自动使用安装目录。综合还提示部分指令位未连接和未使用寄存器被移除。

## 复现

在仓库根目录的 PowerShell 执行。脚本直接读取 [rtl.f](../../../../Part2_RTL/designs/multicore/unified/rtl.f)，在新工作目录下生成时钟约束和报告。归档的 [SHA-256](sources.sha256) 覆盖脚本、清单和 10 份 Verilog 源文件，按本次检出的文件字节计算。

```powershell
$work = Join-Path 'Part3_Verification/work/unified' ('ooc-' + (Get-Date -Format 'yyyyMMdd-HHmmss-fff'))
New-Item -ItemType Directory -Path $work -ErrorAction Stop | Out-Null
Push-Location -LiteralPath $work
try {
    & 'F:/Vivado/Vivado/2018.3/bin/vivado.bat' -mode batch -source ../../../multicore/unified/route.tcl -log run.log -nojournal
    if ($LASTEXITCODE -ne 0 -or !(Select-String -LiteralPath run.log -Pattern '^UNIFIED_ROUTE_COMPLETED$' -Quiet)) {
        throw 'Vivado did not complete. Inspect run.log.'
    }
    Get-Content -LiteralPath metrics.txt,route_status.rpt
} finally {
    Pop-Location
}
```

[实现脚本](../../unified/route.tcl)的完成标志只表示报告已生成。判断是否达标还要查看本次运行的时序、布线和 DRC 报告。
