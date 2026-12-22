# Output-stationary core · Alpha4

来自 `output_stationary` @ `246b858`，来源见 [provenance.json](provenance.json)。源码在 `hardware/rtl/`，新增重点是 `array/os_mac_array.v`、`pe/os_mac_tile.v`、`buffers/ififo.v`；`core.v` 和 `corelet.v` 使用本设计版本。

统一入口（仓库根目录）：`python -B Part3_Verification/run_design.py --design output_stationary`。入口运行独立阵列、缓存、控制检查以及 in-place / tap-wise 两种课程 TB 调度；`--check-only` 校验固定源码与 filelist。

`hardware/tb/vectors/` 是固定生成用例，`artifacts/vectors/part4_trained_validation_0000/` 是真实训练层导出。日志与编译产物放在 `Part2_RTL/work/designs/output_stationary/`。生成向量回归不需要 checkpoint，也不读取 `archive/Team_Repo`。

本设计与团队基线比较，不能与 `Part2_RTL/rtl` 的个人基线混编或直接混用周期数。课程参考模板的来源检查在文件缺失时记录 `unavailable`；RTL 仿真结论按本次 runner 的实际步骤解释。

新增的 [单阵列 WS/OS 基准](../../../Part3_Verification/dataflow/README.md) 在相同卷积、U4/S4/32-bit psum、8×8 阵列和完整接口计时下比较 WS、OS in-place、OS tap-wise。该入口使用本设计的来源校验副本，未改动这里的 RTL；[实测报告](../../../Part3_Verification/dataflow/PERFORMANCE_REPORT.md) 区分数据流与部分和调度带来的收益和成本。
