# Part6 · Alpha1 · Padding-skip 调度原型

实际实现位于共享 [TB](../../Part3_TB/tb/tb_course_vgg.sv) 的`SKIP_PADDING`分支，性能分析位于 [Part4](../../Part4_Verification/model/course_performance.py)。本目录的两个JSON记录实验配置；可执行选择由TB参数及runner的`--compare-padding-skip`提供，JSON不是另一套运行器或RTL。

za=zw=padding=0、无bias时，越界kernel位置必定贡献零；优化仅省去对应ACT_LOAD/EXEC/OFIFO_STORE/SFU_ACC四条命令。全部权重装载、psum初始化、最终ReLU和raw/final比较保留。基线可单独运行，未改DUT、等待、SRAM端口、FIFO或数值golden。

仓库根运行 [Part3命令](../../Part3_TB/README.md) 即可得到同输入/golden的完整A/B与负向回归。配置标签`personal_reference`表示导入的参考方案，在团队目录中重新测量；不是把旧个人日志当新结果。尚没有另一位队友提供的独立候选实现。

测量首尾含：首条权重写命令接受拍→最后结果读命令完成拍。包含装载、psum初始化/搬运、SFU、raw验证读、最终读、命令空拍；排除复位/首命令前5拍。计算窗口是首psum初始化接受→末ReLU完成，也包含raw验证读。命令占用+间隔互斥；state分解是另一视角，SRAM/array/MAC重叠计数不能再相加。

比较保持相同三图、checkpoint标识、shape、编码、RTL、单端口L1/psum及双向量OFIFO。1×1/2×3/3×2是合成校准，不冒充真实VGG层。本轮结果见 [证据](../../Part4_Verification/evidence/migration-20261014/)；个人历史6606→4934拍、22212→16404字节与团队新结果分别记录。

这不是连续流式阵列或新算术架构。真实host开销、课程是否接受零贡献阶段省略尚待确认；保留七阶段基线用于验收。资源/Fmax/功耗/实板结果未取得，不以周期替代能效；仅映射corelet时更不能称外部SRAM/DRAM系统功耗。
