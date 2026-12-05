# 团队硬件整合验证 · 2026-12-04（America/Los_Angeles）

本次使用 `Part3_TB/run_design.py` 验证项目内的新设计目录。汇总见 [summary.json](summary.json)，实际命令、逐步结果和来源 hash 保留在各目录的 `results.json`、`preflight.json` 和 `logs/`。

- [team_baseline](team_baseline/results.json)：14 步通过；课程 TB 7 个生成用例、20,832 项检查、零不匹配。
- [output_stationary](output_stationary/results.json)：23 步通过；in-place 7 例 1,792 项，tap-wise 7 例 10,752 项，均零不匹配。
- [multicore](multicore/results.json)：6 步通过；1–4 核编译，2 核功能仿真 280 项检查。
- [differential](differential/results.json)：4 步通过；完整向量准备、完整帧 TB 编译、差分控制 TB 编译与仿真。**没有重跑两个方法的完整帧回放**。

四套设计的文件来源与独立 filelist 均通过检查；改坏 RTL、重复源码、逃逸到设计目录外的 filelist 被拒绝，CRLF/LF 文本等价允许通过。所有 RTL 保持导入快照原字节。

OS 首次并行执行时 Icarus 10.1 的 `vvp` 在 `array.cc` 发生内部断言，记录保留在 [output_stationary-first-attempt](output_stationary-first-attempt/results.json)。同一编译产物单独重跑立即通过（492 checks），之后重新进行的整套顺序回归 23 步全部通过；没有跳过测试或修改 RTL。Windows sandbox 中 Icarus 启动曾报 DLL relocation error 623，上述实际模拟在获准的 sandbox 外进程完成。

模拟完成后，交叉检查补充修复了可选 `--part4` 分支的文本换行兼容：仅 `.txt` 允许 CRLF→LF，二进制 checkpoint / NumPy 文件保持精确 hash；结果记录同时保留原始 `byte_identical` 和规范化文本一致性。四套实际导出各 8 个文件验证通过，损坏文本和二进制换行修改均被拒绝，multicore 的 supplemental 真实层向量转换也运行通过。见 [text-and-source-checks.json](text-and-source-checks.json)。这部分后续验证没有重新执行完整生成用例模拟；生成用例分支、RTL 与 TB 没有修改。

本次不包含训练 checkpoint 复验、完整差分帧回放、supplemental 完整多核 RTL 回归、Quartus 或实板。课程外部参考模板没有随源码导入，runner 将其身份记录为 `unavailable`，未将这项来源检查声称为通过。
