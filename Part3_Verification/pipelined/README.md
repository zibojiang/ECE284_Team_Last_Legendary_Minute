# Pipelined array verification

这里验证本项目的单核基准（流水线版）。`tb/` 保存流式 testbench 和周期 profiler；`scripts/` 维护三图回归及周期图生成。RTL 取自 [Part2 的 pipelined 设计](../../Part2_RTL/designs/pipelined/README.md)，向量复用 `Part3_Verification/vectors/course-template-psum32`。

在仓库根目录运行（工具路径按本机修改）：

```powershell
python -B Part3_Verification/pipelined/scripts/run_alpha2.py --iverilog 'F:\iverilog\bin\iverilog.exe' --vvp 'F:\iverilog\bin\vvp.exe'
python -B Part3_Verification/pipelined/scripts/plot_cycles.py path/to/new-run/summary.json
```

完整回归包含三图、两种文件命名、初版 A/流式/兼容调度、padding-skip 和错误注入。`--quick` 仅用于较小范围检查。每次结果写入新的 `results/verify-*/`；临时编译和仿真产物在 `work/`。周期图写在所选 summary 旁，复验时选用本次新结果。

原理和历史结果见 [Alpha2 说明](../../docs/part6/alpha2/README.md)。历史 `results/` 和 testbench 保留原字节；Quartus 结果已归入 [Part4 FPGA](../../Part4_FPGA/pipelined/README.md)。
