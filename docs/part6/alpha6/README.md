# Alpha6 · BERT-tiny 映射到阵列（团队新增）

团队新增的 +alpha，对应课程建议里的 "mapping other networks, e.g., ResNet / NLP"。来自组内仓库分支 `alpha-nlp` @ `4379cbc`，提交者 zbjiang525。它让为 VGG16 一个 3×3 卷积层设计的 8×8 阵列，在 RTL 一行不改的前提下，执行 BERT-tiny 文本分类器的全部矩阵乘法。新增的只有控制调度（在这个设计里就是 testbench）和软件。

本目录保留课程编号说明。模型、量化、映射、测试和原始结果已整合到 [Part1_Models/bert_tiny](../../../Part1_Models/bert_tiny/README.md)，实际 RTL 引用 [Part2 团队 WS 基线](../../../Part2_RTL/designs/team_baseline/README.md)。

## 原理

- 模型里每个矩阵乘法都化成同一种形式：y[t][o] = f(Σ w[o][i] · x[t][i] + c[o])，x 是无符号 4-bit，w 是有符号 4-bit，f 是恒等或 SFU 的 ReLU。
- 分块：阵列一次容纳 8 个输入 × 8 个输出。输入块 k 充当卷积里的 kernel tap，token t 充当像素，SFU 把各 tap 累加起来。
- 有符号输入：有符号码 q 存成 q + 8，修正项 −8 × Σw 并入常数 c。
- 常数和 bias 经阵列计算：用一个权重块乘以固定的 activation 向量得到，SFU 像累加其他部分和一样把它加进去。
- 注意力是数据乘数据：把当前句子的 K 和 V 的 4-bit 码当作权重块装载。
- softmax、LayerNorm 和层间的重新缩放在主机上以浮点完成。

## 与本项目基线的关系

它运行在团队基线的 `core` 上，不同于 `Part2_RTL/rtl/` 的初版 A，调度依赖团队 core 的接口和各级延迟（例如 FIFO 深度 64）。时间和能耗是时钟数乘以团队基线的 Quartus 估计值（67.91 MHz、184.76 mW），不是本项目流水线单核的 92.63 MHz。当前使用 `Part2_RTL/designs/team_baseline/` 的独立团队 WS 核心。

## 结果

| 项目 | 结果 |
|---|---|
| RTL 改动 | 无，`hardware/rtl` 与团队 `main` 相同 |
| 4-bit 精度 | SST-2 dev 82.45%（FP32 为 83.03%）；AG News test 93.03%（FP32 为 92.87%） |
| 在阵列上执行的部分 | 一个句子的全部 22 个矩阵乘法，即 100% 的乘累加；SST-2 平均每句约 1,030 万次 |
| RTL 仿真 | 10 个真实句子、220 次调用、921,280 个结果与整数模型逐一比较，零不匹配；用 RTL 输出重算的 logits 与整数模型完全相同 |
| 功能模型的更大范围核对 | 872 个 SST-2 句子和 760 个 AG News 句子，35,904 次调用，163,133,372 个结果，零不匹配 |
| 代价 | SST-2 平均每句约 48.3 万个时钟：67.91 MHz 下 7.1 ms，50 MHz 下 9.7 ms，约 1.8 mJ |

限制：只做了仿真，这套调度没有上板；RTL 仿真只覆盖 10 个句子，其余句子依靠在这 10 个句子上与 RTL 对齐过的功能模型；句子长度上限 64 个 token；时间和能耗是推导值。

## 位置

- 说明、方法与结果：[alpha/nlp/README.md](../../../Part1_Models/bert_tiny/README.md)。
- 映射与调度：[nlpmap](../../../Part1_Models/bert_tiny/nlpmap/)，其中 `primitive.py` 是上面那个形式的可执行规范，`schedule.py` 生成逐拍的控制字。
- testbench：[nlp_matmul_tb.v](../../../Part1_Models/bert_tiny/tb/nlp_matmul_tb.v)。
- 训练配置、脚本和单元测试：[configs](../../../Part1_Models/bert_tiny/configs/)、[scripts](../../../Part1_Models/bert_tiny/scripts/)、[tests](../../../Part1_Models/bert_tiny/tests/)。
- 结果文件：[results](../../../Part1_Models/bert_tiny/results/)，RTL 证据在 `rtl_real.json`，精度表在 `accuracy_tables.md`。

## 本机复跑

2026-12-02 在 `archive/Team_Repo/onboard` 下运行 67 个单元测试（`F:\Anaconda\envs\pytorch\python.exe -B -m unittest discover -s alpha/nlp/tests -p "test_*.py"`，Icarus Verilog 10.1，离线）：66 个通过，包括 3 个在 RTL 上的测试，即小用例逐位一致、非法控制字触发 `error` 标志、翻转一位权重会被检出。

唯一失败的是 `test_rtl_is_the_committed_design`。它用 git 核对 `hardware/rtl` 与所在仓库的 HEAD 一致，快照放在本仓库里而这些文件还没有提交，所以这项检查在这里不成立。快照里的 RTL 与团队提交逐文件一致，由 `archive/Team_Repo/sync_team_repo.py --verify` 确认。记录在 [nlp.unittest.log](../../../archive/Team_Repo/rerun-20261202/nlp.unittest.log)。

10 个句子的完整 RTL 仿真（团队记录约 33 CPU 小时）和模型训练没有复跑，上表的数字来自快照内归档的结果文件。
