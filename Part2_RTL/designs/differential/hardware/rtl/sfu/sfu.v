`timescale 1ns / 1ps
`default_nettype none

// Special-function unit: independent signed per-channel accumulators and a
// separately registered ReLU path. The controller clears the accumulators,
// supplies the terms of a sum, writes acc_out to SRAM, and may read a
// completed sum back through din for ReLU and a second writeback.
// No ReLU is applied to individual partial sums during accumulation.
//
// Each accumulate cycle adds one term, chosen by two selects:
//   acc_src   0: din, the psum SRAM read data
//             1: ofifo_din, the OFIFO head (a new partial sum from the array)
//   acc_shift 0: the term as it is
//             1: the term times 2**SHIFT
// With SHIFT=4 this covers the three sums of the design:
//   kernel accumulation   running + new partial sum (acc_src picks each)
//   nibble shift-and-add  16 * (W x X_high) + (W x X_low)
//   reconstruction        Y0 + (W x dX)
module sfu #(
    parameter PSUM_W = 32,
    parameter COLS = 8,
    parameter SHIFT = 4
) (
    input  wire                       clk,
    input  wire                       reset,
    input  wire                       acc_clear,
    input  wire                       acc_en,
    input  wire                       relu_en,
    input  wire                       acc_src,
    input  wire                       acc_shift,
    input  wire [COLS*PSUM_W-1:0]     din,
    input  wire [COLS*PSUM_W-1:0]     ofifo_din,
    output reg  [COLS*PSUM_W-1:0]     acc_out,
    output reg  [COLS*PSUM_W-1:0]     relu_out
);
    wire [COLS*PSUM_W-1:0] addend;

    // Multiplying a two's-complement lane by 2**SHIFT is a left shift within
    // the lane. Like the addition, it wraps modulo 2**PSUM_W.
    genvar lane;
    generate
        for (lane = 0; lane < COLS; lane = lane + 1) begin : g_addend
            wire [PSUM_W-1:0] term;
            assign term = acc_src ? ofifo_din[lane*PSUM_W +: PSUM_W]
                                  : din[lane*PSUM_W +: PSUM_W];
            assign addend[lane*PSUM_W +: PSUM_W] =
                acc_shift ? {term[PSUM_W-SHIFT-1:0], {SHIFT{1'b0}}} : term;
        end
    endgenerate

    integer col;
    always @(posedge clk) begin
        if (reset) begin
            acc_out <= {(COLS*PSUM_W){1'b0}};
            relu_out <= {(COLS*PSUM_W){1'b0}};
        end else begin
            if (acc_clear) begin
                acc_out <= {(COLS*PSUM_W){1'b0}};
            end else if (acc_en) begin
                for (col = 0; col < COLS; col = col + 1) begin
                    // Assignment retains exactly PSUM_W bits: arithmetic
                    // wraps modulo 2**PSUM_W, without saturation. An 8-bit
                    // input through the 8-channel 3x3 W4 convolution stays
                    // below 2**17 in magnitude, well inside 32 bits.
                    acc_out[col*PSUM_W +: PSUM_W] <=
                        $signed(acc_out[col*PSUM_W +: PSUM_W]) +
                        $signed(addend[col*PSUM_W +: PSUM_W]);
                end
            end
            if (relu_en) begin
                for (col = 0; col < COLS; col = col + 1) begin
                    // The sign bit belongs to this lane, not to the packed
                    // vector as a whole. Zero and positive inputs pass through.
                    if (din[col*PSUM_W + PSUM_W - 1])
                        relu_out[col*PSUM_W +: PSUM_W] <= {PSUM_W{1'b0}};
                    else
                        relu_out[col*PSUM_W +: PSUM_W] <=
                            din[col*PSUM_W +: PSUM_W];
                end
            end
        end
    end
endmodule

`default_nettype wire
