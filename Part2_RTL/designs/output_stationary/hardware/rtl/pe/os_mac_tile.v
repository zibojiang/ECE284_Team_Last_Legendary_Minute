`timescale 1ns/1ps
`default_nettype none

// One output-stationary processing element.
// The partial sum never leaves this tile during execution. An execute token
// brings one UNSIGNED activation from the west and one SIGNED weight from the
// north; the tile adds their product to its own accumulator and forwards the
// activation east and the weight south, each through one register.
// A shift replaces the accumulator by the accumulator of the north neighbour,
// so repeated shifts move a whole column of finished sums out of the array.
// There is no backpressure and no weight storage: the caller never shifts
// while a token is still in flight.
module os_mac_tile #(
    parameter BW = 4,
    parameter PSUM_W = 32
) (
    input  wire                   clk,
    input  wire                   reset,
    input  wire [BW-1:0]          in_w,
    input  wire                   in_valid,
    input  wire [BW-1:0]          in_n,
    input  wire                   shift,
    input  wire [PSUM_W-1:0]      in_psum,
    output reg  [BW-1:0]          out_e,
    output reg                    out_e_valid,
    output reg  [BW-1:0]          out_s,
    output reg  [PSUM_W-1:0]      out_psum,
    output wire                   busy
);
    wire signed [PSUM_W-1:0] mac_result;

    // The shared MAC keeps the activation unsigned and the weight signed.
    mac #(.BW(BW), .PSUM_W(PSUM_W)) u_mac (
        .activation(in_w),
        .weight(in_n),
        .psum(out_psum),
        .result(mac_result)
    );

    assign busy = out_e_valid;

    always @(posedge clk) begin
        if (reset) begin
            out_e       <= {BW{1'b0}};
            out_e_valid <= 1'b0;
            out_s       <= {BW{1'b0}};
            out_psum    <= {PSUM_W{1'b0}};
        end else begin
            // Bubble propagation is explicit; operands without a token are
            // neither forwarded nor accumulated.
            out_e_valid <= in_valid;
            if (in_valid) begin
                out_e <= in_w;
                out_s <= in_n;
            end
            if (shift)
                out_psum <= in_psum;
            else if (in_valid)
                out_psum <= mac_result;
        end
    end
endmodule

`default_nettype wire
