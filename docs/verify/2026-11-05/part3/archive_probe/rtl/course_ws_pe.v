`timescale 1ns/1ps
// Weight-stationary PE: kernel shifts west->east; activation also moves east,
// while the signed partial sum moves south. No output-stationary accumulator.
module course_ws_pe #(
    // Default preserves the original signed4 contract. SRAM/L0 transport raw
    // nibbles; only this arithmetic boundary interprets activation signedness.
    parameter integer ACT_UNSIGNED = 0
) (
    input wire clk, rst, clear, step, weight_shift,
    input wire signed [3:0] weight_in,
    output reg signed [3:0] weight_out,
    input wire signed [3:0] act_in,
    input wire act_valid_in,
    output reg signed [3:0] act_out,
    output reg act_valid_out,
    input wire signed [31:0] psum_in,
    input wire psum_valid_in,
    output reg signed [31:0] psum_out,
    output reg psum_valid_out
);
    // Both operands have explicit signed extensions before multiplication.
    // U4 activation is 0..15; S4 activation and weight are -8..7.
    // Keep the complete 5x5 product before signed32 wrapping accumulation.
    wire signed [4:0] activation_extended = ACT_UNSIGNED
        ? $signed({1'b0, act_in}) : $signed({act_in[3], act_in});
    wire signed [4:0] weight_extended = $signed({weight_out[3], weight_out});
    wire signed [9:0] product = activation_extended * weight_extended;
    wire signed [31:0] product_extended = {{22{product[9]}}, product};
    always @(posedge clk) begin
        if (rst) begin
            weight_out <= 4'sd0;
            act_out <= 4'sd0;
            act_valid_out <= 1'b0;
            psum_out <= 32'sd0;
            psum_valid_out <= 1'b0;
        end else begin
            if (weight_shift) weight_out <= weight_in;
            if (clear) begin
                act_out <= 4'sd0;
                act_valid_out <= 1'b0;
                psum_out <= 32'sd0;
                psum_valid_out <= 1'b0;
            end else if (step) begin
                act_out <= act_in;
                act_valid_out <= act_valid_in;
                psum_valid_out <= act_valid_in && psum_valid_in;
                if (act_valid_in && psum_valid_in)
                    psum_out <= psum_in + product_extended;
            end
        end
    end
endmodule
