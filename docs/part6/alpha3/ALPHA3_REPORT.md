> 本文为历史实验报告；当前目录和执行命令见 [现行入口](README.md)。历史数字与命令按原运行状态解读。
>
> 文中的时序、资源和功耗都属于 16-bit psum 版本，不能用来描述当前的 32-bit 源码。32-bit 版的构建（2026-12-21）和实板结果（2026-12-22）见 [现行入口](README.md)。周期数、检查数和预期失败的位置在两种位宽下相同。

# Part6 Alpha3 · AX7020 实板运行报告

日期：2026-11-03 至 2026-11-04（本机 Windows，Vivado 2018.3，Python F:\Anaconda\python.exe，Icarus Verilog 10.1.1）
分支：`part6-alpha3-ax7020`（未 push）
代码与证据：[Part6_Alpha/Alpha3_AX7020_OnBoard/](../../../Part4_FPGA/ax7020/)（复现说明见其 [README](README.md)）

## 结论

- **Step A（必做）完成，实板 PASS。** Part2 baseline RTL 未作任何修改（含 HW7 SRAM 模型），在 AX7020 的 PL 上运行，频率 50 MHz 和 100 MHz。3 个样本 × 2 种模式（是否 `+check_intermediate`）全部 PASS：检查数 420 / 64，mismatch 0，watchdog 0。板上计数的周期数为 9681 / 8385，与 Part3 `core_tb.v` 的 `CORE_TB_CYCLES total` 完全相同。
- **负向检查成立。** 在 golden ROM 中故意翻转 2 个比特后重新构建。板上样本 0 报 FAIL：mismatch 为 5（check_intermediate=1）和 4（=0），与预测一致。样本 1/2 仍 PASS。50 MHz 和 100 MHz 两个频率都验证过。
- **Step B（选做）未开始。** 按指示列为下一步，见文末。
- 所有数字均为实测或工具报告值；未测量的项目写作 TBD。

## 1. Git 准备

```text
git switch main          -> Already on 'main'
git pull                 -> Already up to date.
git switch -c part6/alpha3-ax7020
  -> fatal: cannot lock ref 'refs/heads/part6/alpha3-ax7020': 'refs/heads/part6' exists
git switch -c part6-alpha3-ax7020   -> 成功（决定：因已有本地分支 part6，改用连字符名）
```

开始时的 `git status --short`（均为 Zibo 的未跟踪文件，保持未跟踪）：

```text
?? .gitignore
?? "ECE 284 Final Project要求.docx"
?? Part2_RTL/rtl.zip
?? ece284fa25-main/
?? xvlog.log
?? xvlog.pb
```

提交前又出现了未跟踪的 `Part7_Presentation_Report/report_draft/`。它不是本任务创建的，未触碰、未提交。本任务只新增两个目录：`Part6_Alpha/Alpha3_AX7020_OnBoard/` 和 `docs/part6/alpha3/`。未修改 Part6_Alpha/README.md、根 README、PROJECT_STATUS、REQUIREMENTS_MATRIX，也未修改 Part1–Part5。

## 2. 板卡资料（只读）

ALINX 资料位于 F:\projects\zynq_research\AX7020。没有整体解压任何压缩包：用 Python `zipfile` 只读列出 / 读取所需条目；用户手册 PDF 先复制到 ASCII 临时目录，再用 `pdftotext`。原件未改动。

| 项目 | 结论 | 来源 |
|---|---|---|
| 器件 | XC7Z020-2CLG400I，Vivado part `xc7z020clg400-2` | 用户手册 V2.2 第 1/4 节；`course_s1_fpga/01_led/led.xpr` |
| PL 时钟 | 50 MHz 有源晶振，U18（PL_GCLK，MRCC），LVCMOS33 | 手册 5.2；`01_led/led.xdc`（`create_clock -period 20`） |
| PL LED | LED1..4 = M14 / M15 / K16 / J16，BANK35，输出 0 点亮 | 手册 7.6；`06_key_test/key.xdc` |
| PL 按键 | KEY1..4 = N15 / N16 / T17 / R17，低有效 | 手册 7.7；`06_key_test/key.xdc` |
| UART | CP2102，PS MIO48/49（UART1），115200 | 手册 6.x；早期项目 m6 记录 |
| 启动模式 | 跳线 J13：左两针 SD，中间两针 QSPI，右两针 JTAG | 手册第 4 节表 4-1 |
| PS7 预设 | ALINX `course_s2_sdk/05_ps_axi_gpio` 的 BD（DDR MT41J256M16 RE-125，32 bit） | 早期项目 `2D_Systolic_Array/scripts/m6_board.py` 的提取方法；Step B 才需要，本次未用 |
| JTAG | `localhost:3121/xilinx_tcf/Digilent/210512180081`，器件 `arm_dap_0`、`xc7z020_1` | 本次只读扫描（未编程） |

