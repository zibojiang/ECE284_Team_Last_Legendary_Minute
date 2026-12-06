# 可扩展多核 · Alpha5

来自 `alpha-scalable-multicore` @ `68d3ad6`；扩展 testbench 另来自 `multicore-testbench` @ `0dd7d0a`。两份来源均记录在 [provenance.json](provenance.json)。

- `hardware/rtl/scalable_core.v`：例化多个团队基线 core 的原始 wrapper，RTL 保持来源字节。
- `hardware/filelists/scalable_core.f`：独立多核编译清单。
- `hardware/tb/run_scalable.py`、`scalable_core_tb.v`：1–4 核编译和 2 核功能回归。
- `supplemental/hardware/tb/scalable_core_tb.v`、`scalable_vectors.py`：另一分支的扩展 tiled-layer TB 和向量工具。
- `supplemental/docs/`：扩展 TB 的原设计说明与既有结果记录。

统一入口（仓库根目录）：`python -B Part3_Verification/run_design.py --design multicore`。只检查来源与 filelist 时加 `--check-only`。运行不需要 `archive/Team_Repo`；新输出在 `Part2_RTL/work/designs/multicore/`。

扩展 TB 与基础 TB 同名，必须择一编译。扩展的 `scalable_vectors.py` 依赖本目录 `hardware/tb` 中的 `generate_vectors`、`prepare_trained_vectors`，其原分支没有完整 runner，也没有文档所述的 `--part4-golden` 参数。因此统一入口目前运行基础回归，未声称运行 supplemental 的完整 tiled-layer 回归。FPGA 流程使用扩展 TB 时由其适配脚本组合这些文件。

这里保留原 `scalable_core.v`，其历史板级组合环路修复由 FPGA 打包脚本在生成工程中应用；软件回归源码与上板修复后的版本应分别记录。`supplemental/docs/results/` 是导入的历史记录，不能作为本次集成后复跑的证据。

新增的 [1/2/4 核同负载性能基准](../../../Part3_Verification/multicore/README.md) 位于 Part3，使用与已有板级流程相同的修复后工作副本，不改动这里的来源 RTL。[性能报告](../../../Part3_Verification/multicore/PERFORMANCE_REPORT.md) 记录总周期、加速比、并行效率及单命令入口瓶颈，区别于历史功能测试和 PPA 结果。
