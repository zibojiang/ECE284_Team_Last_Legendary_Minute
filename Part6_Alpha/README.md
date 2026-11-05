# Part6 · Alpha（+α）

课程Part6要求："+alpha: add anything else, e.g. techniques you learned from the course, your own idea,
thorough verification, mapping other networks, WS/OS reconfiguration, scalable multi-core design, others."
展示需聚焦本组独有的+α，简洁说明思路并证明效果（频率、功耗、精度、验证结果、收益汇总表）。

基线（Part2–5，冻结）：模板兼容 `core`/`corelet`，8×8 weight-stationary 4-bit阵列 + L0 + OFIFO + SFU + HW7 SRAM，
层 features.27（8→8，3×3，pad 1，4×4输出）。各Alpha只在自己的子目录里工作，复用的基线模块按相对路径引用，不修改
`Part2_RTL/rtl`、`Part3_TB/core_tb.v`、Part4向量/脚本或Part5结果。

| Alpha | 目录 | 内容 | 状态 |
| --- | --- | --- | --- |
| Alpha1 | [Alpha1_PaddingSkip](Alpha1_PaddingSkip/README.md) | Padding-skip调度：越界kernel位置的贡献恒为0，host/TB省去对应命令（原命令总线 `cmd_core` 流程，未改DUT） | 仿真范围已复验：每图 6606 → 4934 cycles（−25.3%）；无硬件代价数据 |
| Alpha2 | [Alpha2_PipelinedArray](Alpha2_PipelinedArray/README.md) | 流式（pipelined）WS阵列：每拍发射一个激活向量，行skew输入、OFIFO内逐列deskew，OFIFO在执行期间同时排空到psum SRAM；core端口与inst编码不变 | ✅ 每层 8256 → 921 cycles（8.96×），+padding-skip 653；Fmax 99.03 MHz（基线98.16）；168.44 mW；5,269 LE / 2,806 reg；70例回归全部符合预期。[报告](../docs/part6/alpha2/ALPHA2_REPORT.md) |
| Alpha3 | `Alpha3_AX7020_OnBoard/` | ALINX AX7020（Zynq XC7Z020）实板运行 | 在单独分支中进行（in progress in a separate branch），本分支不包含该目录 |
