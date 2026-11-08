# Part3 · 当前接口 testbench 与提交包

[core_tb.v](core_tb.v) 是课程模板适配后的主 testbench，连接 Part2 的 core。TB 逐拍产生 inst[33:0] 和额外的 inst_relu，完成七阶段：

1. 将 activation / weight 写入 xmem。
2. 经 L0 将权重装入 PE。
3. 将 activation 装入 L0。
4. 执行阵列计算。
5. 经 OFIFO 将结果写入 pmem。
6. 用 SFU 累加并写回。
7. 用 SFU 执行 ReLU 并写回，随后读回检查。

RTL 来源由 [core.f](../Part2_RTL/filelists/core.f) 指定。旧命令接口 testbench 和 VGG 编译清单已退役；run.py 默认运行当前模板流程，--numeric 运行当前 RTL 的数值边界检查。

## 运行

从仓库根目录执行：

```powershell
$py = 'F:\Anaconda\python.exe'
$vivado = 'F:\Vivado\Vivado\2018.3\bin'
& $py -B Part3_TB/run.py --vivado-bin $vivado
& $py -B Part3_TB/run.py --numeric --vivado-bin $vivado --check-failure-paths
& $py -B Part3_TB/make_submission.py --vivado-bin $vivado
```

主流程委托 [run_template_tb.py](../Part4_Verification/scripts/run_template_tb.py)：三张图、两种命名、完整中间值检查，以及错误数据、截断和命名歧义等负例。XSim 使用 Verilog-2001 编译主 RTL/TB；PATH 有 iverilog/vvp 时自动同跑。结果以新运行的 summary 和日志为准。

[make_submission.py](make_submission.py) 组装 hardware/{verilog,datafiles,sim/filelist}，从 sim/ 编译运行，检查正常数据通过、坏 golden 失败及替换样本通过。提交包从当前源码生成，不使用旧 rtl.zip；最终布局仍应与教师正式要求核对。

## 数据与通过条件

默认数据路径为 ../datafiles/（相对运行时 sim/）。每个角色必须恰好存在一种可接受命名：

- activation：input.txt / activation.txt / activation_tile0.txt。
- weight：单个 weight.txt，或九个 weight_itile0_otile0_kij0..8.txt。
- expected：psum.txt / out.txt；另需 acc_address.txt。

支持以 # 开头的注释、空行和 CRLF。+check_intermediate 额外检查逐 kernel offset 的 psum_kij.txt 和累加后的 psum_acc.txt。正常样本有 420 项完整检查或 64 项默认检查。

成功必须有 CORE_TB_PASS errors=0，错误必须被识别；模拟器退出码本身不能证明通过。CORE_TB_CYCLES 分开记录计算阶段、检查和读回开销，性能比较必须使用相同窗口。

[tb_course_numeric.sv](tb/tb_course_numeric.sv) 和 [course_numeric.f](filelists/course_numeric.f) 保留为当前 RTL 数值检查入口；sim_tools.py 提供工具发现、超时管理和日志辅助。

**分发限制：** 课程模板和 HW7 文件保留原作者声明；core_tb.v 及包含它的提交包仅用于私有仓库和课程私下提交。

[Part4 向量与验证](../Part4_Verification/README.md) · [历史模板证据](../Part4_Verification/evidence/)
