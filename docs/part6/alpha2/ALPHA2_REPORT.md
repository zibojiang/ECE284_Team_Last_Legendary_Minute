> 本文为历史实验报告；当前目录和执行命令见 [现行入口](README.md)。历史数字与命令按原运行状态解读。
>
> 文中的频率、功耗、资源以及由它们推导的 latency 和能量都属于 16-bit psum 版本，不能用来描述当前的 32-bit 源码。32-bit 结果（2026-12-22）见 [现行入口](README.md)。周期数在两种位宽下相同。

# Part6 Alpha2 报告：流水化（streaming）脉动阵列 · 2026-11-03/04（ieng6）

分支 `part6-alpha2-pipelined`（从 `main` @ `5a4ac12` 创建；本地原名 `part6/alpha2-pipelined`，因GitHub上已有 `part6` 分支，push前改名）。设计说明：
[DESIGN.md](DESIGN.md) · 使用说明：
[README.md](README.md)。
原则：基线（Part2_RTL/rtl、Part3_TB/core_tb.v、Part4向量/脚本、Part5结果）冻结不改；所有数字为本次实测，
由实测推导的数字（latency = cycles / Fmax，energy = power × latency）均标注“推导”。

## 0. 结论

- **思路**：同样64个 `course_ws_pe`、同样的weight-stationary数据流，但每个周期送入一个activation向量（输入按行skew，
  输出在OFIFO内逐列deskew），OFIFO在执行期间同时排空到psum SRAM（模板注释原话 “Ideally, OFIFO should be read while
  execution”）。`core` 端口与 `inst[33:0]` 编码**完全不变**，没有新增控制位；`core.v` 原样复用。
- **周期**：stage 1–5 从 **7951 → 616**（12.9×），整层 stage 1–7 从 **8256 → 921**（8.96×）；叠加 padding-skip
  （`+skip=2`）为 653（12.6×）。三张图完全相同。
- **硬件代价**（Quartus 19.1，同器件/SDC/20% toggle/virtual pin）：Fmax（Slow 1200mV 100C）**99.03 MHz**（基线 98.16），
  LE 5,269（+11.1%），寄存器 2,806（+24.2%），0 memory bit，总功耗 168.44 mW（+2.8%）。
- **推导**：每层latency（按各自Fmax）84.11 µs → 9.30 µs（9.04×）；50 MHz下每层能量 27.06 µJ → 3.10 µJ（8.72×）。
- **验证**：iverilog 10.2 默认参数、课程流程，70个用例全部符合预期：基线仍全部PASS且周期不变；Alpha2 3张图×两种命名
  ×{TA模式, `+check_intermediate`}全部 errors=0（raw 324 / 累加16 / ReLU 16 零mismatch）；7个负例FAIL；7个RTL变异
  全部FAIL；危险调度变异FAIL；未改的基线TB跑Alpha2 RTL也PASS（向后兼容）。精度不变（psum逐位一致，Part1 test 91.79%）。

## 1. 环境

| 项目 | 值 |
| --- | --- |
| 主机 | ieng6（Linux 3.10），磁盘配额 5 GB（开始时用 1010M，结束时约 1.05 G） |
| 仿真 | `/usr/bin/iverilog`、`/usr/bin/vvp`：Icarus Verilog version 10.2 (stable) |
| Quartus | `/software/quartus-lite/quartus/bin/`，Quartus Prime 19.1.0 Build 670 Lite，≤4线程，nohup后台，一次只跑一个编译 |
| Python | `/software/Python/python-3.11.3/bin/python3.11`（系统python3为3.6）；无matplotlib，图用纯SVG + `rsvg-convert` 出PNG |

## 2. 执行过的命令与结果（按时间顺序）

