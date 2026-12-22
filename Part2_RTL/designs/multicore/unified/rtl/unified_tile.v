`timescale 1ns/1ps
`default_nettype none
// Streaming WS tile, derived from local_accum's issue schedule. Runtime modes
// are 0: features.30, 1: FFN1, 2: FFN2. One block is 16 rows x 8 columns.
// The caller guarantees consecutive payload writes before START. Constants
// include the input zero-point correction and are injected exactly once.
module unified_tile(
    input wire clk, reset,
    input wire [1:0] mode,
    input wire write_mem, write_const, start, read_result,
    input wire [10:0] addr,
    input wire [31:0] data,
    output wire [255:0] result,
    output reg busy, done,
    output wire fault, drained,
    output wire execute, load, update,
    output reg raw_valid,
    output reg [3:0] raw_row,
    output reg [255:0] raw_data
);
    wire dense = mode != 0;
    wire [5:0] last_tap = mode == 0 ? 6'd8 : mode == 1 ? 6'd15 : 6'd63;
    reg [5:0] tap;
    reg [4:0] token;
    reg [1:0] ky, kx;
    reg issue, push, pop, pushed_act, popped_act;
    reg [9:0] stored;
    reg [5:0] stall;
    reg bad;
    wire activation = token >= 8;
    wire [3:0] row_no = {~token[3],token[2:0]}; // tokens 8..23 -> rows 0..15
    wire [2:0] y = {1'b0,row_no[3:2]} + ky;
    wire [2:0] x = {1'b0,row_no[1:0]} + kx;
    wire [10:0] conv_addr = {6'b0,y,2'b0} + {7'b0,y,1'b0} + x;
    wire [10:0] act_addr = dense ? {1'b0,tap,row_no} : conv_addr;
    wire [10:0] rd_addr = activation ? act_addr : {2'b10,tap,token[2:0]};
    // 0..1023: activations, 1024..1535: weights. No simultaneous read/write.
    (* ram_style="block" *) reg [31:0] xmem [0:2047];
    reg [31:0] q;
    reg [255:0] constants;
    always @(posedge clk) begin
        if (write_mem) xmem[addr] <= data;
        else if (issue) q <= xmem[rd_addr];
        if (write_const) constants[addr[2:0]*32 +: 32] <= data;
    end

    wire ready, full, valid, store_ready, array_busy, core_error;
    wire [255:0] partial;
    assign update = busy && valid;
    assign load = busy && pop && !popped_act;
    assign execute = busy && pop && popped_act;
    assign fault = bad || core_error;
    assign drained = !(array_busy || ready || valid);
    reg [33:0] inst;
    always @* begin
        inst = (34'd3 << 31) | (34'd3 << 18);
        if (busy) begin
            if (issue) begin
                inst[19:18] = 2'b01;
                inst[17:7] = rd_addr;
            end
            inst[2] = push;
            inst[3] = pop;
            inst[1:0] = {execute,load};
            if (update) begin
                inst[6] = 1;
                inst[32:31] = 2'b00;
                inst[30:20] = {1'b0,stored};
            end
        end
    end
    corelet #(.bw(4), .psum_bw(32), .row(8), .col(8), .FIFO_DEPTH(64)) dp(
        .clk(clk), .reset(reset), .inst(inst), .Q_xmem(q), .Q_pmem(256'd0),
        .D_pmem(partial), .acc_clear(1'b0), .sfu_relu(1'b0), .pmem_write_sel(2'b00),
        .pmem_write_ready(store_ready), .ofifo_valid(valid), .sfp_out(),
        .array_busy(array_busy), .l0_ready(ready), .l0_full(full), .error(core_error)
    );

    (* ram_style="distributed" *) reg [255:0] sums [0:15];
    reg [3:0] read_row;
    wire [3:0] pixel = stored[3:0];
    wire [255:0] prior = stored[9:4] == 0 ? (dense ? constants : 256'd0) : sums[pixel];
    wire [255:0] next_sum;
    wire [255:0] out_word = sums[read_row];
    genvar lane;
    generate for (lane=0; lane<8; lane=lane+1) begin : add
        localparam L=lane*32;
        assign next_sum[L +: 32] = $signed(prior[L +: 32]) + $signed(partial[L +: 32]);
        assign result[L +: 32] = mode != 2 && out_word[L+31] ? 32'd0 : out_word[L +: 32];
    end endgenerate
    always @(posedge clk) begin
        if (update && store_ready) sums[pixel] <= next_sum;
        if (read_result) read_row <= addr[3:0];
        if (reset) begin
            busy <= 0; done <= 0; bad <= 0; raw_valid <= 0;
            tap <= 0; token <= 0; kx <= 0; ky <= 0; stored <= 0; stall <= 0;
            issue <= 0; push <= 0; pop <= 0; pushed_act <= 0; popped_act <= 0;
        end else begin
            raw_valid <= 0;
            if (start) begin
                busy <= 1;
                issue <= 1;
            end else if (busy) begin
                push <= issue;
                pushed_act <= activation;
                pop <= push;
                popped_act <= pushed_act;
                if (issue) begin
                    if (token == 23) begin
                        token <= 0;
                        if (tap == last_tap) issue <= 0;
                        else begin
                            tap <= tap + 1'b1;
                            if (!dense) begin
                                if (kx == 2) begin kx <= 0; ky <= ky+1'b1; end
                                else kx <= kx + 1'b1;
                            end
                        end
                    end else token <= token + 1'b1;
                end
                if ((push && full) || (pop && !ready) || (update && !store_ready) || (&stall))
                    bad <= 1;
                if (update) begin
                    stall <= 0;
                    stored <= stored + 1'b1;
                    if (stored[9:4] == last_tap) begin
                        raw_valid <= 1;
                        raw_row <= pixel;
                        raw_data <= next_sum;
                        if (pixel == 15) begin busy <= 0; done <= 1; end
                    end
                end else if (!(issue || push || pop)) stall <= stall + 1'b1;
            end
        end
    end
endmodule
`default_nettype wire
