# Part3 design note — template-compatible core (2026-11-02)

> 2026-12-21: the default is now `psum_bw=32` (psum SRAM: 8 banks). This note describes the original 16-bit default;
> interface, timing, memory map and cycle counts are unchanged.

Goal: run the course `core_tb.v` template (2025 `ece284fa25-main/project/core_tb.v`) unchanged in
interface, with the testbench as the controller, reusing the verified Part2 blocks.

## 1. Hierarchy and names

```text
core            (Part2_RTL/rtl/core.v)       ports = template + 1 extra bit
  corelet       (Part2_RTL/rtl/corelet.v)    no SRAM; Part5 maps this
    course_l0, course_ws_array(64 x course_ws_pe), course_ofifo, course_sfu x2   (unchanged, verified)
  u_xmem: course_sram 32b x 2048  -> 1 x sram_32b_w2048 (HW7)
  u_pmem: course_sram (psum_bw*col)b x 2048 -> 4 x sram_32b_w2048 for psum_bw=16 (8 for psum_bw=32)
cmd_core / cmd_corelet  (Part2_RTL/rtl/cmd_*.v)  the previous command-bus design, renamed only
```

The template instantiates `core`, so the template-compatible modules take the names `core`/`corelet`.
The previous command-bus design keeps its logic byte-for-byte except module names (`cmd_core`,
`cmd_corelet`); its regressions (run_checks.py, Part3_TB/run.py) now point to those names. It remains the
candidate host interface for a board demo; turning it into a wrapper that drives this new `core` is a
next step (not done tonight; it needs a psum read-out path the template core does not expose).

## 2. Ports

`core #(bw=4, psum_bw=16, col=8, row=8, ACT_UNSIGNED=1)`:
`clk, reset, inst[33:0], D_xmem[bw*row-1:0], ofifo_valid, sfp_out[psum_bw*col-1:0]` exactly as the template,
plus **one extra control bit `inst_relu`** (think of it as inst[34]); the TB registers it like every other
inst bit. inst[33:0] is identical to the template: [33] acc, [32] CEN_pmem, [31] WEN_pmem, [30:20] A_pmem,
[19] CEN_xmem, [18] WEN_xmem, [17:7] A_xmem, [6] ofifo_rd, [5] ififo_wr, [4] ififo_rd, [3] l0_rd, [2] l0_wr,
[1] execute, [0] load. ififo_wr/ififo_rd are ignored (no IFIFO). l0_rd is accepted and ignored (the L0
read is implied by load/execute). The datapath is fixed at 8x8, 4-bit; `core` stops simulation if bw/row/col
differ; psum_bw may be 16 or 32 (lanes are truncated from the verified signed-32 array/OFIFO).

## 3. Memory map

| Memory | Address | Content |
| --- | --- | --- |
| xmem (L1, 32b) | 0..35 | activation nij = padded (6x6) row-major, `A_xmem` from 0 (template) |
| xmem | 1024..1031 | weights of the current kij, line t = output channel t (template `11'b10000000000`) |
| pmem (psum, 128b) | kij*36 + nij (0..323) | raw psum from OFIFO (stage 5) |
| pmem | 512 + onij (512..527) | accumulated psum, pre-ReLU (stage 6 store-back) |
| pmem | 768 + onij (768..783) | ReLU output (stage 7 store-back) |

A_xmem[10] (= inst[17]) selects the L0 target of an `l0_wr`: 1 = weight slot, 0 = activation register.

Bit order (all files, MSB first on the line): activation/weight word = row7 ... row0, row r = input channel r
in bits [4r+3:4r]; weights are signed 4-bit two's complement, activations unsigned 4-bit. Psum word = col7 ...
col0, col c = output channel c in bits [psum_bw*c +: psum_bw], signed two's complement.

## 4. Timing contract (TB drives inst at negedge, registers it at posedge P_n; core acts at P_n+1)

- **xmem/pmem** see inst directly: an instruction captured at P_n reads/writes at P_n+1 (HW7: read data is
  valid after that edge).
- **L0-side bits** (`l0_wr`, `load`, `execute`) pass one extra decode register inside corelet, so they act
  at P_n+2. This aligns `l0_wr` with the HW7 read latency: the TB issues `CEN_xmem=0, WEN_xmem=1, A, l0_wr=1`
  in ONE instruction and the L0 captures the read data one edge later. Relative order of L0 ops is kept.
- `load` = one west-to-east kernel shift per cycle, reading L0 weight slots 0..7 (counter); 8 loads fill the
  array. The k-th weight written (line k = output channel k) goes to slot 7-k, so after 8 shifts output
  channel k sits in array column k = psum lane k.
