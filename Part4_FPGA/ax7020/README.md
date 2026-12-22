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

## 结果

2026-12-21 起自检工程和 ROM 改为 32-bit psum，构建和实板都已重做。下表是布线后的结果，资源包含自检工程（Vivado 2018.3，xc7z020clg400-2）：

| | 50 MHz，32-bit | 50 MHz，16-bit | 100 MHz，32-bit | 100 MHz，16-bit |
| --- | --- | --- | --- | --- |
| WNS | 8.849 ns | 10.513 ns | 1.461 ns | 1.468 ns |
| LUT | 4,599 | 4,057 | 4,670 | 4,053 |
| FF | 4,345 | 4,213 | 4,420 | 4,213 |
| BRAM Tile | 30.5 | 16.5 | 26.5 | 16.5 |
| 构建证据 | [p32b50](evidence/p32b50/summary.json) | [build-base-50mhz](evidence/build-base-50mhz/summary.json) | [p32b100](evidence/p32b100/summary.json) | [build-base-100mhz](evidence/build-base-100mhz/summary.json) |

BRAM 的增量分两部分：

- 加速器核 `u_core` 在两种频率下都用 18 个 RAMB36（16-bit 版 10 个），多出的 8 个是 psum SRAM。
- 自检逻辑自身用 12.5（50 MHz）和 8.5（100 MHz）个 BRAM Tile，16-bit 版两种频率下都是 6.5。两种频率的 BRAM 差值全在这里。

32-bit 版 100 MHz 的最差路径从校验 ROM 到 `first_fail` 寄存器，在自检逻辑里，不在加速器核里。

32-bit 版实板结果（2026-12-22，JTAG + VIO）：

| 证据 | 版本 | 结果 |
| --- | --- | --- |
| [p32hw50](evidence/p32hw50/summary.json) | base，50 MHz | 7 次自检全部通过，0 失配 |
| [p32hw100](evidence/p32hw100/summary.json) | base，100 MHz | 7 次自检全部通过，0 失配 |
| [p32hwc50](evidence/p32hwc50/summary.json) | corrupt，50 MHz | sample 0 按预期失败（完整检查 5 处失配，默认模式 4 处），其余样本通过 |

corrupt 版的构建是 [p32c50](evidence/p32c50/summary.json)，仿真是 [p32sim](evidence/p32sim/summary.json)。32-bit 的 corrupt 版没有做 100 MHz。`evidence/` 里只有 `p32*` 目录是 32-bit 版，其余都是 16-bit 版。

历史 `evidence/` 内容保持原字节。`run_hw.py` 能识别旧 Alpha3 前缀并定位已移动的 bit/ltx，仍严格核对记录的 SHA256；旧报告中的时序和实板结论不代表迁移后重新实现或上板。
