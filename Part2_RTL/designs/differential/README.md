# 视频帧差分 · 新版课程 Part 2 / 本仓库 Part8

来自 `part2-differential` @ `e426b92`，来源见 [provenance.json](provenance.json)。本目录包含可独立使用的 RTL、testbench、四个输入帧和真实层权重导出。

- `hardware/rtl/`：支持有符号/无符号 activation、移位累加与 Y0 存储的团队 core。
- `hardware/tb/differential_tb.v`：差分与 conventional 方法的完整帧测试。
- `hardware/tb/prepare_differential_vectors.py`：独立标量 golden 与输入准备。
- `differential_input_batch/`：课程 X0–X3。
- `artifacts/vectors/part4_trained_validation_0000/`：训练层整数权重及来源 manifest。

从仓库根目录执行：

```powershell
python -B Part3_Verification/run_design.py --design differential --check-only
python -B Part3_Verification/run_design.py --design differential --prepare-only
python -B Part3_Verification/run_design.py --design differential
python -B Part3_Verification/run_design.py --design differential -- --differential --differential-timeout 3600
```

`--prepare-only` 生成完整向量、编译完整帧 TB，并运行小型差分控制单元检查；其结果明确写 `full_frame_simulation=not_run`。默认 runner 运行基线与控制回归，最后一条才增加两个方法的完整帧回放。Icarus 10.1 下完整回放可能需要约一小时。

权重校验允许 CRLF→LF 的文本换行差异，仍核对来源 manifest 的 hash。RTL 保持来源原字节。新产物默认放在 `Part2_RTL/work/designs/differential/`，不读取 `archive/Team_Repo` 或课程参考目录；缺失参考模板的身份检查记为 `unavailable`。
