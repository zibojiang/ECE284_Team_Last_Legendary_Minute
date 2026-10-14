# 团队项目目录骨架

建立日期：2026-10-14。按团队当前决定，先参考2025 Fall项目的目录布局建立骨架。

**这些是2025参考目录名，不是已确认的2026提交要求，也不表示对应功能已经实现或验收。** 今年Part1～7的任务编号与下列目录不一一对应；SIMD、Reconfigurable、Poster和ProgressReport不因此成为今年必做项。后续以今年正式要求和团队决策为准，可通过提交包映射适配。

```text
ECE284_Team_Last_Legendary_Minute/
├─ README.md                       现有团队协作说明
├─ README_STRUCTURE.md             本目录说明
├─ LICENSE                         现有许可证
├─ Part1_Vanilla/
│  ├─ README.md
│  ├─ software/
│  │  └─ misc/
│  ├─ hardware/
│  │  ├─ verilog/
│  │  ├─ datafiles/
│  │  └─ sim/
│  └─ synth/
├─ Part2_SIMD/
│  ├─ README.md
│  ├─ software/
│  │  └─ misc/
│  └─ hardware/
│     ├─ verilog/
│     ├─ datafiles/
│     └─ sim/
├─ Part3_Reconfigurable/
│  ├─ README.md
│  ├─ software/
│  │  └─ misc/
│  └─ hardware/
│     ├─ verilog/
│     ├─ datafiles/
│     └─ sim/
├─ Part4_Poster/
│  └─ README.md
├─ Part5_Alpha/
│  └─ README.md
├─ Part6_Report/
│  └─ README.md
└─ Part7_ProgressReport/
   └─ README.md
```

叶子空目录放置`.gitkeep`，以便后续提交Git时保留目录；它不是源码、验证结果或完成标记。本次仅建立本地文件，未暂存、提交或推送。

## 接入代码时的约定

- 当前没有复制个人开发工程或往年学生实现，没有可执行训练/仿真/综合入口。不要仅把现有Python脚本或RTL移动到新目录：先审阅其完整依赖、导入路径、源码ROOT、TB数据路径及工程配置，再通过增量PR接入。
- 保留团队已有修改。共享代码以后以团队合并版本为准，不与个人工程自动双向覆盖。
- 小型向量、manifest与必要验证证据随相应实现管理；checkpoint、数据集和大型构建产物另行约定获取方式，不默认加入仓库。
- `sim/filelist`应在实际源码与工具入口确定后生成；本次没有伪造空filelist、notebook、PDF报告或结果文件。
- Alpha确定后再创建`Part5_Alpha/Alpha1_<Name>/`等子目录。不复制往年Alpha名称或成果来表示本组已实现。
- 当前骨架不声明最终ZIP命名、评分权重或扣分比例；这些2025规则尚未确认在2026沿用。

参考布局来源：本地2025学生项目`ECE284FA25TheBestGroupFinalSubmission-main`的README（仅参考目录组织，未引入其源码作为运行依赖）。本说明不依赖个人电脑上的资料目录才能使用。
