# Pipelined array FPGA flow

本目录维护流式阵列的 Quartus 打包入口及历史实现报告。脚本复用 `Part4_FPGA/scripts/prepare_course_quartus.py` 的器件、约束和端口推导，源文件取自 `Part2_RTL/designs/pipelined/filelists/corelet.f`。

在仓库根目录运行：

```powershell
python -B Part4_FPGA/pipelined/scripts/prepare_quartus_alpha2.py --check-only
python -B Part4_FPGA/pipelined/scripts/prepare_quartus_alpha2.py
```

新包生成在 `work/quartus/run-*/`，进入该包后运行 `quartus_sh -t compile.tcl`。打包检查通过不等于综合或布局布线完成。提取新实现报告时使用：

```powershell
python -B -m Part4_FPGA.scripts.summarize_quartus path/to/new-package --out-root Part4_FPGA/pipelined/results
```

## 结果

Quartus Prime 19.1，EP4CGX150DF31I7AD，20% 输入活动率，两次运行都是 0 errors：

| 项目 | 32-bit psum（当前源码，2026-12-22） | 16-bit psum（2026-11-04） |
| --- | --- | --- |
| 运行 | [run-20261222T205235Z-4b2388](results/run-20261222T205235Z-4b2388/summary.md) | [run-20261104T202839Z-ad9d09](results/run-20261104T202839Z-ad9d09/summary.md) |
| **Fmax，Slow 1200mV 100C（最慢）** | **92.63 MHz** | **99.03 MHz** |
| Fmax，Slow 1200mV -40C | 100.74 MHz | 106.59 MHz |
| 20 ns 约束下最差 setup / hold slack | 9.204 ns / 0.166 ns | 9.902 ns / 0.167 ns |
| LE | 6,928 | 5,269 |
| 寄存器 | 4,132 | 2,806 |
| Memory bits | 0 | 0 |
| **总功耗** | **178.41 mW** | **168.44 mW** |
| 寄存器到寄存器 Fmax，Slow 1200mV 100C（切断虚拟引脚路径，仅供参考） | 109.67 MHz | 103.0 MHz |

32-bit 版的最差路径是 `sfp[128]` → `pmem_d[128]`，即从 SFU 寄存器经输出多路选择到 corelet 输出，其中包含 2 ns 的外部 I/O 预算。同一流程下的 32-bit 基线是 96.79 MHz、170.89 mW，见 [Part4 说明](../README.md)。

`results/` 保留各次 Quartus 运行的原始字节。两个 `run-20261104*` 目录是 16-bit psum 版本，其中的旧路径及 hash 是历史记录。详细设计见 [Alpha2 说明](../../docs/part6/alpha2/README.md)，功能回归见 [Part3 验证](../../Part3_Verification/pipelined/README.md)。
