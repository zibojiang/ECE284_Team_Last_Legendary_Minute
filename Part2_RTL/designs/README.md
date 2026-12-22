# 集成 RTL 设计

这里是项目内可直接编译和验证的源码，运行不读取 `archive/Team_Repo/`。四个团队设计保留 `hardware/rtl`、`hardware/tb`、`hardware/filelists` 的相对布局；个人基线的流水线变体按硬件、验证和综合拆分到 Part2–4。

- [pipelined](pipelined/README.md)：原 Alpha2 的流水线阵列和 OFIFO，复用个人基线 A；验证入口在 Part3 的 pipelined，Quartus 在 Part4 的 pipelined。

- [team_baseline](team_baseline/README.md)：团队 32-bit psum 的 weight-stationary 基线，也是 BERT-tiny 映射的硬件基础。
- [output_stationary](output_stationary/README.md)：Alpha4 的 output-stationary core。
- [multicore](multicore/README.md)：Alpha5 的可扩展多核与扩展 testbench。
- [differential](differential/README.md)：新版课程 Part 2（本仓库 Part8）的差分处理。

个人基线仍在 [Part2_RTL/rtl](../rtl/)（2026-12-21 起 psum 也是 32-bit），Alpha2 的流式替换模块仍由其独立 filelist 引用。不同设计重复定义 `core`、`corelet`、`l0` 等模块；**一次编译只使用一个设计的 filelist**，不能递归收集全部 `.v`。

从仓库根目录执行：

```powershell
python -B Part3_Verification/run_design.py --design team_baseline --check-only
python -B Part3_Verification/run_design.py --design team_baseline
python -B Part3_Verification/run_design.py --design output_stationary
python -B Part3_Verification/run_design.py --design multicore
python -B Part3_Verification/run_design.py --design differential --prepare-only
```

Python 需要 3.9+ 和可用的时区数据，模拟需要 `iverilog`、`vvp`。Windows 可用 Anaconda Python 和 `--tool-dir F:\iverilog\bin`。日志与编译产物默认放在被 Git 忽略的 `Part2_RTL/work/designs/`。`--check-only` 不需要模拟器，检查来源、文件存在性、重复模块和顶层定义。

各 `provenance.json` 记录团队仓库、提交、导入文件的原 Git blob 与字节 SHA256；适配的 runner 单列 `adapted_sha256`。所有 RTL 保持导入快照的原字节。新开发若改动这些文件，应同时更新适配记录及验证证据；导入来源保持原始值。`archive/Team_Repo/` 留作原始来源归档，不是这些入口的运行依赖。

本次实际验证与覆盖范围见 [2026-12-04 整合验证](../results/design-integration-20261204/README.md)。

已适配的内容包括：缺失外部课程模板时明确记录 `course_template.status=unavailable`；固定文本向量比较允许 CRLF/LF 差异；差分权重身份检查允许文本换行归一化；完整差分仿真具有可配置超时。课程模板缺失时没有进行模板身份校验，仿真结果仅表示实际执行的测试通过。

`--part4` 是额外的训练 checkpoint 复验，需要外部权重及其 `final_test.json`。已导入的小型整数向量不等于 checkpoint；默认生成向量回归不需要模型或数据集。
