# Alpha、差分说明与团队归档整合 · 2026-12-04

> 后续全项目检查将一份受冻结来源约束的多核补充说明恢复为上游原字节，当前使用指南在外层 README；报告目录也已改为 Part5。详见 [文件检查与修正](PROJECT_FILE_AUDIT.md)。本页记录前一步迁移时的范围和证据。

Alpha2、Alpha3 的实际工程已归入 Part2–4，原顶层 `Part6_Alpha`、`Part8_Differential` 和 `Team_Repo` 不再存在。修改位于个人仓库 `main`，没有提交或推送。当前入口见 [项目目录](../../README_STRUCTURE.md)，本轮检查见 [机器可读汇总](evidence/extensions-reorganization/summary.json)。

## 当前位置

- [Part2_RTL/designs/pipelined](../../Part2_RTL/designs/pipelined/README.md)：原 Alpha2 流式阵列、OFIFO、corelet 和两份 filelist，复用个人基线 A。
- [Part3_Verification/pipelined](../../Part3_Verification/pipelined/README.md)：原 Alpha2 TB、完整回归、周期图、仿真结果与本地 work。Alpha1 padding-skip 仍由同一回归覆盖。
- [Part4_FPGA/pipelined](../../Part4_FPGA/pipelined/README.md)：原 Alpha2 Quartus 打包器及综合归档，读取 Part2 的流水线 filelist。
- [Part4_FPGA/ax7020](../../Part4_FPGA/ax7020/README.md)：原 Alpha3 的板级 RTL、约束、ROM、仿真、Vivado/JTAG 工具、历史证据和本地工作产物。
- [docs/part6](../part6/README.md)：Alpha1–6 说明；[docs/part8](../part8/README.md)：差分说明。差分实际实现仍在 Part2 的 differential 设计，统一验证入口在 Part3，Quartus 在 Part4。
- [archive/Team_Repo](../../archive/Team_Repo/README.md)：原团队快照、manifest、报告和复跑记录。当前 Part1–4 不依赖此归档执行。

原 Alpha2、Alpha3 的 HDL/TB/Tcl 及历史实验结果未改写。迁移前记录的 4,268 个文件全部能在新位置找到；其中 3,031 个非工作缓存文件记录了迁移前 SHA256，脚本、filelist 和活动说明的必要适配单独列出。[目录映射](evidence/extensions-reorganization/mapping.json)和[完整性检查](evidence/extensions-reorganization/preservation.json)可用于追溯；工作缓存保留但没有宣称逐字节校验。

历史 manifest、JSON 日志和原始报告中的路径继续表示当时的运行位置。当前说明链接更新到新位置，原始团队快照内容保持不变。对三个整合副本中的旧文档链接修正已更新其 `adapted_sha256`，原始 Git blob 身份保留。

## Alpha2 完整仿真

[本轮结果](../../Part3_Verification/pipelined/results/verify-20261205T042550Z-414a48/summary.json)为 `ALL_EXPECTED`，70 例全部符合预期。覆盖三图、两种命名、基线、流水线、skip 模式、兼容调度、坏输入、RTL 变异和调度变异。预期失败用例必须实际检出错误。

```powershell
& 'F:\Anaconda\python.exe' -B Part3_Verification/pipelined/scripts/run_alpha2.py --iverilog 'F:\iverilog\bin\iverilog.exe' --vvp 'F:\iverilog\bin\vvp.exe'
```

阶段 1–7 的周期数与原设计一致：基线 8,256，流水线 921，skip=1 为 741，skip=2 为 653。新位置的 [plot_cycles.py](../../Part3_Verification/pipelined/scripts/plot_cycles.py)也运行成功，生成[周期图](../../Part3_Verification/pipelined/results/verify-20261205T042550Z-414a48/cycles_per_stage.svg)。这些是仿真调度周期，不是新的 FPGA 频率测量。

## Quartus 工程生成

输入预检及实际工程包生成通过：6 个 RTL、453 个 virtual-pin bits、195 个活动输入 bits，包内 9 个文件与 manifest hash 一致。[打包日志](evidence/extensions-reorganization/alpha2-quartus-package.log)和[包 manifest](evidence/extensions-reorganization/alpha2-quartus-manifest.json)已归档。

```powershell
& 'F:\Anaconda\python.exe' -B Part4_FPGA/pipelined/scripts/prepare_quartus_alpha2.py --check-only
& 'F:\Anaconda\python.exe' -B Part4_FPGA/pipelined/scripts/prepare_quartus_alpha2.py
```

本轮生成包位于 `Part4_FPGA/pipelined/work/quartus/run-20261205T042622Z-d25413`。未启动 Quartus 综合或布局布线。

## AX7020 板级自检

[XSim](../../Part4_FPGA/ax7020/evidence/move-xs/summary.json)与[Icarus](../../Part4_FPGA/ax7020/evidence/move-iv/summary.json)各运行 base/corrupt 两组，每组 7 次，共 28 次自检，全部符合预期。核对自动启动、三图两模式、周期、检查数及故障的 5/4 个 mismatch；运行前后 RTL/TB hash 稳定。

```powershell
& 'F:\Anaconda\python.exe' -B Part4_FPGA/ax7020/scripts/run_sim.py --sims xsim --tag move-xs
& 'F:\Anaconda\python.exe' -B Part4_FPGA/ax7020/scripts/run_sim.py --sims iverilog --tag move-iv
& 'F:\Anaconda\python.exe' -B Part4_FPGA/ax7020/scripts/run_build.py --check-only
```

复现时使用新的 tag，保留本轮证据。七项 CLI、ROM 和构建输入检查通过；五个 ROM 的每个字与 Part3 向量一致，故障版本只改变预期的两个 bit。新增 `--check-only` 校验源码、约束、Tcl 和 ROM 输入，不启动 Vivado 综合。

硬件运行器将历史 `Part6_Alpha/Alpha3_AX7020_OnBoard/` 前缀映射到新目录，再核对原 SHA256；本机保留的 8 个历史 bit/ltx 均匹配。[板级迁移汇总](evidence/extensions-reorganization/ax7020/migration-summary.json)与[ROM/输入检查](evidence/extensions-reorganization/ax7020/preflight-rom-summary.json)记录实际范围。仿真覆盖板级自检逻辑，不包含 MMCM/VIO；没有重新实现 bitstream，也没有连接 JTAG 或操作实板。

## 归档、来源与路径检查

```powershell
python -B archive/Team_Repo/sync_team_repo.py --verify
```

从项目根和 docs 子目录校验快照均通过，共 2,146 个原快照文件。另对 2,670 个归档冻结文件逐一核对迁移前 SHA256，包含原 manifest 与复跑记录，全部一致。

活动源码检查在禁止访问旧目录和归档目录的条件下通过：四套团队设计、NLP RTL fingerprint、FPGA 来源校验、流水线 filelist/Quartus 源集合与 AX7020 输入路径都不依赖原顶层目录或归档。

README、目录说明、课程说明链接、相关 Python/Tcl/filelist、Git 忽略和字节保留规则同步更新。冻结报告和原始快照中的旧命令不是当前执行入口；课程报告内原始数字保持其原日期、源码与测量条件。
