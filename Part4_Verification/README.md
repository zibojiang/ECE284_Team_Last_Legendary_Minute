# Part4 · 当前课程接口的独立验证

主流程为 Part1 整数导出 → 独立 Python golden → 模板向量 → Part3 core_tb.v → Part2 core。RTL 比对证明目标层整数运算一致性；模型准确率由 Part1 单独复验。

## 向量与参考答案

[gen_template_vectors.py](scripts/gen_template_vectors.py) 读取 Part1 固定 checkpoint 的三张图导出，检查源 manifest 和 SHA256，用纯 Python 整数循环计算 golden，并逐值核对 Part1 导出的 kernel_psum.txt、psum_raw.txt 和 psum.txt。这里不重新训练或加载模型。

当前向量位于 [course-template-best](vectors/course-template-best/)：每图有 v2026/ 与 v2025/ 两种命名，包含 activation、weight、最终结果、累加地址，以及逐 kernel offset 和累加中间值。目录名区分文件格式，不代表新发布的课程模板。默认 psum_bw=16，生成时拒绝超出可表示范围的结果。

## 运行与检查范围

从仓库根目录执行：

```powershell
$py = 'F:\Anaconda\python.exe'
$vivado = 'F:\Vivado\Vivado\2018.3\bin'
& $py -B Part4_Verification/scripts/run_template_tb.py --vivado-bin $vivado
& $py -B Part3_TB/run.py --numeric --vivado-bin $vivado --check-failure-paths
& $py -B -m unittest discover -s Part4_Verification/tests -v
```

[run_template_tb.py](scripts/run_template_tb.py) 新编译当前 core 和主 TB，覆盖三张图、两种命名、420 项完整检查、TA 默认模式、替换样本、注释/空行/CRLF。错误 psum、不同 kernel offset 的错误 weight、错误 activation、截断、样本不匹配和命名歧义必须失败。单比特损坏先由独立 Python oracle 确认会改变结果。

默认完整模板套件为每个模拟器 22 个用例（10 个正常输入、12 个预期失败）。XSim 为主，PATH 有 Icarus 时同跑。以新运行 summary.json 记录的实际完成范围为准，不能用历史日志替代当前源码验证。

[verify_course_numeric.py](scripts/verify_course_numeric.py) 保留 PE 的 S4/U4 编码、部分和回绕、SFU 加法/ReLU，以及当前接口的集成数值检查；同时校验完成标记与数值 trace，并支持主动错误注入。

[course_integer.py](model/course_integer.py) 提供独立整数卷积和 lane/hex 打包。旧格式导出工具用于离线数据转换；当前性能比较使用 [Alpha2 profiler 和回归](../Part6_Alpha/Alpha2_PipelinedArray/README.md)。

## 重建与归档

有 Part1 原始导出时可生成新目录，避免覆盖已有向量证据：

```powershell
& $py -B Part4_Verification/scripts/gen_template_vectors.py --out Part4_Verification/work/new-template-vectors
```

提交包由 [make_submission.py](../Part3_TB/make_submission.py) 从当前 RTL、TB 和向量组装验证。仅运行现有向量→RTL 流程无需 checkpoint、CIFAR 数据集或 PyTorch。

work/ 是可重建产物，vectors/ 保存输入，evidence/ 保存结果。旧 vgg-one-epoch 向量、迁移证据和快照用于追溯；默认执行入口是当前模板流程。[历史模板回归](evidence/template-tb-20261103T074735Z-16597b/summary.json)保留原样。