引脚复制到 [constraints/ax7020_a3.xdc](../../../Part4_FPGA/ax7020/constraints/ax7020_a3.xdc)。只约束 ALINX 文档列出的 U18、N15、N16、M14、M15、K16、J16。早期个人项目 `2D_Systolic_Array` 曾在同一块板上跑通 PS+AXI（M6.5），本次只读参考了它的脚本。

## 3. 设计

```text
U18 50 MHz -> MMCME2_BASE (VCO 1000 MHz, /CLK_DIV) -> BUFG -> clk
KEY1 | !locked -> a3_reset_sync -> rst
a3_selftest: a3_seq (TB 步进序列) -> inst_q/relu_q/D_xmem_q 寄存级 -> core (Part2 不变)
             ROM: xin/aad (激励), fin/acc/kij (golden), 3 个样本
             compare: 与 core_tb.v 相同的检查 -> mismatches/checks/cycles/watchdog/first_fail
LED1 PASS, LED2 FAIL, LED3 DONE, LED4 心跳；VIO 读计数、选样本、选模式、启动
```

- **序列器（[a3_seq.v](../../../Part4_FPGA/ax7020/rtl/a3_seq.v)）。** 每拍复现 `core_tb.v` 的一个 `#0.5 clk=0; ...; #0.5 clk=1;` 步，阶段为：复位 13 → 激活写 37 → 9×kij{复位 13、权重写 9、L0 写 9、load 9、间隔 10、36×(l0_wr、execute、空拍、等待 ofifo_valid、OFIFO→psum、空拍)} → [raw 检查 324×4] → stage6 16×14+1 → stage7 16×5 → 回读 16×8。各步的 TB 级信号由状态组合产生；等待步还依赖 `ofifo_valid`，与 TB 在 negedge 的 while 循环一致。随后像 TB 的 `*_q` always 块那样寄存进 `inst`；`reset` 直接送入 core。等待超过 200 拍时 watchdog 计数加一，与 TB 的 `WAIT_LIMIT` 相同。
- **周期分解。** 由 TB 推导：`13 + 37 + 9×(50 + 36×(5+18)) + [324×4] + 225 + 80 + 128` = 9681 / 8385，每个向量的 OFIFO 等待为 18 拍。TB 各阶段计数差 1 是 `cycles` 读写竞争所致，总数不受影响。
- **检查（与 TB 相同）。** raw 324 项（仅 inter）；stage6 共 16 项 `relu(sfp)==final`，inter 时另加 16 项 `sfp==acc`；stage7 16 项 `sfp==final`；回读 16×(`relu(sfp)==final`、[inter]`sfp==acc`、`sfp==final`)。总计 420 / 64 项。golden 字比请求早一拍读出，在 TB 比较的同一拍与 `sfp_out` 比较。只实现 TB 的 `expected_final=relu` 模式；`gen_mem.py` 遇到含负数的 psum.txt 会报错。
- **与 TB 的有意差别。** 内核忽略的字段驱动为 0，而 TB 保留上次的粘滞值：`CEN_pmem=1` 时的 `A_pmem`；不读且非 `l0_wr` 时的 `A_xmem`；不写时的 `D_xmem`。
- **SRAM 到 BRAM。** 没有使用 FPGA 包装。HW7 `sram_32b_w2048` 不改动就被 Vivado 推断为每 bank 2 个 RAMB36（真双口：A 口写 READ_FIRST，B 口带寄存读地址）；xmem 1 bank + pmem 4 bank，共 10 个 RAMB36。Vivado 给出地址冲突 INFO（Synth 8-6430）。本序列中 `Q` 的使用者（L0 捕获、SFU acc）只用紧邻上一条指令的读结果，中间没有写入，因此该冲突无影响，实板 PASS 也证实了这一点。（曾准备一个 NO_CHANGE BRAM 替代模型并仿真通过；确认不需要后已删除，未进入构建。）
- **ROM 来源。** [gen_mem.py](../../../Part4_FPGA/ax7020/scripts/gen_mem.py) 读取 `Part4_Verification/vectors/course-template-best/sample-0000{0,1,2}/v2026/` 中的 input、weight、acc_address、psum、psum_acc、psum_kij，去掉 `#` 行，生成 `$readmemb` 文件，源文件 SHA-256 记录在 `mem_manifest.json`。`--corrupt` 翻转 fin[样本0][onij 5] 的 bit0（4 项检查用到）和 kij[样本0][地址 100] 的 bit0（1 项，仅 inter）。
- **可切换 RTL。** `run_sim.py` / `run_build.py` 的 `--core-filelist` 默认是 `Part2_RTL/filelists/core.f`；Alpha2 合并后改为其 filelist 即可。要求顶层模块仍为 `core`、端口相同；若周期改变，同步更新 `a3_common.py` 中的 `EXPECT_CYCLES`。

