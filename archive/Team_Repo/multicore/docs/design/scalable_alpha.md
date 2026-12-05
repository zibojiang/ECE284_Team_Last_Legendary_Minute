# Part 1 Step 6 +alpha: scalable multi-core tiled-layer design

## Scope

This extension implements the suggested **scalable design: multi-core for tiled
layer processing**. It is deliberately additive: the original `core.v`,
`corelet.v`, 8×8 systolic array, FIFOs, SFU, scratchpads, course testbench, and
`command_core*` supplement are unchanged.

Repository inspection confirmed that the course-template path is:

```text
core.v -> corelet.v -> mac_array.v -> mac_tile.v -> mac.v
```

`command_core.v` and `command_corelet.v` are supplemental protocol regressions;
they are not the primary Part 1 integration. Therefore `scalable_core.v`
instantiates the real `core` module directly.

Part 2 differential input processing is outside this extension.

## Architecture

`scalable_core` instantiates `NUM_CORES` independent copies of the existing
core. Each copy retains its own XMEM, PMEM, L0, OFIFO, SFU, and 8×8 array.
Output-channel tiles can therefore keep different weights resident and execute
at the same time without scratchpad conflicts.

```text
 tile allocate ----> round-robin free-core allocator
                            |
 tagged command ---> tile-ID lookup/router
                            |
                +-----------+-----------+
                |                       |
             core 0                  core 1       ... core N-1
          XMEM/8x8/PMEM            XMEM/8x8/PMEM
                |                       |
                +-----------+-----------+
                            |
                 tagged PMEM response merge
```

The host uses three operations:

1. Allocate a logical `tile_id`. The round-robin allocator assigns one free
   physical core and rejects duplicate IDs or allocation when all cores are in
   use.
2. Send the existing 34-bit Part 1 cycle control plus sidebands, tagged with
   that `tile_id`. The wrapper looks up the owner and drives only that core;
   every other core receives the legal idle instruction. Commands for different
   tiles may be interleaved while their arrays continue independently.
3. Release the tile after its work is drained. Release is backpressured while
   the selected core has array work, L0 data, an OFIFO result, or a pending PMEM
   response, preventing reassignment of live state.

PMEM reads use a one-stage response tag pipeline. The shared output carries
`pmem_rsp_valid`, `pmem_rsp_tile_id`, and the complete eight-lane psum vector.
This is the output reconstruction/merge point: software or a higher-level layer
controller places the vector according to its logical tile ID rather than the
physical core number.

## Parameterization and compatibility

- `NUM_CORES` controls the number of complete cores. The regression compiles
  1, 2, 3, and 4 cores, including non-power-of-two sizing.
- `TILE_ID_W` controls the logical tile namespace.
- `bw`, `psum_bw`, `row`, `col`, and `FIFO_DEPTH` pass through to every original
  core instance.
- `NUM_CORES=1` provides the same datapath resources as the existing single
  core through the tagged scheduling interface. The original single-core top
  remains available without any interface or source change.
- Each core has private behavioral SRAM in simulation. For FPGA mapping, the
  same hierarchy boundary rule as Part 1 applies: behavioral SRAM wrappers are
  simulation models and need target memory macros or inferred memories.

## Tile mapping

For an output-channel tiled convolution with eight output channels per core,
logical output tile `t` contains channels `8t` through `8t+7`. At most
`NUM_CORES` tiles are resident at once. When a tile completes, its tagged PMEM
vectors are written to the corresponding output-channel slice and the core is
released for the next tile.

For `T_o` output tiles, the controller processes them in waves:

```text
number of waves = ceil(T_o / NUM_CORES)
```

If computation dominates loading and all tiles have equal work, the ideal array
throughput speedup is bounded by:

```text
speedup <= min(NUM_CORES, T_o)
```

The current wrapper accepts one tagged control command per cycle, so shared
command bandwidth and memory loading reduce achievable speedup for short tiles.
The testbench demonstrates concurrent in-flight arrays and correct merged
results; it does not claim an FPGA frequency, power number, or measured
end-to-end application speedup.

## Verification

Run the scalable regression from the repository root:

```sh
python3 hardware/tb/run_scalable.py \
  --report docs/results/scalable_alpha_validation.json
```

The test uses only public wrapper interfaces. Two tiles are allocated to two
cores. Every output column of tile A receives eight `+1` weights and activation
`2`, giving `8 * 1 * 2 = 16`. Tile B receives eight `-1` weights and activation
`3`, giving `8 * (-1) * 3 = -24`. Weight-load and execute commands are
interleaved so both arrays contain independent in-flight work. Results are
stored in each private PMEM, then read on consecutive cycles through the shared
tagged response channel.

Observed scalable result on Icarus Verilog 13.0:

```text
PASS compile_1_cores
PASS compile_2_cores
PASS compile_3_cores
PASS compile_4_cores
PASS compile_functional
PASS simulate_functional
PASS scalable_core_tb: cores=2 tiles=2 commands=76 checks=280 A=16 B=-24 tagged_merge=2
```

The functional checks cover round-robin allocation, duplicate/full
backpressure, refusal to release buffered work, independent XMEM contents,
interleaved weight loading, concurrent execution, two OFIFO-to-PMEM stores,
back-to-back tagged output merge, safe release, and core reuse. No control error
or data mismatch occurred.

The unchanged single-core regression was also rerun. All module simulations and
all seven full course cases passed:

```text
PASS: course core_tb cases=7 checked_lanes=20832 mismatches=0 cycles=24010
```

The legacy runner subsequently returned status 1 only because this GitHub
snapshot does not contain `references/ece284fa25/project/core_tb.v`, which it
tries to hash after completing simulation. This is a missing provenance file,
not an RTL or numerical failure; the generated-vector, array, buffer/SFU,
command-core, and primary core simulations had already passed.

## Files added

- `hardware/rtl/scalable_core.v`: allocator, tile router, replicated cores,
  release safety, status masks, and tagged PMEM response merge.
- `hardware/filelists/scalable_core.f`: standalone compilation list.
- `hardware/tb/scalable_core_tb.v`: self-checking two-core tiled-layer test.
- `hardware/tb/run_scalable.py`: reproducible compile matrix and simulation
  runner with JSON output.
- `docs/results/scalable_alpha_validation.json`: machine-readable test record.
- `docs/design/scalable_alpha.md`: this report section.

## Limitations and next steps

This alpha implementation is a correct architectural scalability proof, not a
complete SoC interconnect. A production design could add a command FIFO per
core, DMA-based broadcast/multicast for shared activations, a reordered output
queue, and a layer-descriptor sequencer. Quartus synthesis and place-and-route
of the multi-core wrapper have not been run, so resource, frequency, power, and
physical scaling are not claimed here.
