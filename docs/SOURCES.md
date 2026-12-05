# 来源、外部资源与证据边界

2026-12-04：下文保留历史来源；当前团队工作的归属见 [整合来源](integration/SOURCES.md)。原模型目录现名 `Part1_Models`。

> 2026-10-31现状：Part1已替换为队友的达标实现，直接位于[Part1_VGGnet](../Part1_Models/README.md)。旧Part1及其专用恢复测试已移到仓库外，详见[Part1复现入口](../Part1_Models/ECE284_Part1.ipynb)。以下2026-10-14来源、路径、hash和命令作为历史保留，不是当前Part1入口。

更新：2026-10-14。该文件保留课程要求、个人实现、教师参考和实验数据的区别；实际逐文件接入清单和适配记录见 [MIGRATION_2026.md](MIGRATION_2026.md)。文中的个人路径仅定位历史来源，不能作为团队代码运行依赖。

## 今年 draft 与往年附录

用户指定的要求目前实际路径为 `F:\projects\zynq_research\ECE 284\Final Project\ECE 284 Final Project_Zibo Jiang.docx`，63,314 字节，SHA256 `0fdf0840f9bf4e6d351e54e54c2601acfbfbbc500b651402c27f0754106b1848`。它与原 `Fianl` 文件的已记录内容哈希相同，本轮没有改名或编辑该文件。

同目录 `ECE 284 Final Project要求.docx` 为 61,965 字节，SHA256 `2527b0cdd89cc2bf135b2df7ab5c72d449b5f2fcbc0414236bb4c607ab1bbaf9`。OOXML 前 213 个直接正文段落与前一文件逐段相同；后续标题明确写 25Fall。两份都是本地文档，未被当作本轮从教师平台取得的新确认。用户已明确后附 Deliverables 是 2025 参考；Word 末尾个人论文规划也不作为本轮执行指令。

今年依据为 Part1–7 draft：数值阈值冲突、模型/数据集来源、展示时长和最终提交布局仍需正式确认。当前报告规则一般最多 4 页，图表较多最多 5 页；2025 附录 2–5 页不覆盖今年正文。机器可读 hashes、段落范围和有限模板搜索结果见 [requirements-source.json](migration/requirements-source.json)。

## 个人实现与团队接入

接入源为 `F:\projects\zynq_research\2D_Systolic_Array`，历史开发分支 `codex/m7-evaluation-baseline`、HEAD `4c452d3454818e36991e5596e9eed75ca172eddf`。实现包含尚未提交文件，**仅引用 Git HEAD 不足以固定源版本**，因此迁移清单记录源文件与目标文件 hash、目标路径及适配内容。个人源码、checkpoint、manifest 和日志本轮保持只读。

迁移的是此前个人工程独立实现的课程模型/QAT、训练/捕获/恢复、整数参考、8 模块 RTL、TB、验证与性能入口及 Quartus 配置。模型按教师 CIFAR VGG 拓扑和量化定义自行实现；RTL/测试与验证器是个人课程功能基线。并未将 2025 学生提交的源码、报告或 Alpha 方案复制为团队成果。模型、数据布局、运算语义与 golden 保持原实现含义，团队变更集中于导入、包/文件路径、入口和文档。

根 [LICENSE](../LICENSE) 保持原样；此次迁移不扩张其授权范围，不为第三方课程材料重新声明许可。以下教师材料只作为可辨认的来源记录，本轮不复制其原始源码、notebook 或模板进团队仓库。2025 教师 `core_tb.v` 文件头包含未经许可不可传播的提示；本轮仅检查接口并保存路径/hash。未来引入第三方文件应保留相应来源和适用说明，不能直接标作本组原创。

## 教师参考定位

本地参考根为 `F:\projects\zynq_research\ECE 284\Final Project\往年资料\ece284fa25-main\ece284fa25-main`。CIFAR 拓扑名为 `VGG16_quant`，实际 13 个 Conv + 1 个 Linear；不能写成 torchvision 的 13 Conv + 3 Linear，也尚未确认是今年指定模型。