## 4. 命令与结果

所有命令均在仓库根目录执行，`$py = F:\Anaconda\python.exe`。各脚本内部调用的 iverilog / xvlog / xelab / xsim / vivado 完整命令行，记录在对应日志第一行 `COMMAND:`，路径为 `Part6_Alpha/Alpha3_AX7020_OnBoard/evidence/<tag>/`。

### 4.1 仿真（构建前）

```text
$py -B Part6_Alpha/Alpha3_AX7020_OnBoard/scripts/run_sim.py --tag sim-final
A3_SIM_CASE iverilog_base OK
A3_SIM_CASE xsim_base OK
A3_SIM_CASE iverilog_corrupt OK
A3_SIM_CASE xsim_corrupt OK
A3_SIM_PASS
```

每个用例运行 7 次：自动启动 1 次 + 3 样本 × 2 模式。base：全部 `pass=1`，checks 420 / 64，cycles 9681 / 8385。corrupt：样本 0 `fail=1`、mismatches 5 / 4，first_fail 分别为 `c0000064`（raw，索引 100）和 `a0000005`（finr，索引 5）；样本 1/2 PASS。结果：**PASS**（证据 `evidence/sim-final/`）。

开发中的调试仿真（`dbg-iv`、`sim-dbg-bram`）同样全部通过；对应代码已删除，因此证据也已删除。

### 4.2 构建（Vivado 2018.3 batch，非工程模式）

| 命令 | 结果 |
|---|---|
| `run_build.py --clk-div 20 --variant base --tag build-base-50mhz` | **OK**，setup WNS 10.513 ns，hold WNS 0.043 ns，214 s |
| `run_build.py --clk-div 20 --variant corrupt --tag build-corrupt-50mhz` | **OK**，10.513 / 0.043 ns，216 s |
| `run_build.py --clk-div 10 --variant base --tag build-base-100mhz` | **OK**，1.468 / 0.036 ns，215 s |
| `run_build.py --clk-div 10 --variant corrupt --tag build-corrupt-100mhz` | **FAIL**：`[Chipscope 16-302] Could not generate core for dbg_hub`（`.Xil` 临时路径 147 字符超限）。证据改名为 `build-corrupt-100mhz-attempt1-pathlen/` 保留 |
| `run_build.py --clk-div 10 --variant corrupt --tag bc100` | **OK**，1.468 / 0.036 ns，259 s |
| `run_build.py --resummarize ...`（前三个） | 用改正后的门限重新判定，均 OK |

关于 `--resummarize` 和 synth 探测：
- 最初的 synth 探测（`--mode synth`）发现两件事：字符串 generic 加引号后，`MEM_DIR` 会把引号带进值里，导致 `$readmem` 打不开文件（已修复）；HW7 SRAM 直接映射为 BRAM。
- 之后门限改为：必须出现 5 条 `$readmem data file ... is read successfully`，且没有 `Synth 8-4445`。
- `run_build.py` 现会拒绝超过 112 字符的 work 路径。

资源，取自 100 MHz base 的 `route_utilization*.rpt`：

