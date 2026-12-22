# Alpha2 design note: pipelined (streaming) weight-stationary array

Date: 2026-11-03/04 (ieng6). Branch `part6-alpha2-pipelined` (created locally as `part6/alpha2-pipelined`; renamed before the push because GitHub already has a branch named `part6`). Baseline = frozen Part2–5 deliverable
(`Part2_RTL/rtl`, `Part3_Verification/core_tb.v`), which is not modified. Results and commands are in
[README.md](README.md) and [ALPHA2_REPORT.md](ALPHA2_REPORT.md).

Psum width: this note was written for 16-bit psums. On 2026-12-21 the default `psum_bw` became 32 in the baseline
and in Alpha2. The cycle counts are the same at both widths. Section 9 lists clock rate, power and area for each
width; 16-bit values in the other sections are marked.

## 1. Why the baseline spends 23 cycles per activation vector

Measured with Icarus Verilog 10.2 on the unchanged baseline (`Part3_Verification/core_tb.v` + `Part2_RTL`), using the
read-only [stage profiler](../../../Part3_Verification/pipelined/tb/stage_profiler.v) and a cycle trace of kij 0 / nij 0. Stages 1–5 take **7951
cycles** (identical for all three samples):

| Bucket (exclusive, stages 1–5 window) | Cycles | Share |
| --- | ---: | ---: |
| reset asserted (initial + 9 per-kij resets, 11 each) | 110 | 1.4 % |
| stage 1: xmem writes (36 activations + 9 × 8 kernels) | 108 | 1.4 % |
| stage 2: kernel → L0 (72 `l0_wr`) + L0 → PE (72 `load`) | 144 | 1.8 % |
| stages 3+4: activation `l0_wr` + `execute` instructions | 648 | 8.1 % |
| stage 5: `ofifo_rd` + psum SRAM write | 323 | 4.1 % |
| **waiting for the array / OFIFO** (nothing issued, a vector in flight) | **6156** | **77.4 %** |
| idle (template intermission 9 × 11, the TB's idle cycle after each pop, gaps) | 462 | 5.8 % |

(The 324th pop executes on the edge that closes the window, hence 323 here.)

Per activation vector the TB loop takes exactly 23 cycles (cycle trace, `work/` probe):

| Cycle | What happens | Why |
| ---: | --- | --- |
| 1 | `{xmem read nij, l0_wr}` | HW7 SRAM: data valid after the edge |
| 2 | `{execute}`; L0 captures the activation | `l0_wr` passes one decode register to meet the SRAM latency |
| 3 | idle; `execute_d && act_valid && !busy` → `exec_start` | decode register for `execute` |
| 4–19 | array busy, `exec_cycle` 0..15 | the vector's wavefront: PE(r,c) fires at step r+c, last column at step 15, then the output register |
| 20 | `out_valid` → OFIFO push | array output register |
| 21 | `ofifo_valid`=1, seen by the TB at the negedge | the TB registers its next instruction |
| 22 | `{ofifo_rd, psum write}` | stage 5 |
| 23 | idle instruction (template clears `ofifo_rd`) | TB code shape |

The array itself is a correct systolic array, but `ws_array` accepts a new vector only when idle
(`!array_busy`), and the TB waits for `ofifo_valid` before the next vector. So 64 PEs do one MAC each per
23 cycles: **MAC utilization 20736 / (64 × 7951) = 4.1 %** over stages 1–5. Only 2 of the 23 cycles per vector
(≈ 9 %) are issue slots; 16 are pipeline latency that a streaming array can hide.

Stages 6 and 7 (225 and 80 cycles) are bounded by the template SFU protocol on the single-port psum SRAM:
per output 2 reset cycles + 9 reads + 1 drain + 1 store-back (14 × 16 + 1 = 225) and 5 cycles per ReLU output.

## 2. Idea

Keep the weight-stationary dataflow and the same 64 `ws_pe` instances, but stream: **one activation
vector enters the array every cycle**. Row r gets the vector r cycles late (input skew), every PE steps every
cycle, so vector k's MAC at PE(r,c) happens at time k + r + c and successive vectors follow each other one
cycle apart. Column c of a result leaves the bottom row c cycles after column 0; the OFIFO deskews the
columns and pushes one complete vector per cycle. The TB pops the OFIFO into the psum SRAM **while execution
continues** (the course template's own comment: "Ideally, OFIFO should be read while execution").

## 3. Hardware changes (only `corelet` and two new modules)

```text
core (Part2_RTL/rtl/core.v, UNCHANGED, same ports)
  corelet (Alpha2 copy, same ports and inst encoding)
    l0                   UNCHANGED (activation register = 1-entry pipeline register)
    ws_array_stream      NEW: input skew + 64 x ws_pe (UNCHANGED, step=1, clear=0)
    ofifo_stream         NEW: per-column deskew + 4-entry shift FIFO (head = register)
    sfu x2               UNCHANGED
  u_xmem / u_pmem: sram + sram_32b_w2048 (HW7)  UNCHANGED
```

| Block | Baseline | Alpha2 | Cost |
| --- | --- | --- | --- |
| `exec_start` | `execute_d && act_valid && !array_busy` | `execute_d && act_valid` | — |
| Array input | one 32-bit activation register + `exec_cycle` counter; row r valid at step r | skew shift registers: row r delayed r cycles | 28 × (4 + 1) = 140 FFs (minus counter/register) |
| PEs | `step = busy`, `clear = start` | `step = 1`, `clear = 0` | — |
| Array output | `out_data` register captures column c at step 8+c, `out_valid` | bottom-row PE registers go straight to the OFIFO | − 256 FFs (at 16 bits: pruned to 128) |
| OFIFO | 2 × 256-bit entries, push only when not full, 2:1 read mux | deskew: lane c delayed 7−c cycles (28 × psum_bw FFs, synchronous reset); 4 entries of 8 × psum_bw bits in a **shift FIFO** whose entry 0 is always the head (no read mux on `pmem_d`); push accepted when not full **or** popping | at 32 bits: +896 deskew, +512 storage; at 16 bits: +448 deskew, +256 storage (after pruning) |
| `ofifo_valid` | `!empty` | `count > inst[6]`: a vector that is not already claimed by the `ofifo_rd` currently on `inst` | 1 comparator |

Notes:

- **Ports and instruction encoding are identical** (`clk, reset, inst[33:0], inst_relu, D_xmem, ofifo_valid,
  sfp_out`); no extra control bit is added. `core.v` is reused unchanged by relative path.
- **`ofifo_valid` refinement.** The TB samples `ofifo_valid` at the negedge and its `ofifo_rd` acts one edge
  later, so with plain `!empty` it could only pop every other cycle (count 1 with a pop pending looks
  non-empty). Subtracting the pending pop (`inst[6]`, which the core already sees) makes back-to-back pops
  safe. With no pop pending, the meaning is exactly the baseline's, so the **unchanged baseline TB also
  passes on the Alpha2 RTL** (backward compatibility, verified).
- **Lane width.** The baseline reduces the signed-32 array lanes to `psum_bw` at the psum SRAM write, Alpha2
  before the deskew registers. At the current 32 bits neither truncates anything. At 16 bits both do, and
  Quartus prunes the unused upper bits. The psum SRAM contents are bit-identical in both cases.
- **FIFO depth.** With one pop per cycle the occupancy settles at 2 (push and pop in the same edge). Depth 4
  gives 2 cycles of slack; the array cannot stall, so an overflow drops a vector (reported in simulation).
  Mutation M7 (a 2-entry FIFO that refuses a push when full, as in the baseline) fails, which shows the
  "push while popping" rule is needed.
- **FIFO structure = timing closure** (measured at 16 bits). The first version used a circular buffer with a read
  pointer: Quartus put a 4:1 read multiplexer on `read_ptr → pmem_d` (a corelet output with a 2 ns budget) and the
  official Fmax fell to 82.56 MHz; its deskew delay lines (no reset) were also mapped to M9K shift taps (272 memory
  bits). The final version shifts entries toward a fixed head register and resets the deskew registers: 99.03 MHz
  and 0 memory bits (section 9).
- **Weight-load hazard.** Weights are still shifted west→east through each row by `load`, so a `load` must not
  happen while a vector is in flight (mutation S2 proves this corrupts results). The TB enforces it by
  observation: the next kernel's 8 loads start only once the last vector of the previous kij has been popped
  (the array is then empty), not by assuming a pipeline depth.

## 4. Timing (instruction visible on `inst` during cycle n)

```text
instr n   : {xmem read nij k+1, l0_wr} + {execute}        (execute uses vector k, loaded by instr n-1)
cycle n+1 : execute_d -> exec_start, L0 activation consumed; PE(0,0) fires at the edge ending cycle n+1
            PE(r,c) fires at the edge ending cycle n+1+r+c     (row skew r, eastward hop c)
cycle n+16: column 7 of vector k valid at the bottom (PE(7,7) fired at the end of n+15)
            columns 0..6 arrived 7..1 cycles earlier and were delayed 7-c cycles by the deskew
cycle n+17: OFIFO holds vector k -> ofifo_valid (TB sees it at the negedge)
instr n+18: {ofifo_rd, psum write kij*36+nij}  (pop executes at the edge ending cycle n+18)
```

Constraints the schedule respects: `l0_wr`(k+1) and `execute`(k) may share an instruction (L0's activation
register is written and consumed on the same edge; write wins); the first `execute` after the 8th `load`
must come at least one instruction later (the 8th load shifts at the edge ending the next cycle; the first
vector of the new kij can share an instruction with the 8th load as `l0_wr` only).

## 5. Testbench schedule (`tb/core_tb_pipelined.v`)

Derived from `Part3_Verification/core_tb.v`; only the kij loop (kernel loading and stages 3/4/5) is replaced. File
handling, memory map (activations xmem 0..35, kernel xmem 1024..1031, raw psum `kij*36+nij`, accumulated
512+, ReLU 768+), stage 6/7, read-back, checks and the `CORE_TB_PASS`/`CORE_TB_FAIL` markers are unchanged.
Plain Verilog-2001. Every cycle the TB composes one instruction from two threads:

- **issue thread**, per kij: `WMEM` 8 kernel lines → xmem; `WL0` 8 × `{xmem read 1024+t, l0_wr}`; `LOAD`
  8 × `{load}` (gated on "every vector of kij−1 popped"; the 8th also carries `{xmem read nij0, l0_wr}`);
  `EXEC` 37 instructions, each `{xmem read nij t, l0_wr}` + `{execute}` of nij t−1. The next kij's `WMEM`/`WL0`
  (16 cycles on the otherwise idle xmem port) run while the current kij drains.
- **pop thread**: whenever `ofifo_valid` is high at the negedge, the same instruction also carries
  `{ofifo_rd, psum SRAM write kij*36+nij}` (stage 5 overlapped with stages 3/4).
- No per-kij reset (the baseline's 9 × 13 reset cycles and 9 × 11 intermission cycles are template shape,
  not needed by the hardware: weights are overwritten by the next 8 loads, the 3-bit L0 counters wrap).
- A watchdog fails the run if neither thread makes progress for 200 cycles; after the last pop the OFIFO must
  be empty (`ofifo_valid` low), otherwise the run fails.

Optional `+skip=<n>` (default 0 = template work): 1 computes only the 144 (kij, nij) psums that
`acc_address.txt` references (the template computes 36 nij per kij, but only a 4×4 window of 16 is used);
2 additionally skips the nij in the zero-padding border (contribution exactly 0 because za = zw = 0 and there
is no bias; the Alpha1 padding-skip idea applied to this flow), and stage 6 then accumulates only the
remaining 100 terms. With `+check_intermediate`, only the computed raw psums are read back and checked.

## 6. Expected speedup (analysis written before the RTL, then measured)

The model uses the timing of section 4 (execute → pop = 18 instructions) and the single-port xmem/psum SRAMs.

| Part | Baseline (measured) | Alpha2 model | Shrinks? |
| --- | ---: | --- | --- |
| initial reset + activations → xmem | 50 | 50 (same code) | no |
| kij 0 kernel: xmem write 8 + L0 8 + load 8 | 9 × 13 reset + 9 × (9 + 9 + 8 + 11) | 24, then the first vector | yes: per-kij reset/intermission removed, later kernels hidden behind the drain |
| per kij: 36 vectors | 36 × 23 = 828 | 36 (one per cycle) | **yes, 23×** |
| per kij: drain + next kernel | (inside the 23/vector) | max(drain to last pop 18, kernel write + L0 16) + 8 loads − 1 = 25 | — |
| stages 1–5 | 7951 | 50 + 23 + 37 + 8 × 61 + 18 = **616** | **12.9×** |
| stage 6 accumulation | 225 | 225 | no (SFU protocol, single-port psum SRAM) |
| stage 7 ReLU | 80 | 80 | no |
| layer = stages 1–7 | 8256 | **921** | **9.0×** |

Before writing RTL the drain estimate was 19 instead of 18 cycles (≈ 625 for stages 1–5); the measurement
(616, section 7) matches the refined model exactly. Amdahl: stages 6+7 (305 cycles) become 33 % of the Alpha2
layer, so further gains need the accumulation path (e.g. accumulating in the SFU while streaming) rather than
the array.

## 7. Measured (iverilog 10.2, all three samples identical)

| Schedule | stages 1–5 | stage 6 | stage 7 | layer (1–7) | total incl. read-back | MACs issued | MAC util. stages 1–5 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| baseline | 7951 | 225 | 80 | 8256 | 8385 | 20736 | 4.1 % |
| Alpha2 | 616 | 225 | 80 | 921 | 1050 | 20736 | 52.6 % |
| Alpha2 + skip=1 (referenced psums only) | 436 | 225 | 80 | 741 | 870 | 9216 | 33.0 % |
| Alpha2 + skip=2 (+ padding-skip) | 392 | 181 | 80 | 653 | 782 | 6400 | 25.5 % |
| compat: Alpha2 RTL under the unchanged baseline TB | 7303 | 225 | 80 | 7608 | 7737 | 20736 | 4.4 % |

Run `results/verify-20261104T204101Z-4e4d7d` (70 cases, all as expected); TA mode (no `+check_intermediate`).
The [32-bit psum regression](../../../Part3_Verification/pipelined/results/verify-20261222T060604Z-993fa9/summary.md)
gives the same counts in every row of this table.
With `+check_intermediate` stage 6 reads 224/180 instead of 225/181 because the window marker is sampled in a
different phase (same as the baseline). In the compat row each vector costs 21 instead of 23 cycles: the
streaming array has no separate input register and no output-capture register.

Where Alpha2's 616 stage-1–5 cycles go (profiler, exclusive buckets): 11 reset, 44 xmem writes (36 activations
+ kij 0's kernel; the other 64 kernel writes overlap with pops), 63 kernel → L0/PE, 333 activation/execute
issue, 161 pop-only (drain), 0 waiting, 4 idle; 307 cycles carry operations of two or more stages at once.

## 8. Stretch goal: double-buffered weights (analysed, not implemented)

Per kij Alpha2 still has 25 non-streaming cycles (18 drain + 8 loads − 1), i.e. 9 × 25 = 225 of the 616 cycles.
A second weight register per PE plus a bank-select bit travelling with each activation would let the next
kernel be shifted in behind the current one, so vectors of kij+1 follow kij without a bubble. The single-port
xmem then becomes the limit: 36 activation reads + 8 kernel reads per kij (kernel xmem writes moved to stage 1).
Estimate: 9 × 44 + 18 + ≈ 120 (stage 1 with all 72 kernel writes) ≈ 534 cycles for stages 1–5, i.e. −13 % on
stages 1–5 and −9 % on the layer, for +256 weight FFs, 64 4-bit 2:1 muxes and 28 more skew bits, and a
modified PE (the baseline PE could no longer be reused unchanged). Not implemented in this round: the gain is
small next to the 9× already obtained and next to the untouched stage 6/7 cost.

## 9. Hardware cost (Quartus Prime 19.1 Lite, EP4CGX150DF31I7AD, unchanged Part5 flow)

Same `compile.tcl`, `corelet.sdc` (20 ns), virtual pins, per-bit 20 % input toggle and `reg2reg_sta.tcl` as Part5;
only the source list differs. Values copied from the reports by the unchanged Part5 summarizer.

### 32-bit psums (current source, 2026-12-22)

| | Baseline [`run-20261222T205234Z-4ab797`](../../../Part4_FPGA/results/run-20261222T205234Z-4ab797/summary.md) | **Alpha2** [`run-20261222T205235Z-4b2388`](../../../Part4_FPGA/pipelined/results/run-20261222T205235Z-4b2388/summary.md) |
| --- | ---: | ---: |
| Fmax Slow 1200mV 100C (official, I/O budget) | **96.79 MHz** | 92.63 MHz |
| Fmax Slow 1200mV −40C | 107.15 MHz | 100.74 MHz |
| Fast 1200mV −40C | no Fmax panel, slack 13.585 ns | no panel, slack 13.199 ns |
| Worst official path (slow 100C) | `read_ptr` of `u_ofifo` → `pmem_d[251]` | `sfp[128]` → `pmem_d[128]` |
| Fmax register-to-register, Slow 100C / −40C / Fast −40C | 102.13 / 115.87 / 219.15 MHz | 109.67 / 123.29 / 216.08 MHz |
| Logic elements | 5,749 | 6,928 (+20.5 %) |
| Combinational functions | 5,428 | 6,794 (+25.2 %) |
| Registers | 2,917 | 4,132 (+41.7 %) |
| Memory bits / DSP 9-bit | 0 / 0 | 0 / 0 |
| Total power (20 % toggle, vectorless, Low confidence) | 170.89 mW | 178.41 mW (+4.4 %) |
| Core dynamic / static / I/O | 41.93 / 118.92 / 10.04 mW | 49.41 / 118.96 / 10.04 mW |

The official Fmax is again set by output paths: the 2 ns budget plus about 3.5 ns of clock-tree skew. Alpha2 is the
slower design here. Its worst path starts at the SFU register and passes the output multiplexer that selects the
OFIFO head or `sfp` for `pmem_d`. Its internal paths are faster than the baseline's at both slow corners.

### 16-bit psums (2026-11-04)

| | Part5 baseline `run-20261104T041133Z-41eec2` | Alpha2 v1 (superseded) `run-20261104T073111Z-ccc3b7` | **Alpha2 final** `run-20261104T202839Z-ad9d09` |
| --- | ---: | ---: | ---: |
| Fmax Slow 1200mV 100C (official, I/O budget) | 98.16 MHz | 82.56 MHz | **99.03 MHz** |
| Fmax Slow 1200mV −40C | 108.61 MHz | 90.58 MHz | 106.59 MHz |
| Fast 1200mV −40C | no Fmax panel, slack 13.448 ns | no panel | no panel, slack 13.502 ns |
| Worst official path (slow 100C) | `u_ofifo|read_ptr → pmem_d[118]` | `u_ofifo|read_ptr[0] → pmem_d[85]` | `reset → PE(1,7) weight_out[1]` |
| Fmax register-to-register, Slow 100C / −40C / Fast −40C | 113.61 / 130.06 / 237.93 MHz | 102.08 / 115.47 / 206.02 MHz | 103.0 / 116.62 / 209.64 MHz |
| Logic elements | 4,743 | 4,986 | 5,269 (+11.1 %) |
| Combinational functions | 4,517 | 4,581 | 5,138 (+13.7 %) |
| Registers | 2,259 | 2,429 | 2,806 (+24.2 %) |
| Memory bits / DSP 9-bit | 0 / 0 | 272 / 0 | 0 / 0 |
| Total power (20 % toggle, vectorless, Low confidence) | 163.87 mW | 169.76 mW | 168.44 mW (+2.8 %) |
| Core dynamic / static / I/O | 34.96 / 118.87 / 10.04 mW | 40.83 / 118.89 / 10.04 mW | 39.51 / 118.89 / 10.04 mW |

The official Fmax is set by I/O paths (2 ns budgets plus 3.0–3.5 ns of clock-tree skew between the virtual pins and the registers) in every run; the internal PE MAC path
(`weight_out → psum_out`) is 103.0 MHz in Alpha2 vs 113.61 MHz (`act_out → psum_out`) in the baseline at the slow
100C corner — the same PE logic, so this is placement, not a deeper path. Power is vectorless, so it does not
see that Alpha2 keeps the PEs ~13× busier per cycle; static power (118.9 mW) dominates both designs.
