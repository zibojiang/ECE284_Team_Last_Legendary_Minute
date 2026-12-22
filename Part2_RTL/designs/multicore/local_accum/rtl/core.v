`timescale 1ns/1ps
`default_nettype none

// Specialization for the broadcast wrapper + local_accum/tile_sequencer.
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
    input  wire [bw*row-1:0]       D_xmem,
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
    wire xmem_disable = reset | (|inst[5:4]) | inst[19];

    sram_32b_w2048 xmem (
        .CLK(clk), .D(D_xmem), .Q(xmem_q),
        .CEN(xmem_disable), .WEN(inst[18]), .A(inst[17:7])
    );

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
    wire [3:0] pixel = address[3:0];
    wire writing = inst[32:31] == 2'b00;
    wire reading = inst[32:31] == 2'b01;
    wire valid_store = inst[6] && (address < 11'd144);
    wire valid_read = address[10:4] == 7'd32;
    reg invalid_command;
    assign error = corelet_error | invalid_command;

    // Each pixel recurs only after a full 16-vector sweep. Tap zero
    // initializes every entry, including after a release or partial run.
    // Keep this RAM free of resets to permit distributed RAM inference.
    (* ram_style = "distributed" *) reg [WIDTH-1:0] sums [0:15];
    reg [3:0] read_pixel_q;
    wire [WIDTH-1:0] prior = (address[7:4] == 0) ? {WIDTH{1'b0}} : sums[pixel];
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
        end else begin
            if (reading && valid_read)
                read_pixel_q <= pixel;
            if (inst[33] || acc_clear || sfu_relu || (pmem_write_sel != 0) ||
                (writing && !valid_store) || (reading && !valid_read) ||
                (inst[6] && !writing))
                invalid_command <= 1'b1;
        end
    end
endmodule

`default_nettype wire