| # | 命令（仓库根目录） | 结果 |
| --- | --- | --- |
| 1 | `git switch -c part6/alpha2-pipelined` | OK（push前改名为 `part6-alpha2-pipelined`） |
| 2 | `git mv Part6_Alpha/README.md Part6_Alpha/configs Part6_Alpha/Alpha1_PaddingSkip/`，修正链接，新建 `Part6_Alpha/README.md` 索引 | commit `8f93cff`（第一个commit） |
| 3 | 基线剖析：在 `work/probe/sim` 用 `Part2_RTL/filelists/core.f` + `Part3_TB/core_tb.v` + `tb/stage_profiler.v` 生成filelist，`/usr/bin/iverilog -o compiled -c filelist && vvp compiled` | **PASS** errors=0 checks=64；`CORE_TB_CYCLES total=8385 stages1to5=7951 stage6=225 stage7=80 readback=129`；profiler见第3节 |
| 4 | 同上 + 临时 `trace.v`（只读层次引用）打印 kij0/nij0 每拍状态 | 每个向量 23 拍（第3节表） |
| 5 | Alpha2 首次仿真（`filelists/core.f` + `tb/core_tb_pipelined.v`），`vvp compiled +check_intermediate` | **PASS** errors=0 checks=420，stages1to5=616 |
| 6 | `vvp compiled +check_intermediate +skip=0/1/2` | 三种均 **PASS**（checks 420/240/196；stages1to5 616/436/392） |
| 7 | `$PY -B .../scripts/run_alpha2.py --quick` | 25例中24符合预期；1例“kij8 weight第3行bit2翻转”PASS——独立golden显示该翻转对输出**无影响**（0/128），不是有效负例 → 改为由golden自动挑选会改变输出的bit |
| 8 | `$PY -B .../scripts/run_alpha2.py`（全量第1次） | 69例中68符合；`S1` 去掉“等待上个kij排空再load”的门控后仍PASS → 分析见第5节，改为信息性用例（预期PASS），另加真正的危险变异 `S2` |
| 9 | `$PY -B .../scripts/prepare_quartus_alpha2.py`，在包内 `nohup quartus_sh -t compile.tcl`，`quartus_sta -t reg2reg_sta.tcl`，`$PY -B -m Part5_FPGA.scripts.summarize_quartus <包> --out-root .../results/quartus` | run `run-20261104T073111Z-ccc3b7`：flow successful，0 errors；**Fmax 82.56 MHz**（瓶颈 `u_ofifo|read_ptr → pmem_d`，4:1读mux），272 memory bits（deskew被映射为M9K shift taps） |
| 10 | 改RTL：OFIFO改为shift FIFO（entry 0恒为队头寄存器），deskew寄存器加同步reset；中止正在跑的旧RTL回归 | 冒烟仿真 skip=0/2 **PASS**，周期不变 |
| 11 | 同 #9，第2次Quartus | run `run-20261104T202839Z-ad9d09`：flow successful，0 errors；**Fmax 99.03 MHz**，0 memory bits（最终结果） |
| 12 | `run_alpha2.py` 全量（第3次） | 中途退出：M5变异的匹配串因加reset而不再唯一匹配（脚本按设计拒绝），修正匹配串 |
| 13 | `$PY -B Part6_Alpha/Alpha2_PipelinedArray/scripts/run_alpha2.py`（最终） | **`RESULT ALL_EXPECTED cases=70`** → [results/verify-20261104T204101Z-4e4d7d](../../../Part3_Verification/pipelined/results/verify-20261104T204101Z-4e4d7d/summary.md) |
| 14 | `$PY -B Part6_Alpha/Alpha2_PipelinedArray/scripts/plot_cycles.py` | 生成 `cycles_per_stage.svg/.png` |
| 15 | README中的单次手动运行命令在scratch目录复现 | **PASS** checks=420，`total=2346 stages1to5=616` |

`$PY` = `/software/Python/python-3.11.3/bin/python3.11`。每个仿真用例：新建 `sim/` + `datafiles/`，`/usr/bin/iverilog -o compiled -c filelist`（无任何额外flag），在 `sim/` 下 `vvp compiled [plusargs]`。6个编译（baseline/alpha2/compat × 是否带profiler）编译输出均为 **0 行**。

## 3. 基线：为什么每个向量要 23 拍（实测）

stage 1–5 窗口 7951 拍的独占分类（[stage_profiler.v](../../../Part3_Verification/pipelined/tb/stage_profiler.v)，只读层次引用，不改TB）：
reset 110；stage 1 xmem写 108（激活36 + 权重72）；stage 2 kernel→L0/PE 144；stage 3+4 指令 648；stage 5 pop 323；
**等待阵列/OFIFO 6156（77.4%）**；idle 462（模板intermission 99、每次pop后的空指令324等）。MAC总数 20736 = 324×64，
**MAC利用率 4.1%**。

| 拍 | 事件 | 原因 |
| ---: | --- | --- |
| 1 | `{xmem read nij, l0_wr}` | HW7 SRAM 读延迟 |
| 2 | `{execute}`，L0锁存激活 | `l0_wr` 经过一级译码寄存器以对齐SRAM延迟 |
| 3 | 空，`execute_d && act_valid && !busy` → `exec_start` | `execute` 的译码寄存器 |
| 4–19 | 阵列忙，`exec_cycle` 0..15 | 波前：PE(r,c)在第 r+c 步，最后一列第15步，再加输出寄存器 |
| 20 | `out_valid` → OFIFO push | 阵列输出寄存器 |
| 21 | `ofifo_valid`=1，TB在negedge看到 | TB寄存下一条指令 |
| 22 | `{ofifo_rd, psum写}` | stage 5 |
| 23 | 空指令 | 模板写法（清 `ofifo_rd`） |

