# Part2 — Complete RTL core

## 2026-11-02: template-compatible `core` / `corelet` (current course interface)

`core.v` / `corelet.v` now implement the course `core_tb.v` instruction bus
(`clk, reset, inst[33:0], D_xmem, ofifo_valid, sfp_out`, plus one documented extra
bit `inst_relu`). The testbench is the controller. They reuse the verified
`course_l0`, `course_ws_array` (64 PEs), `course_ofifo`, `course_sfu` and the HW7
SRAM adapter unchanged (only `course_sram`'s parameter-error branch now uses
`$display`+`$finish` instead of SystemVerilog `$fatal`). xmem = one HW7 bank;
pmem = `psum_bw*col` = 128 bits = four HW7 banks (psum_bw=16, lossless for this
layer; signed-32 array/OFIFO lanes are truncated at the pmem write). Plain
Verilog-2001; `corelet` contains no SRAM ([corelet.f](filelists/corelet.f)),
`core` adds them ([core.f](filelists/core.f)). Interface, timing and memory map:
[PART3_DESIGN.md](../docs/overnight/2026-11-02/PART3_DESIGN.md). Verified with
the template TB, see [Part3](../Part3_TB/README.md) / [Part4](../Part4_Verification/README.md).

The previous command-bus design below is kept, **renamed only** (`core` →
`cmd_core`, `corelet` → `cmd_corelet`, filelists `cmd_core.f` / `cmd_corelet.f`);
its regressions (`run_checks.py`, `Part3_TB/run.py`) use the new names.
`run_checks.py` additionally compiles the template `core` and the SRAM-free
template `corelet` with xvlog **without** `--sv` and elaborates each alone.

The sections below describe the command-bus design (`cmd_core`).

**Implementation and functional verification: PASS (2026-10-31 local time).**
XSim2018.3 compiled and elaborated the full core and isolated corelet without
reported warnings. SRAM263 checks, core1353 checks/31 vectors, signed/unsigned
PE3584 + core768 + SFU24 scalar checks passed. Current Part1's three real images
passed both schedules:768 raw +768 ReLU values, zero mismatches. Four intentional
failure probes were rejected;29 supporting Python tests also passed.

[Actual passing report](results/run-20261101T010213Z-0a8af2/summary.json) ·
[Supporting tests](results/support-tests-20261101.txt).
The first restricted run failed while compiling XSim-generated C; the subsequent
normal-host run of the same RTL passed. Both reports are retained.

This implementation follows Part2 in the user-supplied `ECE 284 Final Project要求.docx`
at the team repository root (SHA256 `059e8b8c7c242b6ed2c2210ba67b7d3ad6e51e7ae7a01f0afc498f623b8d6e05`).
The exact Part2 text and source hashes are saved with each verification run.
The requirements are the complete MAC-array/scratchpad/L0/OFIFO/SFU hierarchy,
without IFIFO, and successful compilation after all connections are made.

## Design

```text
core.v
  corelet.v
    course_l0.v            eight weight vectors and one activation vector
    course_ws_array.v      8 x 8 array of course_ws_pe.v (64 PEs)
    course_ofifo.v         two complete 256-bit output vectors
    course_sfu.v           eight-lane accumulation or ReLU
    command controller    sequencing, readiness and error handling
  u_l1: course_sram        one HW7 2048-word x 32-bit SRAM
  u_psum: course_sram      eight HW7 2048-word x 32-bit SRAM banks
```

`corelet` contains no scratchpad SRAM instances. [corelet.f](filelists/corelet.f)
lists its six-module closure, separately compiled and elaborated without SRAM
sources. [core.f](filelists/core.f) includes the complete core. Both filelists
use paths relative to the team repository root.

There is **no IFIFO**. Weights enter west-to-east through L0; activations move
east and partial sums move south. One EXEC produces eight output channels for
one spatial position and one kernel offset. For a 3x3 kernel, the host sequences
nine offsets; SFU accumulates their contributions before final ReLU.

## Numeric and memory contract

- Instantiate `ACT_UNSIGNED=1` for current Part1: U4 activation [0,15], S4 weight
  (hardware [-8,7]; exported QAT weights [-7,7]). Default0 retains signed mode.
- A 32-bit activation/weight word carries eight 4-bit lanes; lane0 is bits[3:0].
  L0 slot0 carries output channel7 and slot7 carries channel0, accounting for
  the eight west-to-east weight shifts.
- A psum word is 256 bits: eight signed32 lanes. Bank0/lane0 is bits[31:0].
  Addition keeps the existing signed32 wrapping contract. Current Part1 integer
  bounds fit signed32. No bias, scaling, requantization or saturation is added.
- All core/corelet addresses, including SFU source/destination, are **11-bit
  word addresses, 0..2047**. L1 holds 8 KiB; psum holds 64 KiB. The host chooses
  the address layout; address1024 must not alias address0. The full-layer
  regression retains its existing low-address layout, while dedicated
  integration tests exercise high addresses on every transfer path.

