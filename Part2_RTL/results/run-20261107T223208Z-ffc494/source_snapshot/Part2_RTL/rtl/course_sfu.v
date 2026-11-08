`timescale 1ns/1ps
// Local arithmetic contract: signed32 wrapping addition or signed32 ReLU.
// No bias, saturation, zero-point correction, scaling or requantization.
module course_sfu (
    input wire relu,
    input wire [255:0] source,
    input wire [255:0] destination,
    output wire [255:0] result
);
    genvar lane;
    generate
        for (lane=0; lane<8; lane=lane+1) begin: lanes
            assign result[32*lane +: 32] = relu
                ? (source[32*lane+31] ? 32'b0 : source[32*lane +: 32])
                : source[32*lane +: 32] + destination[32*lane +: 32];
        end
    endgenerate
endmodule