阵列本身是正确的脉动阵列，但 `course_ws_array` 只在空闲时接收新向量，TB也要等 `ofifo_valid` 才发下一个向量；23拍里只有2拍是发射。

## 4. Alpha2 设计要点（详见DESIGN.md）

- 新模块 `course_ws_array_stream`：行 r 的输入延迟 r 拍（28级4-bit+valid），64个PE原样复用（`step=1, clear=0`）。
- 新模块 `course_ofifo_stream`：第 c 列延迟 7−c 拍（28×16-bit，同步reset）对齐后一次push整向量；4项shift FIFO，
  队头为固定寄存器，允许满时同拍push+pop。
- `corelet`（拷贝修改，端口不变）：`exec_start = execute_d && act_valid`（不再等阵列空闲）；
  `ofifo_valid = count > inst[6]`（扣除当前指令上已发出的pop）。无pop挂起时与基线含义相同。
- TB `core_tb_pipelined.v`：只替换kij循环。每拍由两个“线程”合成一条指令：发射线程（下一kij的kernel写xmem 8拍、
  写L0 8拍在当前kij排空时进行；8次 `load` 在上一kij最后一个向量pop后进行；之后每拍 `{读nij t, l0_wr}` + `{execute nij t−1}`）；
  pop线程（只要negedge看到 `ofifo_valid` 就同拍带 `{ofifo_rd, psum写 kij*36+nij}`）。不再每kij reset。内存映射、
  数据文件、stage 6/7、读回、检查和 `CORE_TB_PASS/FAIL` 标记不变。
- 可选 `+skip=1`：只算 `acc_address.txt` 引用到的144个psum；`+skip=2`：再跳过padding边框（za=zw=0、无bias，贡献恒为0；
  即Alpha1思路用在本流程），stage 6只累加剩下的100项。

## 5. 验证（最终回归 `verify-20261104T204101Z-4e4d7d`，70例全部符合预期）

独立golden（runner内自写整数卷积，非Part4生成器）先对3张图复现 `psum_kij.txt`（324）、`psum_acc.txt`（16）、`psum.txt`（16），
且2025/2026两种命名数据一致：全部 True。

| 组 | 用例 | 预期 | 结果 |
| --- | --- | --- | --- |
| 基线（冻结）回归 | 3图 × {v2026, v2025} × {TA, `+check_intermediate`} = 12 | PASS | 12/12 PASS，errors=0，checks 64/420，total 8385/9681，stages1to5=7951（与Part3/4记录相同） |
| Alpha2 | 同上 12 | PASS | 12/12 PASS，checks 64/420，total 1050/2346，stages1to5=616 |
| Alpha2 + skip | skip=1/2 × 3图 × {v2026+inter, v2025 TA} = 12 | PASS | 12/12 PASS（checks 240/196/64） |
| 向后兼容 | 未改的 `Part3_TB/core_tb.v` 跑Alpha2 RTL，3图 `+check_intermediate` | PASS | 3/3 PASS，checks=420，stages1to5=7303（每向量21拍） |
| 负例（Alpha2，TA模式） | `psum.txt` 第8行LSB翻转 | FAIL | FAIL errors=4 |
| | `weight.txt` 第41行bit31翻转（golden：改变5/128个输出） | FAIL | FAIL errors=20 |
| | 2025命名 `weight_..._kij8.txt` 第1行bit31（golden自动挑选：改变输出） | FAIL | FAIL errors=4 |
| | `input.txt` 第15行bit31（golden：改变43/128） | FAIL | FAIL errors=36 |
| | `psum.txt` 截掉最后一行 | FAIL | FAIL errors=5 |
| | `psum_kij.txt` 第100行LSB，`+check_intermediate` | FAIL | FAIL errors=1 |
| | `+skip=2` 下 `input.txt` 第15行bit31 | FAIL | FAIL errors=36 |
| RTL变异（scratch副本，`+check_intermediate`） | M1 第3列deskew少1拍 | FAIL | FAIL errors=214 |
| | M2 输入skew少1拍（行≥2） | FAIL | FAIL errors=240 |
| | M3 `ofifo_valid` 不扣除挂起pop（=!empty） | FAIL | FAIL errors=259 |
| | M4 每个新向量清空PE | FAIL | FAIL errors=421 |
| | M5 第6列deskew取第7列数据 | FAIL | FAIL errors=230 |
| | M6 pop时队头不前移 | FAIL | FAIL errors=213 |
| | M7 2项FIFO且满时不收push（基线规则） | FAIL | FAIL errors=412 |
| TB调度变异 | S2 每kij最后8个向量在阵列中时多发8次 `load`（L0仍是同一kernel，只有“飞行中”冒险会出错） | FAIL | FAIL errors=143 |
| | S1 去掉“上个kij全部pop后才load”的门控（信息性） | PASS | PASS：本调度中下一kernel写xmem+写L0共16拍，已长于阵列排空的15拍，门控是保险，代价共8拍（608 vs 616） |
| 性能剖析 | baseline / alpha2 / skip1 / skip2 / compat × 3图（带profiler） | PASS | 15/15 PASS，三图周期完全相同 |