## HW7 source and read/write behavior

[sram_32b_w2048.v](rtl/sram_32b_w2048.v) is a byte-identical local copy of the
supplied `ece284fa25-main/hardware/wk7/hw1/verilog/sram_32b_w2048.v`, retaining
its original attribution/notice. SHA256:
`fb969e80d9706b63d518501d04ade58ef3e4aa59771eafe1b6f6205e00aa4669`.
This is the **2025 HW7 reference**, not a newly confirmed 2026 release.

The [bank adapter](rtl/course_sram.v) maps `CEN=~en`, `WEN=~we`.
An enabled read captures its address at the rising edge; Q is the combinational
contents of that remembered address. Writing the last-read address can change
Q on the write edge. Unlike the retired read-data-register model, Q is not
guaranteed to hold during such a write. No extra read latency is added.
The controller uses READ then RESP/CAPTURE phases and saves SFU operands before
writeback. Disabled accesses update neither memory nor read address. SRAM has
no reset; initialize every word before reading it.

The adapter supports positive multiples of 32 bits and address widths 1..11;
unsupported parameters terminate simulation. Core uses 32/256 bits and 11-bit
addresses, hence one/eight actual HW7 banks.

## Public command interface

A transaction is accepted at a rising edge with `cmd_valid && cmd_ready`.
The caller waits while ready is low. Command fields are latched at acceptance.
Each accepted command finishes with a one-cycle `done`; reads also pulse
`rd_valid`. The local commands are:

- 1: write low 32 `cmd_data` bits into L1[`cmd_addr`].
- 2: read L1, zero-extended into `rd_data`.
- 3: load L1[`cmd_addr`] into L0 weight `cmd_slot`.
- 4: shift all eight L0 weight words into PE registers, west-to-east.
- 5: load one activation vector from L1 into L0.
- 6: execute, consume the activation and push a result into OFIFO.
- 7: pop OFIFO into psum[`cmd_addr`].
- 8: add psum[`cmd_addr`] into psum[`cmd_aux_addr`], writing the latter.
- 9: apply ReLU in place to psum[`cmd_addr`].
- 10: read a complete psum word into `rd_data`.
- 11: write all 256 `cmd_data` bits into psum[`cmd_addr`].

Active-high synchronous `rst` clears controller/L0/PE/FIFO state and errors,
aborts the current command and blocks SRAM side effects while asserted; stored
SRAM data survives. The first error is sticky until reset: 1 invalid command,
2 missing weight/activation or empty FIFO, 3 full FIFO. A rejected command
finishes without the forbidden transfer; valid commands can still execute
while the first error remains reported.

## Reproduce verification

Use Python with NumPy and an existing Vivado/XSim installation. No model
training or inference is run. Process handling is reused from
`Part3_TB/sim_tools.py`; independent integer/output validators are reused from
Part4. The team repository and current Part1 saved captures are dependencies.

```powershell
Set-Location 'F:\projects\zynq_research\ECE284_Team_Last_Legendary_Minute'
& 'F:\Anaconda\python.exe' -B Part2_RTL/run_checks.py --vivado-bin 'F:\Vivado\Vivado\2018.3\bin'
```

Each run uses a fresh `work/run-*`. Raw logs, packed inputs, checked outputs,
requirements and source snapshots are retained under `results/run-*`;
rebuildable simulator databases stay in `work/`. There is no `evidence` folder.
[Latest status](results/latest.json) points to the actual report; failures are
retained instead of being overwritten.

Checks cover complete-core and isolated corelet compilation/elaboration;
SRAM boundaries 0/255/256/1023/1024/2047 and bank order; command-field latching;
high-address weight/activation/OFIFO/SFU transfers; nine-offset accumulation
followed by ReLU; FIFO full/empty/order and reset abort. The existing independent
signed/unsigned PE/core/SFU regression is also run.

Current Part1 checkpoint `cff2ffd7...`, validation positions 0/1/2, is checked
in both baseline and padding-skip schedules. Each original capture/hash and
saved true prehook error is checked; an independent integer convolution must
match every raw/ReLU value before packed-hex conversion. Negative probes check
bad expected values and unknown outputs. Native exit0 alone is not sufficient:
completion markers, exact output counts and independent comparisons must pass.

## Version boundary

The supplied 2025 `project/core_tb.v` is now served by the template `core`
(2026-11-02, section above); the command-bus testbenches below do not use it.

The address-expanded corelet is a **new implementation version**. Earlier
FPGA resource/timing/power numbers for `reset0-20261014-a69562d2` remain results
for that frozen source only. This Part2 work runs no Quartus and makes no new
FPGA implementation claim.

Before-edit sources are backed up outside the team repository at
`F:\projects\zynq_research\ECE 284\Final Project\archives\part2-before-hw7-20261101T004514Z`.
Part1 model/weights and the supplied reference originals are unchanged.