| 部分 | LUT | 其中 LUTRAM | FF | RAMB36 | RAMB18 | DSP |
|---|---|---|---|---|---|---|
| 全芯片 | 4053（7.6 %） | 128 | 4213（4.0 %） | 14 | 5 | 0 |
| core（Part2，含 SRAM） | 2607 | 104 | 2053 | 10 | 0 | 0 |
| 序列器 a3_seq | 325 | 0 | 43 | 0 | 0 | 0 |
| ROM / 比较 / 计数 | 33 | 0 | 241 | 4 | 5 | 0 |
| VIO + dbg_hub | 1081 | 24 | 1845 | 0 | 0 | 0 |

功耗来自 `report_power`，为 vectorless 估计，置信度 Medium，并非实测：
- 50 MHz：总 0.247 W（动态 0.138 W，器件静态 0.109 W）
- 100 MHz：总 0.278 W（动态 0.169 W）
- 板级实测功耗：TBD

时序余量换算：100 MHz 构建的最差路径 = 10 − 1.468 = 8.532 ns，约等于 117 MHz。这只是由 slack 推算的估计，板上未在 100 MHz 以上运行（TBD）。

### 4.3 实板（JTAG 易失性配置 + VIO）

```text
$py -B Part6_Alpha/Alpha3_AX7020_OnBoard/scripts/run_hw.py --build-tag <build> --tag <hw-tag> [--runs "s:m ..."]
```

脚本执行：`hw_run.tcl` → `connect_hw_server` → 选择唯一匹配 `*210512180081*` 的 target → `program_hw_devices`（DONE pin = 1）→ 读自动运行的结果 → 依次经 VIO 设置 sample/inter 并给出 start 上升沿 → 读回。之后核对 run 计数 +1、BUILD_ID、检查数、周期数和 PASS/FAIL 预期。

| hw tag | 比特流 | BUILD_ID 读回 | 结果 |
|---|---|---|---|
| `hw-base-50mhz-attempt1` | build-base-50mhz | — | 编程成功（DONE=1），但脚本按 `probe_in0` 名查找 VIO probe，而 2018.3 的 `PROBE_PORT` 是数字；常量 BUILD_ID 被拆成逐位 `<const*>` probe。属脚本错误，已修复 |
| `hw-base-50mhz` | build-base-50mhz | A3000032 | **PASS**：7 次运行全部 pass=1；inter=1 时 420 checks / 9681 cycles，inter=0 时 64 / 8385；mismatch 0，watchdog 0 |
| `hw-corrupt-50mhz` | build-corrupt-50mhz | A3C00032 | **符合预期**：样本 0 FAIL（inter=1：5，first_fail c0000064；inter=0：4，a0000005）；样本 1/2 PASS；周期与 base 相同 |
| `hw-base-100mhz` | build-base-100mhz | A3000064 | **PASS**：同 50 MHz，7/7 |
| `hw-corrupt-100mhz` | bc100 | A3C00064 | **符合预期**：同 50 MHz 的负向结果 |
| `hw-base-100mhz-final --runs "0:1"` | build-base-100mhz | A3000064 | **PASS**：最后重新烧回 base 100 MHz，板子停在样本 0 / inter=1 的 PASS 状态 |

100 MHz 时一层（含 raw 检查读回）用 9681 拍 = 96.81 µs，不含 raw 检查为 8385 拍 = 83.85 µs。这些时间由实测周期数 ÷ 配置时钟算出；时钟频率本身没有用外部仪器测量。

最终板子状态：base 100 MHz 比特流（易失；断电即丢失）。LED1（PASS）、LED3（DONE）亮，LED4 闪烁，LED2（FAIL）灭。

## 5. 决定记录

1. 分支名改为 `part6-alpha3-ax7020`（git 不允许与已有分支 `part6` 并存）。
2. 没有加 SRAM 包装：Vivado 直接把 HW7 模型推断成 BRAM，Part2 RTL 完全原样使用。
3. 序列器每拍一个 TB 步，周期数因此可与 Part3 TB 逐拍对照；内核忽略的字段驱动为 0，而非 TB 的粘滞值。
4. 三个样本放进同一组 ROM，由 VIO 选择；负向检查使用独立构建（golden 翻转 2 bit），并在 50 MHz 和 100 MHz 各验证一次。
5. 选定时钟为 100 MHz（时序满足）。未尝试更高频率。
6. 比特流、DCP、ROM 镜像不入库（`work/`，已 git-ignore）；`summary.json` 记录它们的 SHA-256。约 6.5 MB 的文本报告和日志入库。

## 6. 下一步（Step B，未开始）

