# 2026 团队项目目录

更新：2026-10-31。Part1已采用通过软件验收的队友工程，直接位于 `Part1_VGGnet` 根目录；旧实现已移到仓库外归档。见 [Part1复现入口](Part1_VGGnet/ECE284_Part1.ipynb)。其余Part保留既有实现。以下名称是团队开发结构，**不声明教师已指定最终 ZIP 目录**。课程验收结果与缺口见 [PROJECT_STATUS](PROJECT_STATUS.md)、[要求矩阵](docs/REQUIREMENTS_MATRIX.md)；旧迁移见 [MIGRATION_2026](docs/MIGRATION_2026.md)。

```text
ECE284_Team_Last_Legendary_Minute/
├─ README.md                         团队协作与运行入口
├─ README_STRUCTURE.md               本目录说明
├─ PROJECT_STATUS.md                 按 Part 区分历史、接入、本轮复验和缺口
├─ LICENSE                           原文件保留
├─ .gitignore                        定向排除工作产物/缓存/外部资源
├─ Part1_VGGnet/
│  ├─ software/{models,quantization,training,export}/
│  ├─ configs/qat_w4a4.json           原训练配置
│  ├─ artifacts/runs/                已训练best/last、日志；权重不进Git
│  ├─ artifacts/vectors/             新模型十进制导出及manifest
│  ├─ data/                          本地CIFAR-10；数据不进Git
│  ├─ verification/{golden,tests}/    本实现的软件整数参考及测试
│  ├─ ECE284_Part1.ipynb             默认复验；可选完整训练/恢复
│  └─ README.md
├─ Part2_RTL/
│  ├─ rtl/                           基础RTL与HW7 SRAM：9个模块
│  │  ├─ core.v                      corelet + 两块 SRAM
│  │  ├─ corelet.v                   不含 scratchpad SRAM
│  │  ├─ course_ws_array.v
│  │  ├─ course_ws_pe.v
│  │  ├─ course_l0.v
│  │  ├─ course_ofifo.v
│  │  ├─ course_sfu.v
│  │  ├─ course_sram.v              HW7 SRAM bank adapter
│  │  └─ sram_32b_w2048.v            原版2025 HW7行为模型
│  ├─ filelists/{core.f,corelet.f}
│  ├─ tb/                            SRAM与core集成自检
│  ├─ run_checks.py                  编译、集成及当前模型回归入口
│  ├─ results/                       实际报告与选取的运行记录
│  └─ README.md
├─ Part3_TB/
│  ├─ tb/{tb_course_vgg.sv,tb_course_numeric.sv}
│  ├─ filelists/{course_vgg.f,course_numeric.f}
│  ├─ run.py                         仿真启动；定位本仓库根
│  ├─ sim_tools.py                   工具、进程和日志辅助
│  └─ README.md
├─ Part4_Verification/
│  ├─ model/{course_integer.py,course_performance.py}
│  ├─ scripts/
│  │  ├─ export_course_vgg.py
│  │  ├─ verify_course_vgg.py
│  │  └─ verify_course_numeric.py
│  ├─ tests/                         整数、性能、门控、FPGA输入
│  ├─ vectors/vgg-one-epoch/
│  │  ├─ manifest.json
│  │  └─ sample-00000/..00002/        input/weight/raw_psum/psum/oracle
│  ├─ evidence/migration-20261014/    团队本轮复验与路径修复证据
│  ├─ work/                          新编译/运行临时产物，不入版本库
│  └─ README.md
├─ Part5_FPGA/
│  ├─ config/{compile.tcl,corelet.sdc}
│  ├─ scripts/{prepare_course_quartus.py,tool_discovery.py}
│  ├─ evidence/migration-20261014/    本地及独立目录输入检查
│  ├─ work/                          可重建输入包/EDA产物，不入版本库
│  └─ README.md
├─ Part6_Alpha/
│  ├─ README.md                      Alpha索引
│  ├─ Alpha1_PaddingSkip/
│  │  ├─ configs/{baseline.json,padding_skip.json}
│  │  └─ README.md                   共用 Part2/3/4，无重复基础 RTL
│  └─ Alpha2_PipelinedArray/         流式阵列：只放改动模块，其余按相对路径复用 Part2
├─ Part7_Presentation_Report/
│  └─ README.md                      草稿入口；最终报告/展示尚待完成
└─ docs/
   ├─ REQUIREMENTS_MATRIX.md
   ├─ MIGRATION_2026.md
   ├─ SOURCES.md
   ├─ migration/                     旧文件清单、来源/目标hash、独立复验输入
   └─ history/personal/              原样保留的个人历史日志/摘要
```

Python 包目录另有 `__init__.py`，树中省略；`work/` 是运行时输出目录，不是待维护的第二套源码。Part7 目前只有说明，不能标作已完成报告。

## 职责与依赖

- Part1 的 `software` 定义 QAT、训练、评估与目标层导出；`verification/golden` 是其独立软件整数参考。运行这些模块时 cwd 必须为 `Part1_VGGnet`。
- Part4 保留旧capture格式的整数参考、packed-hex打包和RTL验证脚本。Part1的新十进制导出尚需适配此接口；目录整合不表示新模型已经通过RTL闭环。
- Part2 保留唯一基础 RTL。Part3 两份真实 filelist 使用仓库根相对路径，引用 Part2 与各自 TB；运行器展开路径后新编译。
- Part4 使用 Part3 工具和 TB，读取仓库内已导出的三图向量。该向量→RTL 闭环无需个人目录、PyTorch、数据集或模型权重。
- Part5 主配置只引用 Part2 的 corelet 六模块闭包；不含 core、SRAM 或 TB。生成包中的 RTL 是记录 hash 的输入快照，不另外维护。
- Part6 两种配置复用 Part3 的调度和 Part4 的计数/验证，保留七阶段基线可切回；当前 padding-skip 没有改变 DUT。
- Part7 汇集最终报告和展示材料；历史与新运行证据必须明确标识，未测频率/功耗不填入虚构值。

仓库内导入与相对路径不回绕个人 `2D_Systolic_Array`。来源清单和历史 manifest 中的个人绝对路径用于追溯，运行不读取它们。checkpoint/数据集不入 Git，标识、hash 和获取边界见 [Part1](Part1_VGGnet/README.md)。工具安装位置由参数/环境明确提供。

## 旧七目录的处理

旧 `Part1_Vanilla`、`Part2_SIMD`、`Part3_Reconfigurable`、`Part4_Poster`、`Part5_Alpha`、`Part6_Report`、`Part7_ProgressReport` 经实际检查均只有占位，20 个 README/.gitkeep 已逐 hash 备份后清理，根目录不再同时摆两套 Part。旧内容、备份位置与新职责对应见 [迁移记录](docs/MIGRATION_2026.md)。

本次整合时分支为 `part6`，HEAD `19a3b12`，既有dirty状态保留，未提交或推送。旧Part1模型/训练入口及其3个专用Part4依赖已归档；旧文件位于团队仓库外归档；当前Part1不保留evidence目录。不要把大型数据、权重或生成数据库一并加入Git；转移到另一台电脑时另行复制数据和权重。
