# AX7020 板级工程

本目录是原 Alpha3 的实际 Vivado 工程，现与其他 FPGA 工作集中在 Part4。设计说明和历史报告见 [Alpha3 文档](../../docs/part6/alpha3/README.md)。团队设计的上板工程仍在 [team/alpha/ax7020](../team/alpha/ax7020/)。

- `rtl/`：板级自检 sequencer、比较器和复位同步；`fpga/a3_board_top.v`：MMCM、VIO、LED/按键顶层。
- `sim/tb_a3_selftest.v`：自动启动及三图两模式，共 7 次自检。
- `constraints/ax7020_a3.xdc`：AX7020 引脚和时钟约束。
- `scripts/`：ROM 生成、仿真、Vivado 构建及 JTAG/VIO 驱动。
- `work/`：可重建产物，Git 忽略；`evidence/`：保留来源与运行报告。

从仓库根目录执行：

```powershell
$py = 'F:\Anaconda\python.exe'
& $py -B Part4_FPGA/ax7020/scripts/run_build.py --check-only
& $py -B Part4_FPGA/ax7020/scripts/run_sim.py --sims xsim --tag sim-xs
& $py -B Part4_FPGA/ax7020/scripts/run_sim.py --sims iverilog --tag sim-iv
```

默认复用 `Part2_RTL/filelists/core.f` 和 `Part3_Verification/vectors/course-template-psum32`。仿真分别运行 base/corrupt ROM，每个模拟器应得到两组各 7 次检查。损坏 ROM 时 sample 0 按预期失败，其余样本通过；这是故障检测测试。

`run_build.py --check-only` 仅核对源码、ROM 输入、约束及 Tcl 路径，不启动综合。需要重新构建时使用 `run_build.py --mode full --variant base --clk-div 20 --tag b50`；需要实际编程时使用 `run_hw.py --build-tag b50`。后者会通过 JTAG 改写易失配置，仅在已连接目标板且需要执行上板验证时运行。工具目录可用 `--vivado-bin` / `--iverilog-bin` 指定。

`evidence/` 里的时序和实板结果都来自 16-bit psum 的版本。2026-12-21 起自检工程和 ROM 改为 32-bit psum，目前只通过了仿真，上板前需要重新构建。

历史 `evidence/` 内容保持原字节。`run_hw.py` 能识别旧 Alpha3 前缀并定位已移动的 bit/ltx，仍严格核对记录的 SHA256；旧报告中的时序和实板结论不代表迁移后重新实现或上板。