- `execute` starts one 8x8 pass when L0 holds an activation and the array is idle (otherwise ignored). The
  array is not pipelined across nij: about 17 cycles per vector; the result is pushed into the 2-entry OFIFO.
  `ofifo_valid` = OFIFO not empty. The TB therefore interleaves stages 3-4-5 per nij (it waits on
  ofifo_valid at a negedge, no fixed latency assumption).
- `ofifo_rd` pops at P_n+1; in the same instruction `CEN_pmem=0, WEN_pmem=0, A_pmem` writes the popped word.
  pmem write data = `ofifo_rd ? OFIFO front (truncated to psum_bw) : sfp_out`.
- **SFU** (`acc`): at P_n+1, `sfp <= f(sfp + pmem_Q)` per lane with psum_bw wrap, where pmem_Q is the word
  read by the *previous* instruction (HW7 latency) and `f` = ReLU if `inst_relu` else identity. This is
  exactly what the template's accumulation loop assumes (CEN read at j, acc from j=1, 9 adds). `reset`
  clears sfp (the template pulses reset between outputs); reset never touches SRAM contents.

## 5. Stages in core_tb.v

1. xmem <- activation file (template code). Per kij: reset, xmem[1024..] <- 8 weight lines (template code).
2. Kernel to L0: 8 x `{xmem read 1024+t, l0_wr}`; kernel to PEs: 8 x `{load, l0_rd}`; template intermission.
3/4/5. Per nij: `{xmem read nij, l0_wr}`; `{execute, l0_rd}`; wait ofifo_valid; `{ofifo_rd, pmem write kij*36+nij}`.
6. Template accumulation loop driven by `acc_address.txt` (144 lines `%11b`, onij-major, kij-minor, address =
   kij*36 + (oi+ki)*6 + (oj+kj)); store-back `{pmem write 512+onij}` with data = sfp_out.
7. Per onij: reset (clears sfp); `{pmem read 512+onij}`; `{acc, inst_relu}`; `{pmem write 768+onij}`.
8. Read-back of both stored regions through the SFU (reset; read; acc) proves the store-back happened.

Checks: expected final file = psum.txt (2026 names) or out.txt (2025 names) = ReLU output. If that file
contains a negative lane it is treated as a pre-ReLU expected file and compared at stage 6 instead.
`+check_intermediate` additionally checks every raw psum (psum_kij.txt, 324 lines, read back from pmem) and
every accumulated value (psum_acc.txt). An error counter counts every mismatch, X/Z (`!==`), short/missing
file and watchdog; the TB ends with `CORE_TB_PASS ...` or `CORE_TB_FAIL errors=N`.

Files (revised after the independent review): each role is resolved separately and exactly one accepted
name must exist, otherwise `CORE_TB_FAIL reason=ambiguous_...` / `missing_...` — a grader's dropped-in file is
never silently ignored. Activation: `input.txt` | `activation.txt` | `activation_tile0.txt` (36 lines);
weight: `weight.txt` (72 lines, kij-major, 8 per kij) | `weight_itile0_otile0_kij0..8.txt`; expected:
`psum.txt` | `out.txt`. Plus `acc_address.txt` (no header, read by the template loop). Data lines are read with
`$fgets`; lines starting with `#` and blank lines are skipped (any number of headers, CRLF accepted), a
non-binary line is a FILE_ERROR, and an expected file with extra data lines is an error. Data directory =
`` `DATA_DIR `` (default `../datafiles/`, i.e. run from `sim/` as the TAs did last year). The submission
folder ships the Part4 names (`input.txt`, `weight.txt`, `psum.txt`).

## 6. 16-bit psum is sufficient (proof)

Activations are U4 (0..15), weights S4 (hardware -8..7; exports -7..7). One raw psum (one kij) sums 8 input
channels: |p| <= 8 x 15 x 8 = 960. One output sums 9 kij: |o| <= 9 x 960 = 8640 < 2^15 - 1 = 32767, so
signed 16-bit never wraps; ReLU output <= 8640 also fits. Measured tonight by the generator (max |raw or
accumulated psum| per image): 225 / 302 / 200 for samples 0 / 1 / 2
([vector manifest](../../../Part4_Verification/vectors/course-template-best/manifest.json), `max_abs_psum`);
the generator refuses to write any value that does not fit psum_bw. The array and OFIFO stay signed
32-bit (verified); the 16-bit truncation at pmem write is therefore lossless for this layer. `psum_bw` is a
parameter of core/corelet/TB. Only psum_bw=16 is functionally verified; psum_bw=32 was compiled, elaborated
and simulated to time 0+ (8 psum banks, no PARAMETER_ERROR) with a scratch wrapper top on 2026-11-02, but no
256-bit vectors were run.
