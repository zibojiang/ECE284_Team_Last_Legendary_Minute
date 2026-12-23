# Part1 · Models：VGG16 与 BERT-tiny

本目录集中维护模型软件。现有 VGG16 的 `software/`、`configs/`、`verification/` 和 notebook 保持原有层级；[bert_tiny/](bert_tiny/README.md) 提供 BERT-tiny 的量化训练、整数推理与阵列映射。

- **VGG16 / CIFAR-10**：从下方 notebook 进入，导出交给 Part3_Verification 验证，再驱动 Part2 的单核 RTL。
- **BERT-tiny / SST-2、AG News**：从 [bert_tiny/README.md](bert_tiny/README.md) 进入；所有矩阵乘法映射到 [Part2 的 32-bit 团队基线](../Part2_RTL/designs/team_baseline/)。LayerNorm、softmax、重标定等非矩阵步骤仍由 host 执行。

目录由 `Part1_VGGnet` 重命名，既有数据、checkpoint 和历史证据一起保留。历史结果中的旧路径属于运行记录；当前命令和 notebook 使用 `Part1_Models`。BERT 的逐文件来源与路径适配记录见 [INTEGRATION.json](bert_tiny/INTEGRATION.json)。

## VGG16 W4A4 QAT

## 推荐入口：Jupyter notebook

打开 [ECE284_Part1.ipynb](ECE284_Part1.ipynb)，选择已有PyTorch环境作为kernel，然后 **Run All**。默认 `MODE="verify"`，加载随附best并实际完成全量test、W4A4/8→8/no-BN检查及3张真实validation图的严格整数恢复；最后显示本次Part1软件是否通过。不会自动重训或安装环境。

需要从随机初始化复现整个训练过程时，明确改为 `MODE="train"`，使用原配置完整训练200轮，再评估validation选出的best；输出放入新run。中断后的原生last可用 `MODE="resume"` 恢复，已完成200轮的随附实验不再继续训练。不同设备/软件上的重新训练不保证得到完全相同准确率。

Notebook调用本目录的现有代码，因此给别人时应发送整个 **Part1_Models文件夹**，包括 `software/`、`verification/`、`configs/`、已训练best和完整数据；单独发送ipynb不够。依赖PyTorch、torchvision、NumPy、Matplotlib、ipykernel；Windows还需可用时区数据（tzdata）。

当前Part1不保留evidence目录。每次notebook运行结果、曲线和3图导出统一放在 `artifacts/notebook_runs/` 的新目录，原始权重和日志保留。本软件流程已完整，后续优先保持模型和训练方案稳定；硬件文本格式/RTL接口对接另行处理。

本notebook默认模式已于2026-10-31实际Run All通过：完整test **91.79%**、固定3图最大恢复误差 **5.681421271219733e-7**；[本次运行结果](artifacts/notebook_runs/20261031/part1_result.json)（该目录原名 `20261031T181043Z_a20b237b`，内容hash未变）。2026-11-02夜间复测：test 9179/10000=91.79%、validation 4598/5000=91.96%、sample0恢复误差3.15e-7，见 [overnight-20261102](artifacts/rechecks/overnight-20261102/)。`train/resume`沿用原生训练入口，本轮未启动这两种模式。

## 已取得的结果

训练 run：`artifacts/runs/vgg16_qat_w4a4_20261031_011045/`。完整训练已完成 200 epoch；best 为 epoch178，validation **91.96%**，完整 test **91.79%**；last 为 epoch200，validation91.50%。本轮目录整合没有重新训练。

- best SHA256：`cff2ffd760d19baa81150bf85ad7c92f4207938f6af36553b16fb323e1f61160`。
- last SHA256：`e548ff39bb12e4c5051ba581a0f73ce51da04240995f9efcb3d90eb75ca68849`。
- 已复验真实 W4A4、`features.27` 的 8→8 卷积及后置 BN 移除。固定32张 validation 图，CPU/GPU 原生 FP32 恢复最大误差分别为 `7.823632302006445e-7`、`1.1391481411493487e-6`，均严格小于 `1e-5`。

上述 Part1 软件指标已通过。当前best的3张真实validation图已在 [Part2回归](../Part2_RTL/results/run-20261101T010213Z-0a8af2/summary.json) 完成packed-hex转换及baseline/padding-skip整层raw/ReLU比对，全部匹配。当前课程 core_tb 模板和回归入口见 [Part3](../Part3_Verification/README.md)；这里保留的是上述日期的软件与早期 RTL 验证记录。

## 文件用途

- `ECE284_Part1.ipynb`：统一复验、训练/恢复、曲线和数值检查入口。
- `software/`：模型定义、量化、训练、评估及目标层导出。
- `configs/qat_w4a4.json`：原训练配置；checkpoint 内同时保留实际配置。
- `artifacts/runs/`：已训练 best/last、200轮曲线日志及原评估记录。
- `artifacts/vectors/my_layer_check/`：原单图导出、整数参考和数值比较 manifest。
- `data/`：本机已有完整 CIFAR-10 数据，无需再次下载。
- `verification/`：该实现的软件整数参考与单元测试。


## 在本机使用

先选择已安装的 PyTorch 环境，并将工作目录设为 **Part1_Models**。模块入口是 `software...`，不要在团队根直接执行旧 `Part1_Models.scripts...` 命令。日常检查使用 validation；既有 test 结果留存，不需要因移动目录再次测 test。

```powershell
Set-Location 'F:\projects\zynq_research\ECE284_Team_Last_Legendary_Minute\Part1_Models'
& 'F:\Anaconda\envs\pytorch\python.exe' -B -m software.training.evaluate --checkpoint 'artifacts/runs/vgg16_qat_w4a4_20261031_011045/best.pt' --data-root data --split validation --output 'artifacts/rechecks/validation-new.json'
```

目标层捕获和导出（输出目录应使用新的名称）：

```powershell
& 'F:\Anaconda\envs\pytorch\python.exe' -B -m software.export.export_layer --checkpoint 'artifacts/runs/vgg16_qat_w4a4_20261031_011045/best.pt' --data-root data --split validation --sample-index 0 --output-dir 'artifacts/vectors/new-layer-check'
```

该导出同时比较真实下一层 prehook，输出十进制 NCHW/OIHW 文本及 manifest；它不能直接替代 Part3 TB 的 packed-hex 输入。`evaluate` 的 `acceptance.accuracy_pass` 仅用于完整 test 门槛，所以 validation 输出中该字段为 false 并不表示 91.96% 验证结果失效；数值恢复由单独的导出/审计证据确认。

训练入口仍为 `python -m software.training.train --help`，现有模型已完成原200轮日程，不需要为目录整合重训，也不应直接覆盖原 run。

## 复制到另一台电脑

复制整个 `Part1_Models` 最直观；至少保留 `software/`、`verification/`、best checkpoint 和完整 CIFAR-10 数据的内部结构。加载既有 best 做评估不需要 last，也不需要重新训练。环境依赖为 PyTorch、torchvision、NumPy；本机已验证解释器为 `F:\Anaconda\envs\pytorch\python.exe`。

Git 忽略本地数据和 `.pt` 大文件，避免误提交；**只 clone 仓库不会自动取得这些文件**。需要另行复制它们并核对 SHA。原日志中的 Downloads 路径仅用于追溯，不是运行依赖。
