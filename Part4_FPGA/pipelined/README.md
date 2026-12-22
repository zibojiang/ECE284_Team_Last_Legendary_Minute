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

`results/` 保留原 Alpha2 Quartus 运行字节；旧路径及 hash 是历史记录。这些结果对应 16-bit psum，当前 32-bit 源码尚未综合。详细设计见 [Alpha2 说明](../../docs/part6/alpha2/README.md)，功能回归见 [Part3 验证](../../Part3_Verification/pipelined/README.md)。
