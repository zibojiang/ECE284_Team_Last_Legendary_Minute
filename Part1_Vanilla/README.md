# Part1_Vanilla

状态：仅目录骨架，参考2025布局，尚无团队实现或运行入口。

- `software/`：模型、训练、量化与导出相关内容的候选位置；`misc/`放辅助脚本或说明。
- `hardware/verilog/`：完整RTL及其依赖。
- `hardware/datafiles/`：小型真实验证向量、manifest及独立golden。
- `hardware/sim/`：testbench、运行说明及实际可用的编译文件清单。
- `synth/`：FPGA重建配置、约束和验收后的报告。

接入前需要审阅完整依赖及路径；今年要求的corelet-only FPGA实现不能用旧counter烟测替代。各入口与验收结果待真实接入后补充。

[返回目录说明](../README_STRUCTURE.md)
