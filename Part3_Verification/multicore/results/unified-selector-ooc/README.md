# 选核模块的独立布线结果

2026 年 12 月 16 日，Vivado 2018.3 对 [grant_selector](../../../../Part2_RTL/designs/multicore/unified/rtl/grant_selector.v) 单独完成综合、布局和布线。器件为 `xc7z020clg400-2`，时钟约束为 [10 ns](clk.xdc)。本次实现仅包含观察外部授权信号并选择双核或四核的模块。

| 检查项 | 布线后结果 | 证据 |
|---|---|---|
| 资源 | 45 LUT、34 FF、0 BRAM、0 DSP | [利用率](util.rpt) |
| 路由 | 67 条可布线网络全部布通，布线错误 0 | [布线状态](route_status.rpt) |
| 内部建立与保持 | WNS +5.261 ns，WHS +0.130 ns。两类检查各 44 个端点，失败 0 | [关键路径](metrics.txt) · [时序报告](timing.rpt) |
| 设计规则 | 仅有 ZPS7-1 警告，最终 Zynq 设计需包含 PS7。LUTLP-1 违规为 0 | [DRC](drc.rpt) · [逻辑环检查](loops.rpt) |

**外部路径尚待集成验证。** [端点检查](checks.rpt)记录 0 个未约束内部端点、4 个缺少输入延迟的端口和 12 个缺少输出延迟的端口。`mode` 至 `use_two` 的组合路径也未约束。最紧的内部建立路径从 `run_length_reg[0]` 到 `peak_reg[0]` 的使能端，数据路径延迟为 4.497 ns。[运行日志摘录](run-excerpts.txt)保留了时钟源、分区引脚位置缺失及本机 Tcl 库不可写的告警。

要测量集成增量，应把选择信号接入任务分配控制器，在同一约束下分别实现启用与旁路选核逻辑的顶层。独立的 45 LUT 和 34 FF 不能直接加到[四核模块结果](../unified-ooc/README.md)上推算系统资源，内部时序也无法证明整机频率。

## 复现

在仓库根目录用 PowerShell 执行。[脚本](../../unified/route_selector.tcl)和 RTL 的字节哈希见 [sources.sha256](sources.sha256)。完成标记仅表示报告写出，仍需检查 DRC、路由和时序结果。

```powershell
$work = Join-Path 'Part3_Verification/work/unified' ('ooc-selector-' + (Get-Date -Format 'yyyyMMdd-HHmmss-fff'))
New-Item -ItemType Directory -Path $work -ErrorAction Stop | Out-Null
Push-Location -LiteralPath $work
try {
    & 'F:/Vivado/Vivado/2018.3/bin/vivado.bat' -mode batch -source ../../../multicore/unified/route_selector.tcl -log run.log -nojournal
    if ($LASTEXITCODE -ne 0 -or !(Select-String -LiteralPath run.log -Pattern '^SELECTOR_ROUTE_COMPLETED$' -Quiet)) {
        throw 'Vivado did not complete. Inspect run.log.'
    }
    Get-Content -LiteralPath metrics.txt,route_status.rpt
} finally {
    Pop-Location
}
```
