`timescale 1ns/1ps
`default_nettype none

// Parameterized multi-core wrapper for output-tile parallelism.
//
// The existing course-template core is intentionally unchanged.  A host first
// allocates a tile_id to one free core, then sends the original core cycle
// controls tagged with that tile_id.  Independent XMEM/PMEM instances inside
// each core keep tile state private.  PMEM read responses are merged onto one
// tagged response channel, so results may be reconstructed in layer tile order
// regardless of physical core assignment.
//
// One command is accepted per cycle.  Commands for different resident tiles
// can be interleaved while their systolic arrays continue running in parallel.
// A tile can be released only after its array, L0, OFIFO, and read-response
// pipeline are empty.  Allocation pulses reset the selected datapath, but the
// behavioral scratchpads retain their contents exactly as in core.v.
module scalable_core #(
    parameter bw = 4,
    parameter psum_bw = 32,
    parameter row = 8,
    parameter col = 8,
    parameter FIFO_DEPTH = 64,
    parameter NUM_CORES = 2,
    parameter TILE_ID_W = 8,
    parameter CORE_ID_W = (NUM_CORES < 2) ? 1 : $clog2(NUM_CORES)
) (
    input  wire                         clk,
    input  wire                         reset,

    input  wire                         tile_alloc_valid,
    output wire                         tile_alloc_ready,
    input  wire [TILE_ID_W-1:0]         tile_alloc_id,
    output wire [CORE_ID_W-1:0]         tile_alloc_core,

    input  wire                         tile_release_valid,
    output wire                         tile_release_ready,
    input  wire [TILE_ID_W-1:0]         tile_release_id,

    input  wire                         tile_cmd_valid,
    output wire                         tile_cmd_ready,
    input  wire [TILE_ID_W-1:0]         tile_cmd_id,
    input  wire [33:0]                  tile_cmd_inst,
    input  wire [bw*row-1:0]            tile_cmd_d_xmem,
    input  wire                         tile_cmd_acc_clear,
    input  wire                         tile_cmd_sfu_relu,
    input  wire [1:0]                   tile_cmd_pmem_write_sel,
    output wire [CORE_ID_W-1:0]         tile_cmd_core,

    output wire                         tile_status_valid,
    output reg                          tile_status_ofifo_valid,
    output reg  [psum_bw*col-1:0]       tile_status_sfp_out,
    output reg                          tile_status_array_busy,
    output reg                          tile_status_l0_ready,
    output reg                          tile_status_l0_full,
    output reg                          tile_status_error,

    output wire                         pmem_rsp_valid,
    output wire [TILE_ID_W-1:0]         pmem_rsp_tile_id,
    output reg  [psum_bw*col-1:0]       pmem_rsp_data,

    output wire [NUM_CORES-1:0]         allocated_mask,
    output wire [NUM_CORES-1:0]         array_busy_mask,
    output wire [NUM_CORES-1:0]         ofifo_valid_mask,
    output wire [NUM_CORES-1:0]         error_mask
);
    localparam PMEM_WIDTH = psum_bw * col;
    localparam [33:0] IDLE_INST =
        (34'd1 << 32) | (34'd1 << 31) |
        (34'd1 << 19) | (34'd1 << 18);

    reg [NUM_CORES-1:0] owner_valid;
    reg [NUM_CORES*TILE_ID_W-1:0] owner_tile_bus;
    reg [CORE_ID_W-1:0] round_robin_q;

    reg alloc_found;
    reg duplicate_alloc;
    reg [CORE_ID_W-1:0] alloc_index;
    reg cmd_owner_found;
    reg [CORE_ID_W-1:0] cmd_owner_index;
    reg release_owner_found;
    reg [CORE_ID_W-1:0] release_owner_index;
    integer scan;
    integer candidate;

    wire alloc_fire;
    wire cmd_fire;
    wire release_fire;
    wire pmem_read_fire;

    reg read_pending_q;
    reg [TILE_ID_W-1:0] read_tile_q;
    reg [CORE_ID_W-1:0] read_core_q;

    reg [NUM_CORES*34-1:0] core_inst_bus;
    reg [NUM_CORES*bw*row-1:0] core_d_xmem_bus;
    reg [NUM_CORES-1:0] core_acc_clear_bus;
    reg [NUM_CORES-1:0] core_sfu_relu_bus;
    reg [NUM_CORES*2-1:0] core_pmem_sel_bus;
    reg [NUM_CORES-1:0] core_reset_bus;

    wire [NUM_CORES-1:0] core_ofifo_valid_bus;
    wire [NUM_CORES*PMEM_WIDTH-1:0] core_sfp_bus;
    wire [NUM_CORES*PMEM_WIDTH-1:0] core_pmem_bus;
    wire [NUM_CORES-1:0] core_array_busy_bus;
    wire [NUM_CORES-1:0] core_l0_ready_bus;
    wire [NUM_CORES-1:0] core_l0_full_bus;
    wire [NUM_CORES-1:0] core_error_bus;

    always @* begin
        alloc_found = 1'b0;
        duplicate_alloc = 1'b0;
        alloc_index = {CORE_ID_W{1'b0}};
        for (scan = 0; scan < NUM_CORES; scan = scan + 1) begin
            if (owner_valid[scan] &&
                owner_tile_bus[scan*TILE_ID_W +: TILE_ID_W] == tile_alloc_id)
                duplicate_alloc = 1'b1;
        end
        for (scan = 0; scan < NUM_CORES; scan = scan + 1) begin
            candidate = round_robin_q + scan;
            if (candidate >= NUM_CORES)
                candidate = candidate - NUM_CORES;
            if (!alloc_found && !owner_valid[candidate]) begin
                alloc_found = 1'b1;
                alloc_index = candidate[CORE_ID_W-1:0];
            end
        end

        cmd_owner_found = 1'b0;
        cmd_owner_index = {CORE_ID_W{1'b0}};
        release_owner_found = 1'b0;
        release_owner_index = {CORE_ID_W{1'b0}};
        for (scan = 0; scan < NUM_CORES; scan = scan + 1) begin
            if (owner_valid[scan] &&
                owner_tile_bus[scan*TILE_ID_W +: TILE_ID_W] == tile_cmd_id) begin
                cmd_owner_found = 1'b1;
                cmd_owner_index = scan[CORE_ID_W-1:0];
            end
            if (owner_valid[scan] &&
                owner_tile_bus[scan*TILE_ID_W +: TILE_ID_W] ==
                tile_release_id) begin
                release_owner_found = 1'b1;
                release_owner_index = scan[CORE_ID_W-1:0];
            end
        end
    end

    assign tile_alloc_ready = !reset && alloc_found && !duplicate_alloc;
    assign tile_alloc_core = alloc_index;
    assign tile_cmd_ready = !reset && cmd_owner_found &&
                            !(tile_release_valid && release_owner_found &&
                              release_owner_index == cmd_owner_index);
    assign tile_cmd_core = cmd_owner_index;
    assign tile_status_valid = !reset && cmd_owner_found;

    assign tile_release_ready = !reset && release_owner_found &&
        !core_array_busy_bus[release_owner_index] &&
        !core_ofifo_valid_bus[release_owner_index] &&
        !core_l0_ready_bus[release_owner_index] &&
        !(read_pending_q && read_core_q == release_owner_index) &&
        !(tile_cmd_valid && cmd_owner_found &&
          cmd_owner_index == release_owner_index);

    assign alloc_fire = tile_alloc_valid && tile_alloc_ready;
    assign cmd_fire = tile_cmd_valid && tile_cmd_ready;
    assign release_fire = tile_release_valid && tile_release_ready;
    assign pmem_read_fire = cmd_fire && !tile_cmd_inst[32] &&
                            tile_cmd_inst[31] && !(|tile_cmd_inst[5:4]);

    assign pmem_rsp_valid = read_pending_q;
    assign pmem_rsp_tile_id = read_tile_q;
    assign allocated_mask = owner_valid;
    assign array_busy_mask = core_array_busy_bus;
    assign ofifo_valid_mask = core_ofifo_valid_bus;
    assign error_mask = core_error_bus;

    always @* begin
        core_inst_bus = {NUM_CORES{IDLE_INST}};
        core_d_xmem_bus = {(NUM_CORES*bw*row){1'b0}};
        core_acc_clear_bus = {NUM_CORES{1'b0}};
        core_sfu_relu_bus = {NUM_CORES{1'b0}};
        core_pmem_sel_bus = {(NUM_CORES*2){1'b0}};
        core_reset_bus = {NUM_CORES{reset}};

        if (cmd_fire) begin
            core_inst_bus[cmd_owner_index*34 +: 34] = tile_cmd_inst;
            core_d_xmem_bus[cmd_owner_index*bw*row +: bw*row] =
                tile_cmd_d_xmem;
            core_acc_clear_bus[cmd_owner_index] = tile_cmd_acc_clear;
            core_sfu_relu_bus[cmd_owner_index] = tile_cmd_sfu_relu;
            core_pmem_sel_bus[cmd_owner_index*2 +: 2] =
                tile_cmd_pmem_write_sel;
        end
        if (alloc_fire)
            core_reset_bus[alloc_index] = 1'b1;
        if (release_fire)
            core_reset_bus[release_owner_index] = 1'b1;
    end

    always @* begin
        tile_status_ofifo_valid = 1'b0;
        tile_status_sfp_out = {PMEM_WIDTH{1'b0}};
        tile_status_array_busy = 1'b0;
        tile_status_l0_ready = 1'b0;
        tile_status_l0_full = 1'b0;
        tile_status_error = 1'b0;
        if (cmd_owner_found) begin
            tile_status_ofifo_valid = core_ofifo_valid_bus[cmd_owner_index];
            tile_status_sfp_out =
                core_sfp_bus[cmd_owner_index*PMEM_WIDTH +: PMEM_WIDTH];
            tile_status_array_busy = core_array_busy_bus[cmd_owner_index];
            tile_status_l0_ready = core_l0_ready_bus[cmd_owner_index];
            tile_status_l0_full = core_l0_full_bus[cmd_owner_index];
            tile_status_error = core_error_bus[cmd_owner_index];
        end
    end

    always @* begin
        pmem_rsp_data = {PMEM_WIDTH{1'b0}};
        if (read_pending_q)
            pmem_rsp_data =
                core_pmem_bus[read_core_q*PMEM_WIDTH +: PMEM_WIDTH];
    end

    always @(posedge clk) begin
        if (reset) begin
            owner_valid <= {NUM_CORES{1'b0}};
            owner_tile_bus <= {(NUM_CORES*TILE_ID_W){1'b0}};
            round_robin_q <= {CORE_ID_W{1'b0}};
            read_pending_q <= 1'b0;
            read_tile_q <= {TILE_ID_W{1'b0}};
            read_core_q <= {CORE_ID_W{1'b0}};
        end else begin
            read_pending_q <= pmem_read_fire;
            if (pmem_read_fire) begin
                read_tile_q <= tile_cmd_id;
                read_core_q <= cmd_owner_index;
            end

            if (release_fire)
                owner_valid[release_owner_index] <= 1'b0;

            if (alloc_fire) begin
                owner_valid[alloc_index] <= 1'b1;
                owner_tile_bus[alloc_index*TILE_ID_W +: TILE_ID_W] <=
                    tile_alloc_id;
                if (alloc_index == NUM_CORES - 1)
                    round_robin_q <= {CORE_ID_W{1'b0}};
                else
                    round_robin_q <= alloc_index + 1'b1;
            end
        end
    end

    genvar core_index;
    generate
        for (core_index = 0; core_index < NUM_CORES;
             core_index = core_index + 1) begin : g_core
            core #(
                .bw(bw), .psum_bw(psum_bw), .row(row), .col(col),
                .FIFO_DEPTH(FIFO_DEPTH)
            ) tile_core (
                .clk(clk),
                .reset(core_reset_bus[core_index]),
                .inst(core_inst_bus[core_index*34 +: 34]),
                .D_xmem(core_d_xmem_bus[core_index*bw*row +: bw*row]),
                .acc_clear(core_acc_clear_bus[core_index]),
                .sfu_relu(core_sfu_relu_bus[core_index]),
                .pmem_write_sel(core_pmem_sel_bus[core_index*2 +: 2]),
                .ofifo_valid(core_ofifo_valid_bus[core_index]),
                .sfp_out(core_sfp_bus[core_index*PMEM_WIDTH +: PMEM_WIDTH]),
                .pmem_out(core_pmem_bus[core_index*PMEM_WIDTH +: PMEM_WIDTH]),
                .array_busy(core_array_busy_bus[core_index]),
                .l0_ready(core_l0_ready_bus[core_index]),
                .l0_full(core_l0_full_bus[core_index]),
                .error(core_error_bus[core_index])
            );
        end
    endgenerate

    // synthesis translate_off
    initial begin
        if (NUM_CORES < 1 || TILE_ID_W < 1 || CORE_ID_W < 1 ||
            (1 << CORE_ID_W) < NUM_CORES) begin
            $display("ERROR: scalable_core parameters must be positive");
            $finish;
        end
    end
    // synthesis translate_on
endmodule

`default_nettype wire