| 相对参考路径 | SHA256 | 在本工程中的用途 |
| --- | --- | --- |
| `software/models/vgg_quant.py` | `a32e08dee2b97e1a81fd05df3f9942647ee78af31c5c68b5369aa1772f09508f` | 教师模型拓扑参考，非运行时 import |
| `software/models/quant_layer.py` | `04e7b2aa7a9c1bc1a2bc8ec6f6c9a54d66f6709171178ef69d0f478ff46faf0d` | 教师量化定义来源，个人版本有明确独立实现差异 |
| `software/[Code14]_VGGNet_Hardware_Mapping.ipynb` | `05988862bfd51a5c53228ba9dbc8de9a0b79958b3d3bb4b57915ef52b2a75229` | CIFAR/映射流程来源参考 |
| `project/core_tb.v` | `7bcfcba27477c9af0951851f964bc7d7cc68d40d8b440ce418601cb567229bf0` | 只读模板接口检查；当前 cmd 接口不直接兼容 |
| `hardware/wk7/hw1/verilog/sram_32b_w2048.v` | `fb969e80d9706b63d518501d04ade58ef3e4aa59771eafe1b6f6205e00aa4669` | 仅确定可见 HW7 参考为往年版本，不声称使用今年提供文件 |

## 数据、checkpoint 和可直接复验的小型向量

接入的 [manifest](../Part3_Verification/vectors/vgg-one-epoch/manifest.json) 与三组 `input.txt`、`weight.txt`、`raw_psum.txt`、`psum.txt`、`oracle.json` 来自个人 1 full epoch best 的冻结捕获。fixed CIFAR-10 test indices 为 0、1、2，每图 raw 和 ReLU 各 128 值。元数据内保留原 checkpoint/capture 路径和 hashes 作为历史，不要求团队运行器打开那些路径。

| 资源 | 标识与校验 | 本轮接入/获取方式 |
| --- | --- | --- |
| best 完整训练 checkpoint | `full-epoch-20261014-a/best.pt`；SHA256 `3bec9d0afee5f4677b35e73c966002d8dcd5600c0594d96db1c5eac2f2370e8b` | 大约 107 MB，不复制进团队 Git；本轮未建立共享下载地址。重做捕获前由 Zibo 从已有训练产物提供该文件，接收方核对 hash 后传入显式 checkpoint 参数 |
| last 完整训练 checkpoint | SHA256 `3f69beb43347fbfe7dc2d61931a7afff5ea39203bf4b8706e87f7b341ae720ca` | 同样保留外部资源；当前 best/last 权重一致，文件包含各自完整状态，文件 hash 不同 |
| 原始冻结 capture | SHA256 `ce109e4dabdab6bf585d713916fcb05f3c093c26035f8003a00f42efa9a96c16` | 本轮使用已导出向量，不以缺少 capture/权重的团队回归声称重做捕获/导出 |
| CIFAR-10 官方归档副本 | archive MD5 `c58f30108f718f92721af3b95e74349a`；每个 batch 的 SHA256 保存在 manifest | 不复制数据集进 Git；训练者准备 torchvision CIFAR-10 可识别目录，并显式传 `--data-root`。今年数据集确认仍待补齐 |

已导出向量→RTL 的回归只需团队代码、小型向量、Python 和声明的 HDL 工具；不需 checkpoint、PyTorch、个人数据目录或重新训练。反之，模型训练/捕获/导出另需 PyTorch/torchvision、数据和适当 checkpoint，不能由向量仿真通过推断这条链在团队环境已复验。

## 历史数字与本轮证据

个人原始记录位于 `2D_Systolic_Array/docs/logs/2026-10-14-002-performance-resume-and-padding-alpha.md`，其路径和数字不批量改写为团队结果。原始记录记载 validation 14.14%、完整层 6606→4934 拍、SRAM 端口 22212→16404 字节，以及指定 FPGA 环境/认证阻塞。这些是**个人历史证据**。

团队本轮的新编译、命令、返回码、source hashes、完整输出、负向探针、trace/events 和 A/B 数据以 [迁移记录](MIGRATION_2026.md) 链接的本轮产物为准。旧日志不会被标作团队新运行；只做本地 Quartus 输入检查也不会被标作正式综合/P&R。
