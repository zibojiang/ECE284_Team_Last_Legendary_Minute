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

This regression addresses +alpha item 3 by checking complete tiled
convolutions on the scalable design from item 6. Run it from the project root.

```sh
python3 -B hardware/tb/run_scalable.py \
  --report docs/results/scalable_alpha_validation.json
```

The updated testbench follows the seven stages of `core_tb_template.v` through
the public ports of `scalable_core`. It runs a bias-free W4A4 convolution with
8 input channels, 24 output channels, a 4×4 feature map, and a 3×3 kernel with
stride 1 and padding 1. The first wave processes logical tiles 1 and 0 on
physical cores 0 and 1. The second wave reuses physical core 0 for logical
tile 2. Output channels are reconstructed by the returned tile tags.

The host testbench loads each core's XMEM, moves weights through L0 to the PEs,
and buffers the padded activations in L0. Execution commands are interleaved
across cores. The scoreboard checks all 36 padded positions per kernel tap
after OFIFO-to-PMEM writeback, then checks the SFU's nine-tap accumulator
writeback and its ReLU writeback for all 16 output pixels. Control checks
cover allocation backpressure, refusal to release live tiles, stale tile
commands after reuse, simultaneous array activity, and tagged PMEM reads.

The fixture generator reuses the project's scalar convolution and
course-template packing. Each case directory under `artifacts/sim/scalable/`
contains decimal `input.txt`, `weight.txt`, `psum_raw.txt`, and `psum.txt`,
plus the packed simulation fixtures. The checker reconstructs channel-major
`actual_psum_raw.txt` and `actual_psum.txt` from the RTL's tagged readbacks
and compares them byte for byte to the decimal golden files.

| Case | Input and weights | Tap lanes | Pre-ReLU lanes | Post-ReLU lanes | Mismatches |
| --- | --- | ---: | ---: | ---: | ---: |
| `random` | Seeded activation and distinct seeded weights per tile | 7,776 | 384 | 384 | 0 |
| `edge` | Channel-specific impulses with mixed, extreme, and negative weights | 7,776 | 384 | 384 | 0 |
| `trained_plus_synthetic` | Saved Part 4 VGG16 `features.27` input and first eight trained output channels, followed by two synthetic weight tiles | 7,776 | 384 | 384 | 0 |
| **Total** | | **23,328** | **1,152** | **1,152** | **0** |

On Icarus Verilog 13.0, the wrapper compiled for 1, 2, 3, and 4 cores. The
two-core simulation passed all three cases with 1,500 tagged PMEM responses
per case. Both arrays were in flight concurrently for all nine taps in the
first wave. The trained tile's 128 pre-ReLU and 128 post-ReLU values also
matched the original Part 4 export byte for byte. That case replays the
saved export. The verification scope is the two-core RTL simulation and the
1–4 core compile matrix.

An injected ReLU golden mismatch caused the testbench to exit with status 1
and identify the tile, address, and lane. An injected duplicate tag/pixel
response was rejected during reconstruction. The original single-core
`core_tb.v` simulator regression also passed 7 cases and 20,832 lane checks
with zero mismatches.

### Original Part 4 golden on two cores

Run the saved VGG16 `features.27` export through the scalable wrapper:

```sh
python3 -B hardware/tb/run_scalable.py --part4-golden \
  --report docs/results/scalable_part4_golden_validation.json
```

Both cores receive the original eight input channels. Physical core 0
computes output channels 4–7 (tag `0x42`), and physical core 1 computes
channels 0–3 (tag `0x21`). Each core uses four PE columns for the trained
weights and zeroes the other four columns. The TB checks the padded lanes as
part of its normal PMEM comparisons. The output reconstruction places only
the four trained lanes from each tag into the original channel order.

The two arrays overlapped for all nine taps. The reconstructed 128 pre-ReLU
and 128 post-ReLU values each matched the original Part 4 golden files byte
for byte. The [simulation report](../results/scalable_part4_golden_validation.json)
records the source hashes and comparisons. The readbacks and simulation log
are under `artifacts/sim/scalable_part4_golden/`.

## Verification files

- [Multi-core testbench](../../hardware/tb/scalable_core_tb.v)
- [Tiled stimulus generation and output reconstruction](../../hardware/tb/scalable_vectors.py)
- [Regression runner](../../hardware/tb/run_scalable.py)
- [Machine-readable results](../results/scalable_alpha_validation.json)

## Limitations and next steps

This alpha implementation is a correct architectural scalability proof, not a
complete SoC interconnect. A production design could add a command FIFO per
core, DMA-based broadcast/multicast for shared activations, a reordered output
queue, and a layer-descriptor sequencer. Quartus synthesis and place-and-route
of the multi-core wrapper have not been run, so resource, frequency, power, and
physical scaling are not claimed here.
