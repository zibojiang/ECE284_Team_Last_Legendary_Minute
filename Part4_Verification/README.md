# Part4 · 独立验证

## 课程模板格式验证（2026-11-02 新增，主交付）

- [scripts/gen_template_vectors.py](scripts/gen_template_vectors.py)：从Part1固定checkpoint的现有导出（`Part1_VGGnet/artifacts/notebook_runs/20261031/sample_0000{0,1,2}`，先核对manifest里的SHA256）生成模板格式文本：`v2026/`（`input.txt, weight.txt, psum.txt`）与 `v2025/`（`activation_tile0.txt, weight_itile0_otile0_kij0..8.txt, out.txt`），共用 `acc_address.txt`，另有 `psum_kij.txt`（324个raw psum）和 `psum_acc.txt`（累加未ReLU）。golden用纯Python整数循环独立计算，并与Part1的三份PyTorch导出（`psum_raw.txt` 累加、`psum.txt` ReLU、`kernel_psum.txt` 逐kij）逐值交叉核对；不写入超出 psum_bw 的值。
- 生成结果：[vectors/course-template-best/](vectors/course-template-best/)（含 `manifest.json`：来源hash、每个文件SHA256、每图 `max_abs_psum` = 225/302/200）。
- [scripts/run_template_tb.py](scripts/run_template_tb.py)：XSim 用 Verilog-2001（无 `--sv`）编译 `Part2_RTL/filelists/core.f` + `Part3_TB/core_tb.v` 一次，逐图逐命名方案从 `sim/` 运行；正例带 `+check_intermediate`（每图420项检查），另有TA默认模式、README命名drop-in、注释/空行/CRLF格式正例，以及错误psum、错误weight（两个kij）、错误activation、截断psum、换入另一张图psum、文件名歧义等必须FAIL的负例。iverilog 在PATH上时自动同跑（本机未安装）。
- 最终结果（独立审查修复后，22/22 符合预期，全部正例0 mismatch；负例的每个损坏均先由独立Python oracle确认会改变结果）：[evidence/template-tb-20261103T074735Z-16597b](evidence/template-tb-20261103T074735Z-16597b/summary.json)；提交目录式运行（含以README命名放入另一张图PASS、坏psum FAIL）：[evidence/submission-20261103T074904Z-eee801](evidence/submission-20261103T074904Z-eee801/)。审查前的两次运行（14/14）保留：`template-tb-20261103T071821Z-3d9544`、`template-tb-20261103T072500Z-3681d0`、`submission-20261103T071952Z-f55e61`。

```powershell
& 'F:\Anaconda\python.exe' -B Part4_Verification/scripts/gen_template_vectors.py --out Part4_Verification/vectors/<new-name>   # 拒绝覆盖非空目录
& 'F:\Anaconda\python.exe' -B Part4_Verification/scripts/run_template_tb.py --vivado-bin 'F:\Vivado\Vivado\2018.3\bin'
```

## 原命令总线验证（保留）

- `model/course_integer.py`：宽整数直接卷积golden、lane/hex打包；不从RTL生成答案。
- `model/course_performance.py`：逐拍真实端口、状态、MAC与FIFO统计及交叉检查。
- `scripts/export_course_vgg.py`：接收旧个人实现的capture格式，独立恢复并与实际下一层prehook比较，生成manifest/四种向量/oracle。需要Torch；尚不接收当前队友Part1的manifest/十进制文本。
- `scripts/verify_course_vgg.py`：严格manifest/文件/hash预检、调用Part3工具与filelist、新编译、raw/ReLU全量比较、失败探针、性能校准及A/B。
- `scripts/verify_course_numeric.py`：独立signed/unsigned数值边界仿真。

2026-10-31：Part1已采用队友实现并整合到 [Part1_VGGnet](../Part1_VGGnet/README.md) 根目录。旧 `verify_course_vgg_resume.py` 及两份 `course_vgg_*_test.py` 随退役模型一起归档，见 [Part1复现入口](../Part1_VGGnet/ECE284_Part1.ipynb)；它们不适用于新模型。现有整数、打包、RTL、性能工具继续保留。当前模型的3图packed-hex转换与两模式整层验证已由 [Part2回归](../Part2_RTL/results/run-20261101T010213Z-0a8af2/summary.json) 完成；课程core_tb模板兼容已于2026-11-02完成（见上节）。

`vectors/vgg-one-epoch/` 是已导出的三张真实CIFAR图目标层输入、权重与golden，字节未改。manifest里的原个人路径与软件prehook误差仅为历史来源，不作为运行时文件依赖。**向量→RTL复验不需要Torch、模型checkpoint或数据集**，也不能证明团队已经重跑训练/导出。

基础测试（仓库根，标准库环境）：

```powershell
& 'F:\Anaconda\python.exe' -B -m unittest discover -s Part4_Verification/tests -v
```

完整层/A-B命令见 [Part3](../Part3_TB/README.md)。输出进入`work/`，只有生成目录被忽略；版本可控的小型刺激和证据分别在`vectors/`、`evidence/`，没有整目录复制或忽略build。

内部按最大误差严格`<1e-5`自检，同时保留`<1e-3`标记。负向包含坏golden、缺失、截断、非法字符、额外记录、X、Z。工具native exit0不能替代通过标记；预期错误由runner非零结果确认。

[本轮证据](evidence/migration-20261014/) · [Part状态](../docs/REQUIREMENTS_MATRIX.md)