## 6. 性能（实测，三图相同，TA模式）

| 调度 | stage 1–5 | stage 6 | stage 7 | 整层 1–7 | 含读回总数 | 发出MAC | stage 1–5 MAC利用率 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 基线 | 7951 | 225 | 80 | 8256 | 8385 | 20736 | 4.1% |
| Alpha2 | **616** | 225 | 80 | **921** | 1050 | 20736 | **52.6%** |
| Alpha2 + skip=1 | 436 | 225 | 80 | 741 | 870 | 9216 | 33.0% |
| Alpha2 + skip=2 | 392 | 181 | 80 | 653 | 782 | 6400 | 25.5% |
| 兼容（基线TB + Alpha2 RTL） | 7303 | 225 | 80 | 7608 | 7737 | 20736 | 4.4% |

实施前的解析估计（DESIGN.md §6）：stage 1–5 ≈ 625（当时假设排空19拍），细化模型 50 + 23 + 37 + 8×61 + 18 = 616，与实测一致。
stage 6/7（305拍）不变——受模板SFU协议与单口psum SRAM限制，Alpha2后占整层33%（Amdahl）。
Alpha2的616拍：reset 11、xmem写 44（其余64次kernel写与pop重叠）、kernel→L0/PE 63、激活/执行发射 333、仅pop（排空）161、
等待 0、idle 4；307拍同时承载两个以上stage的操作。

![每阶段周期](../../../Part3_Verification/pipelined/results/verify-20261104T204101Z-4e4d7d/cycles_per_stage.png)

## 7. 硬件代价（Quartus，最终 run `run-20261104T202839Z-ad9d09`）

| | 基线 Part5 | Alpha2 v1（已弃用） | **Alpha2 最终** |
| --- | ---: | ---: | ---: |
| Fmax Slow 1200mV 100C（官方，含2 ns I/O预算） | 98.16 MHz | 82.56 MHz | **99.03 MHz** |
| Fmax Slow 1200mV −40C | 108.61 MHz | 90.58 MHz | 106.59 MHz |
| Fast 1200mV −40C | 无Fmax面板 | 无 | 无（setup slack 13.502 ns） |
| reg-to-reg Fmax（Slow 100C / −40C / Fast） | 113.61 / 130.06 / 237.93 | 102.08 / 115.47 / 206.02 | 103.0 / 116.62 / 209.64 MHz |
| LE / 组合函数 / 寄存器 | 4,743 / 4,517 / 2,259 | 4,986 / 4,581 / 2,429 | 5,269 / 5,138 / 2,806 |
| memory bits | 0 | 272 | 0 |
| 总功耗 / core dynamic / static / I/O | 163.87 / 34.96 / 118.87 / 10.04 mW | 169.76 / 40.83 / 118.89 / 10.04 | 168.44 / 39.51 / 118.89 / 10.04 mW |

v1→最终的唯一变化是OFIFO结构（见第2节 #10）。最终版官方关键路径为 `reset → PE(1,7) weight_out`（输入端口）；
内部PE路径 reg-to-reg 103.0 MHz（基线113.61，同一PE逻辑，属布局差异）。警告集合与Part5相同（无综合警告）。
功耗为vectorless（confidence Low），看不到Alpha2的PE忙碌度约为基线13倍；static功耗（118.9 mW）占主导。

## 8. 汇总（含推导值）

