`timescale 1ns/1ps
`default_nettype none

// Combinational multiply-accumulate used by one processing element.
// Activations are UNSIGNED (W4A4 ReLU output); weights and partial sums are
// SIGNED two's-complement values. Explicit extension is essential: activation
// values 8..15 must not be interpreted as negative four-bit numbers.
module mac #(
    parameter BW = 4,
    parameter PSUM_W = 32
) (
    input  wire [BW-1:0]          activation,
    input  wire signed [BW-1:0]   weight,
    input  wire signed [PSUM_W-1:0] psum,
    output wire signed [PSUM_W-1:0] result
);
    wire signed [BW:0] activation_signed;
    wire signed [BW:0] weight_extended;
    wire signed [2*BW+1:0] product;
    wire signed [PSUM_W-1:0] product_extended;

    assign activation_signed = $signed({1'b0, activation});
    assign weight_extended = $signed({weight[BW-1], weight});
    assign product = activation_signed * weight_extended;
    assign product_extended = product;
    assign result = psum + product_extended;
    // PSUM_W is chosen by the integration layer to avoid overflow. Arithmetic
    // wraps in two's complement if a caller deliberately uses a narrower sum.
endmodule

`default_nettype wire
