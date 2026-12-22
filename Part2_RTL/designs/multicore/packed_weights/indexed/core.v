`timescale 1ns/1ps
`default_nettype none

// Paired with packed_weights/autonomous_multicore + local_accum/tile_sequencer.
// The 64-bit host writes two consecutive weight words in one transaction.
// All XMEM reads still return exactly one 32-bit word after one rising edge.
// The original corelet still owns L0, the array and OFIFO. Every accepted
// OFIFO store at tap*16+pixel now updates one of 16 signed vector sums.
// The wrapper can read the result at 512+pixel once the tile reaches DONE.
module core #(
    parameter bw = 4,
    parameter psum_bw = 32,
    parameter row = 8,
    parameter col = 8,
    parameter FIFO_DEPTH = 64,
    parameter RAW_OUTPUT = 0
) (
    input  wire                    clk,
    input  wire                    reset,
    input  wire [33:0]             inst,
    input  wire [63:0]             D_xmem,
    input  wire                    global_reset,
    input  wire [7:0]              owner_tag,
    input  wire                    invalidate,
    input  wire [7:0]              invalidate_tag,
    output wire                    input_complete,
    output reg                     weight_complete,
    output reg  [5:0]              next_packet,
    input  wire                    acc_clear,
    input  wire                    sfu_relu,
    input  wire [1:0]              pmem_write_sel,
    output wire                    ofifo_valid,
    output wire [psum_bw*col-1:0]  sfp_out,
    output wire [psum_bw*col-1:0]  pmem_out,
    output wire                    array_busy,
    output wire                    l0_ready,
    output wire                    l0_full,
    output wire                    error
);
    localparam WIDTH = psum_bw*col;
    wire [bw*row-1:0] xmem_q;
    wire [WIDTH-1:0] partial;
    wire store_ready;
    wire corelet_error;
    // The wrapper restricts tag values to 1..64. Within each slot the two
    // low bits of the original tag identify one of four possible owners.
    // Opening a new weight stream on another core evicts a previous copy
    // of the same tag here. Unrelated occupants of this slot stay valid.
    wire [7:0] tag_index = owner_tag - 8'd1;
    wire [3:0] slot = tag_index[5:2];
    wire [7:0] invalidate_index = invalidate_tag - 8'd1;
    wire [3:0] evict_slot = invalidate_index[5:2];
    reg [15:0] slot_valid;
    reg [1:0] slot_tag [0:15];
    reg [35:0] input_seen;
    assign input_complete = &input_seen;

    wire [10:0] xaddr = inst[17:7];
    wire xsel = !reset && !(|inst[5:4]) && !inst[19];
    wire xwrite = xsel && !inst[18];
    wire input_store = xwrite && !xaddr[10];
    wire weight_store = xwrite && xaddr[10];
    wire [5:0] packet = xaddr[6:1];
    wire [9:0] weight_addr = {slot, packet};

    // One synchronous read port per physical store. Padding each 36-pair
    // slot to 64 makes the BRAM address a direct concatenation.
    (* ram_style = "block" *) reg [63:0] weights [0:1023];
    (* ram_style = "distributed" *) reg [31:0] inputs [0:35];
    reg [63:0] weight_q;
    reg [31:0] input_q;
    reg weight_sel_q, high_q;
    always @(posedge clk) begin
        if (weight_store)
            weights[weight_addr] <= D_xmem;
        if (input_store)
            inputs[xaddr[5:0]] <= D_xmem[31:0];
        if (xsel && inst[18]) begin
            weight_sel_q <= xaddr[10];
            high_q <= xaddr[0];
            if (xaddr[10])
                weight_q <= weights[weight_addr];
            else
                input_q <= inputs[xaddr[5:0]];
        end
    end
    assign xmem_q = weight_sel_q ? (high_q ? weight_q[63:32] : weight_q[31:0])
                                 : input_q;

    // Physical memories have no reset. A global reset forgets all contents.
    // The per-allocation pulse instead selects the appropriate cached tag.
    // Only an accepted first packet invalidates a previous complete stream.
    // The host may replace the input in any order. Starting a replacement
    // clears the previous coverage, so a partial rewrite blocks START.
    always @(posedge clk) begin
        if (global_reset) begin
            slot_valid <= 16'b0;
            input_seen <= 36'b0;
            next_packet <= 6'b0;
            weight_complete <= 1'b0;
        end else begin
            if (input_store)
                input_seen <= (input_complete ? 36'b0 : input_seen)
                            | (36'd1 << xaddr[5:0]);
            if (invalidate && slot_tag[evict_slot] == invalidate_tag[1:0])
                slot_valid[evict_slot] <= 1'b0;
            if (reset) begin
                next_packet <= 6'b0;
                weight_complete <= slot_valid[slot] && slot_tag[slot] == owner_tag[1:0];
            end else if (weight_store) begin
                if (packet == 6'd0) begin
                    slot_valid[slot] <= 1'b0;
                    weight_complete <= 1'b0;
                end
                if (packet == 6'd35) begin
                    slot_valid[slot] <= 1'b1;
                    slot_tag[slot] <= owner_tag[1:0];
                    weight_complete <= 1'b1;
                    next_packet <= 6'b0;
                end else next_packet <= next_packet + 1'b1;
            end
        end
    end

    // Internal SFU operations are disabled by the local sequencer. There
    // is no SRAM readback path to the SFU in this implementation.
    corelet #(
        .bw(bw), .psum_bw(psum_bw), .row(row), .col(col),
        .FIFO_DEPTH(FIFO_DEPTH)
    ) datapath (
        .clk(clk), .reset(reset), .inst(inst), .Q_xmem(xmem_q),
        .Q_pmem({WIDTH{1'b0}}), .D_pmem(partial),
        .acc_clear(acc_clear), .sfu_relu(sfu_relu),
        .pmem_write_sel(pmem_write_sel), .pmem_write_ready(store_ready),
        .ofifo_valid(ofifo_valid), .sfp_out(sfp_out),
        .array_busy(array_busy), .l0_ready(l0_ready), .l0_full(l0_full),
        .error(corelet_error)
    );

    wire [10:0] address = inst[30:20];
    // A host READ address must not drive the accumulator RAM's add path.
    // Stores arrive in raster order. Track the accepted pops independently.
    reg [7:0] sum_index;
    wire [3:0] pixel = sum_index[3:0];
    wire writing = inst[32:31] == 2'b00;
    wire reading = inst[32:31] == 2'b01;
    wire valid_store = inst[6] && (sum_index < 8'd144);
    wire valid_read = address[10:4] == 7'd32;
    reg invalid_command;
    assign error = corelet_error | invalid_command;

    // Each pixel recurs only after a full 16-vector sweep. Tap zero
    // initializes every entry, including after a release or partial run.
    // Keep this RAM free of resets to permit distributed RAM inference.
    (* ram_style = "distributed" *) reg [WIDTH-1:0] sums [0:15];
    reg [3:0] read_pixel_q;
    wire [WIDTH-1:0] prior = (sum_index[7:4] == 0) ? {WIDTH{1'b0}} : sums[pixel];
    wire [WIDTH-1:0] next_sum;
    wire [WIDTH-1:0] result = sums[read_pixel_q];
    wire [WIDTH-1:0] host_data;
    genvar lane;
    generate for (lane = 0; lane < col; lane = lane + 1) begin : g_sum
        localparam LO = lane*psum_bw;
        assign next_sum[LO +: psum_bw] = $signed(prior[LO +: psum_bw])
                                       + $signed(partial[LO +: psum_bw]);
        assign host_data[LO +: psum_bw] = (!RAW_OUTPUT && result[LO+psum_bw-1])
                                        ? {psum_bw{1'b0}} : result[LO +: psum_bw];
    end endgenerate

    // During the final tap the sequencer samples the sum on its store edge.
    // In DONE only host reads can occur. Their registered address advances
    // on the same edge as the wrapper's response tag, including consecutive reads.
    assign pmem_out = inst[6] ? next_sum : host_data;
    always @(posedge clk) begin
        if (writing && valid_store && store_ready)
            sums[pixel] <= next_sum;
        if (reset) begin
            invalid_command <= 1'b0;
            read_pixel_q <= 4'd0;
            sum_index <= 0;
        end else begin
            if (reading && valid_read)
                read_pixel_q <= address[3:0];
            if (writing && valid_store && store_ready)
                sum_index <= sum_index + 1'b1;
            if (inst[33] || acc_clear || sfu_relu || (pmem_write_sel != 0) ||
                (writing && (!valid_store || address != {3'b000,sum_index})) || (reading && !valid_read) ||
                (inst[6] && !writing))
                invalid_command <= 1'b1;
        end
    end
endmodule

`default_nettype wire
