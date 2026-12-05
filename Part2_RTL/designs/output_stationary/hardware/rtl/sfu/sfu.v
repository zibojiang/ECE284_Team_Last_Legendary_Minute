`timescale 1ns / 1ps
`default_nettype none

// Special-function unit: independent signed per-channel accumulators and a
// separately registered ReLU path. The controller clears the accumulators,
// supplies all kernel-position partial sums, writes acc_out to SRAM, then
// reads the completed sum back through din for ReLU and a second writeback.
// No ReLU is applied to individual partial sums during accumulation.
module sfu #(
    parameter PSUM_W = 32,
    parameter COLS = 8
) (
    input  wire                       clk,
    input  wire                       reset,
    input  wire                       acc_clear,
    input  wire                       acc_en,
    input  wire                       relu_en,
    input  wire [COLS*PSUM_W-1:0]     din,
    output reg  [COLS*PSUM_W-1:0]     acc_out,
    output reg  [COLS*PSUM_W-1:0]     relu_out
);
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
                    // wraps modulo 2**PSUM_W, without saturation. The target
                    // 8-channel, 3x3 W4A4 convolution fits this width safely.
                    acc_out[col*PSUM_W +: PSUM_W] <=
                        $signed(acc_out[col*PSUM_W +: PSUM_W]) +
                        $signed(din[col*PSUM_W +: PSUM_W]);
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