计划，复用早期项目 M6.5 在同一块板上已验证的流程：
1. 用 `m6_board.py` 的方法，从 ALINX `05_ps_axi_gpio` BD 提取 PS7 `PCW_*` 预设，生成 ps_config.tcl 并复制进仓库。BD 包含 PS7、M_AXI_GP0、axi_interconnect、proc_sys_reset 和 `a3_axi_top`（module reference）。
2. `a3_axi_top` 提供 AXI-Lite 寄存器（ID / CTRL / STATUS / CYCLES）和 BRAM 窗口：xin、aad 由 PS 写入；结果 RAM 按检查顺序捕获 `sfp_out`。序列器复用 `a3_seq.v`。
3. 用 xsct 生成 BSP 并构建应用（SDK 2018.3，F:\Vivado\SDK\2018.3）。裸机程序负责：装入向量、启动、轮询、读回、按 TB 规则与 golden 比较，并在 UART 打印 `PASS/FAIL + cycles`。
4. 通过 xsct 执行 `fpga -file`、`ps7_init`、`dow`、`con`，全部经 JTAG，不写 flash；在 `work/` 下建 venv 安装 pyserial，抓取 COM 口输出。

## 7. 可直接贴入最终报告（English）

> 下面的英文文字和表格描述 16-bit psum 版本。要描述当前的 32-bit 源码，请改用 [README](README.md) 里的数字；32-bit 的损坏 golden 版本只在 50 MHz 上验证过。

**On-board validation (Alpha3).** We ran the unmodified Part2 accelerator core on an ALINX AX7020 board (Zynq XC7Z020-2CLG400I), using the programmable logic only. A hardware sequencer replays the Part3 template testbench one TB step per clock. It drives the core with stimulus ROMs generated from the Part4 vectors, and on-chip compare logic performs the testbench's 420 checks (64 without intermediate checks) against golden ROMs. The design is programmed over JTAG; LEDs show PASS/FAIL, and the counts are read back through a Vivado VIO. Vivado mapped the HW7 SRAM models directly to block RAM. At both 50 MHz and 100 MHz, all three samples passed with zero mismatches. The cycle counts measured on the board (9681 and 8385) equal the Part3 simulation exactly. A negative build with two golden bits flipped reported FAIL on the board, with exactly the predicted number of mismatches (5 and 4); the unaffected samples still passed.

| Item | Result (measured on board unless noted) |
|---|---|
| Device / clock | XC7Z020-2CLG400I, PL only, core at 50 MHz and 100 MHz (MMCM from 50 MHz U18) |
| Timing (post-route) | 50 MHz: WNS +10.513 ns; 100 MHz: WNS +1.468 ns, WHS +0.036 ns |
| Resources (100 MHz) | 4053 LUT (7.6 %), 4213 FF (4.0 %), 14 RAMB36 + 5 RAMB18, 0 DSP; core alone 2607 LUT, 2053 FF, 10 RAMB36 |
| Functional result | 3/3 samples PASS in both modes; 420 / 64 checks, 0 mismatches |
| Cycles per layer | 9681 (with raw-psum checks) / 8385, identical to Part3 TB; 96.8 µs / 83.9 µs at 100 MHz |
| Negative check | corrupted golden: sample 0 FAIL with 5 / 4 mismatches (as predicted), samples 1–2 PASS |
| Power | 0.278 W total, 0.169 W dynamic at 100 MHz (Vivado vectorless estimate); board measurement TBD |

## 8. Needs Zibo

1. **请给开发板拍一张照片**，用于报告：LED1（PASS）和 LED3（DONE）亮、LED4 闪烁、LED2（FAIL）灭。板子目前已经是这个状态（base 100 MHz，易失配置）。如果断过电，重新烧录即可：
   `F:\Anaconda\python.exe -B Part6_Alpha/Alpha3_AX7020_OnBoard/scripts/run_hw.py --build-tag build-base-100mhz --tag hw-photo --runs "0:1"`
   最好让照片里也能看到 LED 丝印（LED1–LED4）。可选：按 KEY2 重跑一次。
2. 确认分支名 `part6-alpha3-ax7020` 是否可以接受（`part6/...` 与已有分支 `part6` 冲突）。确认后再由你 push / 开 PR。
3. 是否要做 Step B（PS7 + AXI + UART），计划见第 6 节。
4. 本次没有被权限阻止的命令。