| 指标 | 基线 | Alpha2 | Alpha2 + skip=2 |
| --- | ---: | ---: | ---: |
| 每层周期（stage 1–7，实测） | 8256 | 921 | 653 |
| 加速比（周期） | 1 | 8.96× | 12.64× |
| Fmax Slow 100C（实测） | 98.16 MHz | 99.03 MHz | 99.03 MHz（同RTL） |
| 每层latency @Fmax（推导） | 84.11 µs | 9.30 µs（9.04×） | 6.59 µs（12.76×） |
| 功耗 @50 MHz，20% toggle（实测，vectorless） | 163.87 mW | 168.44 mW | 168.44 mW |
| 每层能量 @50 MHz（推导 = 功耗 × 周期 × 20 ns） | 27.06 µJ | 3.10 µJ（8.72×） | 2.20 µJ（12.30×） |
| LE / 寄存器（实测） | 4,743 / 2,259 | 5,269 / 2,806 | 同Alpha2 |
| 精度 | Part1 test 91.79% | 不变（逐位相同） | 不变 |
| 验证 | 零mismatch | 零mismatch，7负例+7变异+1调度变异FAIL | 零mismatch |

能量用50 MHz是因为Quartus功耗分析在SDC的50 MHz时钟下进行，功耗与latency取同一频率才自洽。

## 9. English text for the final report (ready to paste)

> 下面的英文文字和表格描述 16-bit psum 版本。要描述当前的 32-bit 源码，请改用 [README](README.md) 里的数字。

**Alpha2 – pipelined (streaming) systolic array.** In the baseline, the 8×8 weight-stationary array accepts a
new activation vector only when idle and the testbench waits for the OFIFO before issuing the next one, so each
vector costs 23 cycles of which 19 are spent waiting: 77% of stages 1–5 are idle cycles and MAC utilization is
4.1%. Alpha2 keeps the same 64 PEs and the same core ports and instruction encoding, but streams one vector per
cycle: row r receives the vector r cycles late, each column's result is deskewed in the OFIFO (7−c register
stages), and the OFIFO is drained into the psum SRAM while execution continues; `ofifo_valid` discounts the
pop already on the instruction bus so the controller can pop every cycle. The next kernel is written to L0
while the current one drains. On the squeezed VGG16 layer (features.27), stages 1–5 drop from 7951 to 616
cycles and the whole layer from 8256 to 921 cycles (8.96×), bit-exact on all three samples; combined with
padding-skip, 653 cycles (12.6×). Quartus 19.1 on EP4CGX150DF31I7AD gives 99.03 MHz (baseline 98.16 MHz) for
+11% logic elements, +24% registers and +2.8% power (vectorless, 20% toggle), i.e. a derived 9.0× lower
latency and 8.7× lower energy per layer. Verification: 70 Icarus Verilog 10.2 cases including 7 corrupted-data
cases and 8 RTL/schedule mutations that all fail as expected.

| Metric | Baseline | Alpha2 (pipelined) | Alpha2 + padding-skip |
| --- | ---: | ---: | ---: |
| Cycles per layer (stages 1–7, measured) | 8,256 | 921 | 653 |
| Speedup (cycles) | 1× | 8.96× | 12.64× |
| Fmax, Slow 1200mV 100C (measured) | 98.16 MHz | 99.03 MHz | 99.03 MHz |
| Latency per layer at Fmax (derived) | 84.1 µs | 9.30 µs | 6.59 µs |
| Power, 20% toggle @ 50 MHz (measured, vectorless) | 163.87 mW | 168.44 mW | 168.44 mW |
| Energy per layer @ 50 MHz (derived) | 27.1 µJ | 3.10 µJ | 2.20 µJ |
| Logic elements / registers | 4,743 / 2,259 | 5,269 / 2,806 | 5,269 / 2,806 |
| MAC utilization, stages 1–5 | 4.1% | 52.6% | 25.5% |
| Accuracy (Part1 W4A4, test) | 91.79% | 91.79% (bit-exact) | 91.79% (bit-exact) |
| Verification | 0 mismatches | 0 mismatches; 7 negative + 8 mutation cases FAIL | 0 mismatches |

## 10. 局限与后续

- 功耗为vectorless估计，未用仿真活动文件；Alpha2真实dynamic功耗会高于报告值。
- TB必须保证PE中仍有向量时不发 `load`（S2证明会出错）；当前靠“上个kij全部pop后再load”保证，不依赖阵列深度。
- stage 6/7未优化，现占整层33%；下一步可在流式过程中直接在SFU累加。
- 权重双缓冲（stretch）只做了分析（DESIGN.md §8，估计stage 1–5再 −13%），未实现。
- 已push为 `part6-alpha2-pipelined`；Alpha3（AX7020实板）在另一分支，本分支未触碰该目录。
