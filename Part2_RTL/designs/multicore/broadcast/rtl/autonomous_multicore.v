`timescale 1ns/1ps
`default_nettype none

// One shared host-transaction port and one autonomous tile sequencer per core.
// Drop-in replacement for ../../autonomous/rtl/autonomous_multicore.v: same
// module name, ports and behaviour for host opcodes 0..4. Compile exactly one
// of the two files. Two things differ.
//
//   1. Opcode 5, WRITE_ALL, stores one activation word (XMEM[0:35]) in the same
//      clock into every core that is allocated and still waiting for START.
//      Tiles that split one convolution layer by output channel share their
//      input, so the host sends each of the 36 words once per group of tiles
//      instead of once per tile. host_tile is ignored. Weight words differ per
//      tile and still use WRITE. The transaction waits while a just-allocated
//      core is inside its reset pulse, so an owned idle core can never miss a
//      word silently; running and completed cores are never written.
//   2. Every opcode has its own accept term. The core controls are overridden
//      by the WRITE, WRITE_ALL and READ terms only, and none of those reads
//      array or FIFO status. The archived wrapper derived all overrides from
//      one host_ready net, so RELEASE's array_busy term structurally reached
//      the READ override of inst[32:31] and, through the unchanged corelet,
//      array_busy again: a loop that could never be active but that multi-core
//      synthesis reported as LUTLP-1.
//
// Host opcodes: 0 allocate tag, 1 write XMEM, 2 start a complete fixed-size
// convolution tile, 3 read final PMEM, 4 release the drained completed tile,
// 5 write one activation word to all allocated cores that have not started.
// Loading other cores can overlap local computation. Every weight write and
// final output read still traverses this one port word by word; no DMA.
//
// Memory port ownership is exclusive: an active local sequencer prevents host
// reads/writes to its core. Internal SFU reads never produce host responses.
// Public reads use the unchanged registered-address SRAM and a one-edge tag
// pipeline. Response data is the corresponding SRAM Q, not a stale same-edge
// sampled copy. The interface has no response backpressure; the host must accept
// every valid response, as in the original scalable_core protocol.
//
// Registered core-reset pulses avoid release-ready/reset combinational feedback.
// A core cannot be allocated or commanded while its reset pulse is active.
module autonomous_multicore #(
    parameter NUM_CORES = 1,
    parameter CORE_ID_W = (NUM_CORES < 2) ? 1 : $clog2(NUM_CORES)
) (
    input  wire clk,
    input  wire reset,
    input  wire host_valid,
    output reg  host_ready,
    input  wire [2:0] host_op,
    input  wire [7:0] host_tile,
    input  wire [10:0] host_addr,
    input  wire [31:0] host_data,
    output reg  rsp_valid,
    output reg  [7:0] rsp_tile,
    output reg  [10:0] rsp_addr,
    output reg  [255:0] rsp_data,
    output wire [NUM_CORES-1:0] allocated_mask,
    output wire [NUM_CORES-1:0] busy_mask,
    output wire [NUM_CORES-1:0] done_mask,
    output wire [NUM_CORES-1:0] error_mask,
    output wire [NUM_CORES-1:0] array_busy_mask,
    output wire [NUM_CORES-1:0] dbg_raw_valid,
    output wire [NUM_CORES*4-1:0] dbg_raw_pixel,
    output wire [NUM_CORES*256-1:0] dbg_raw_data,
    output wire [NUM_CORES*8-1:0] dbg_raw_tile,
    output wire [NUM_CORES-1:0] dbg_local_cmd_valid,
    output wire [NUM_CORES-1:0] dbg_execute,
    output wire [NUM_CORES*4-1:0] dbg_phase
);
    localparam [2:0] OP_ALLOC=0, OP_WRITE=1, OP_START=2, OP_READ=3, OP_RELEASE=4,
                     OP_WRITE_ALL=5;
    reg [NUM_CORES-1:0] owner_valid;
    reg [NUM_CORES*8-1:0] owner_tiles;
    reg [NUM_CORES-1:0] core_reset_q;
    reg [CORE_ID_W-1:0] round_robin_q;
    reg [CORE_ID_W-1:0] response_core_q;
    reg owner_found, free_found;
    reg [CORE_ID_W-1:0] owner_index, free_index;
    integer scan, candidate, target;

    wire [NUM_CORES-1:0] seq_busy, seq_done, seq_error;
    wire [NUM_CORES-1:0] core_error, l0_ready, l0_full, ofifo_valid;
    wire [NUM_CORES*256-1:0] pmem_bus;
    wire [NUM_CORES*34-1:0] local_inst;
    wire [NUM_CORES-1:0] local_clear, local_relu;
    wire [NUM_CORES*2-1:0] local_select;
    reg [NUM_CORES*34-1:0] core_inst;
    reg [NUM_CORES*32-1:0] core_data;
    reg [NUM_CORES-1:0] start_bus;

    assign allocated_mask = owner_valid;
    assign busy_mask = seq_busy & owner_valid & {NUM_CORES{!reset}};
    assign done_mask = seq_done & owner_valid & ~core_reset_q & {NUM_CORES{!reset}};
    assign error_mask = core_error | seq_error;
    assign dbg_raw_tile = owner_tiles;

    always @* begin
        owner_found=0; owner_index=0;
        free_found=0; free_index=0;
        candidate=0;
        for (scan=0; scan<NUM_CORES; scan=scan+1) begin
            if (owner_valid[scan] && owner_tiles[scan*8 +: 8] == host_tile) begin
                owner_found=1;
                owner_index=scan;
            end
        end
        for (scan=0; scan<NUM_CORES; scan=scan+1) begin
            candidate=round_robin_q+scan;
            if (candidate >= NUM_CORES) candidate=candidate-NUM_CORES;
            if (!free_found && !owner_valid[candidate] && !core_reset_q[candidate]) begin
                free_found=1;
                free_index=candidate;
            end
        end
    end

    // A core takes host payload while it is owned, past its allocation reset
    // pulse, and its sequencer has neither started nor completed. These are
    // functions of registers only.
    wire [NUM_CORES-1:0] loadable = owner_valid & ~core_reset_q & ~seq_busy & ~seq_done;
    wire [NUM_CORES-1:0] allocation_reset = owner_valid & core_reset_q;
    wire input_address = host_addr <= 11'd35;
    wire weight_address = (host_addr >= 11'd1024) && (host_addr <= 11'd1095);
    wire result_address = (host_addr >= 11'd512) && (host_addr <= 11'd527);
    wire owner_idle = !reset && owner_found && !core_reset_q[owner_index] &&
                      !seq_busy[owner_index];

    wire alloc_ready = !reset && free_found && !owner_found;
    wire write_ready = owner_idle && !seq_done[owner_index] &&
                       (input_address || weight_address);
    wire start_ready = owner_idle && !seq_done[owner_index];
    wire read_ready = owner_idle && seq_done[owner_index] && result_address;
    // The only accept term that reads array and FIFO status. It reaches
    // host_ready and the ownership registers, never a core control.
    wire release_ready = owner_idle && seq_done[owner_index] &&
                         !array_busy_mask[owner_index] && !l0_ready[owner_index] &&
                         !ofifo_valid[owner_index] &&
                         !(rsp_valid && response_core_q == owner_index);
    wire write_all_ready = !reset && input_address && (|loadable) &&
                           !(|allocation_reset);

    wire alloc_fire = host_valid && (host_op == OP_ALLOC) && alloc_ready;
    wire write_fire = host_valid && (host_op == OP_WRITE) && write_ready;
    wire start_fire = host_valid && (host_op == OP_START) && start_ready;
    wire read_fire = host_valid && (host_op == OP_READ) && read_ready;
    wire release_fire = host_valid && (host_op == OP_RELEASE) && release_ready;
    wire write_all_fire = host_valid && (host_op == OP_WRITE_ALL) && write_all_ready;

    always @* begin
        case (host_op)
            OP_ALLOC: host_ready=alloc_ready;
            OP_WRITE: host_ready=write_ready;
            OP_START: host_ready=start_ready;
            OP_READ: host_ready=read_ready;
            OP_RELEASE: host_ready=release_ready;
            OP_WRITE_ALL: host_ready=write_all_ready;
            default: host_ready=0;
        endcase
    end

    always @* begin
        core_inst=local_inst;
        core_data=0;
        start_bus=0;
        // Override memory controls only. Compute/FIFO controls remain solely
        // local, and no override term depends on combinational array status.
        if (write_fire) begin
            core_inst[owner_index*34+19 -: 2]=2'b00;
            core_inst[owner_index*34+17 -: 11]=host_addr;
            core_data[owner_index*32 +: 32]=host_data;
        end
        if (write_all_fire) begin
            for (target=0; target<NUM_CORES; target=target+1) begin
                if (loadable[target]) begin
                    core_inst[target*34+19 -: 2]=2'b00;
                    core_inst[target*34+17 -: 11]=host_addr;
                    core_data[target*32 +: 32]=host_data;
                end
            end
        end
        if (start_fire) start_bus[owner_index]=1;
        if (read_fire) begin
            core_inst[owner_index*34+32 -: 2]=2'b01;
            core_inst[owner_index*34+30 -: 11]=host_addr;
        end
    end

    always @* begin
        rsp_data=0;
        if (rsp_valid) rsp_data=pmem_bus[response_core_q*256 +: 256];
    end

    always @(posedge clk) begin
        if (reset) begin
            owner_valid<=0;
            owner_tiles<=0;
            core_reset_q<=0;
            round_robin_q<=0;
            rsp_valid<=0;
            rsp_tile<=0;
            rsp_addr<=0;
            response_core_q<=0;
        end else begin
            core_reset_q<=0;
            rsp_valid<=read_fire;
            if (alloc_fire) begin
                owner_valid[free_index]<=1;
                owner_tiles[free_index*8 +: 8]<=host_tile;
                core_reset_q[free_index]<=1;
                if (free_index == NUM_CORES-1) round_robin_q<=0;
                else round_robin_q<=free_index+1'b1;
            end
            if (read_fire) begin
                rsp_tile<=host_tile;
                rsp_addr<=host_addr;
                response_core_q<=owner_index;
            end
            if (release_fire) begin
                owner_valid[owner_index]<=0;
                core_reset_q[owner_index]<=1;
            end
        end
    end

    genvar g;
    generate for (g=0; g<NUM_CORES; g=g+1) begin : g_core
        wire core_reset = reset | core_reset_q[g];
        tile_sequencer sequencer (
            .clk(clk), .reset(core_reset), .start(start_bus[g]),
            .array_busy(array_busy_mask[g]), .l0_ready(l0_ready[g]),
            .l0_full(l0_full[g]), .ofifo_valid(ofifo_valid[g]),
            .pmem_data(pmem_bus[g*256 +: 256]),
            .busy(seq_busy[g]), .done(seq_done[g]), .error(seq_error[g]),
            .inst(local_inst[g*34 +: 34]), .acc_clear(local_clear[g]),
            .sfu_relu(local_relu[g]), .pmem_write_sel(local_select[g*2 +: 2]),
            .cmd_valid(dbg_local_cmd_valid[g]), .execute_valid(dbg_execute[g]),
            .phase(dbg_phase[g*4 +: 4]), .raw_valid(dbg_raw_valid[g]),
            .raw_pixel(dbg_raw_pixel[g*4 +: 4]), .raw_data(dbg_raw_data[g*256 +: 256])
        );
        core #(.bw(4), .psum_bw(32), .row(8), .col(8), .FIFO_DEPTH(64)) tile_core (
            .clk(clk), .reset(core_reset), .inst(core_inst[g*34 +: 34]),
            .D_xmem(core_data[g*32 +: 32]), .acc_clear(local_clear[g]),
            .sfu_relu(local_relu[g]), .pmem_write_sel(local_select[g*2 +: 2]),
            .ofifo_valid(ofifo_valid[g]), .sfp_out(),
            .pmem_out(pmem_bus[g*256 +: 256]), .array_busy(array_busy_mask[g]),
            .l0_ready(l0_ready[g]), .l0_full(l0_full[g]), .error(core_error[g])
        );
    end endgenerate

    // synthesis translate_off
    initial begin
        if (NUM_CORES < 1 || NUM_CORES > 256 || CORE_ID_W < 1 ||
            (1 << CORE_ID_W) < NUM_CORES) begin
            $display("ERROR: invalid autonomous_multicore parameters");
            $finish;
        end
    end
    // synthesis translate_on
endmodule

`default_nettype wire
