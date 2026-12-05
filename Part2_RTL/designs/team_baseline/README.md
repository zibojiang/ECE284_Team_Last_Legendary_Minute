# 团队 weight-stationary 基线

来自 `alpha-nlp` @ `4379cbc` 的硬件部分，来源见 [provenance.json](provenance.json)。这是 32-bit psum 的团队基线，与 `Part2_RTL/rtl` 中原有 16-bit psum 基线分别维护；BERT-tiny 与团队 FPGA 流程使用这里的源码。

- `hardware/rtl/`：`mac`、`mac_tile`、`mac_array`、FIFO、SFU、core/corelet 与 SRAM。
- `hardware/filelists/core.f`、`corelet.f`：相对于本目录的独立编译清单。
- `hardware/tb/run_sim.py`：阵列、缓存、辅助命令接口和课程 core TB 回归。
- `hardware/tb/vectors/`：7 个固定生成用例，runner 会重新生成并比较。
- `artifacts/vectors/part4_trained_validation_0000/`：团队真实训练层的小型导出。

统一入口（仓库根目录）：`python -B Part3_Verification/run_design.py --design team_baseline`。只检查文件与来源时加 `--check-only`。输出在 `Part2_RTL/work/designs/team_baseline/`；回归不读取 `archive/Team_Repo`。

未随源快照提供的课程参考模板会记录为 `unavailable`，没有把模板身份检查记为通过。真实 checkpoint 复验另需传入 checkpoint 与其评估记录；默认回归只运行生成用例。
