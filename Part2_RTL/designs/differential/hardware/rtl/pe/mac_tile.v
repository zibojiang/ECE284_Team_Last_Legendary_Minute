`timescale 1ns/1ps
`default_nettype none

// One weight-stationary processing element.
// A token advances one column east on each clock. Load tokens update only the
// addressed column; execute tokens multiply the incoming activation by the
// locally held weight and register the sum from the north one row south.
// in_signed is the activation type of an execute token and travels with it,
// so unsigned and signed activations may follow each other without a fence.
// Data and all token metadata use the same register boundary. There is no
// backpressure inside the array: its caller reserves output FIFO capacity.
module mac_tile #(
    parameter BW = 4,
    parameter PSUM_W = 32,
    parameter COL_W = 3,
    parameter COL_INDEX = 0
) (
    input  wire                   clk,
    input  wire                   reset,
    input  wire [BW-1:0]          in_w,
    input  wire                   in_valid,
    input  wire                   in_load,
    input  wire                   in_signed,
    input  wire [COL_W-1:0]       in_col,
    input  wire [PSUM_W-1:0]      in_n,
    input  wire                   in_n_valid,
    output reg  [BW-1:0]          out_e,
    output reg                    out_e_valid,
    output reg                    out_e_load,
    output reg                    out_e_signed,
    output reg  [COL_W-1:0]       out_e_col,
    output reg  [PSUM_W-1:0]      out_s,
    output reg                    out_s_valid,
    output wire                   busy
);
    localparam [COL_W-1:0] THIS_COLUMN = COL_INDEX;
    reg signed [BW-1:0] weight_q;
    wire signed [PSUM_W-1:0] mac_result;

    mac #(.BW(BW), .PSUM_W(PSUM_W)) u_mac (
        .activation(in_w),
        .act_signed(in_signed),
        .weight(weight_q),
        .psum(in_n),
        .result(mac_result)
    );

    assign busy = out_e_valid | out_s_valid;

    always @(posedge clk) begin
        if (reset) begin
            weight_q   <= {BW{1'b0}};
            out_e      <= {BW{1'b0}};
            out_e_valid <= 1'b0;
            out_e_load <= 1'b0;
            out_e_signed <= 1'b0;
            out_e_col  <= {COL_W{1'b0}};
            out_s      <= {PSUM_W{1'b0}};
            out_s_valid <= 1'b0;
        end else begin
            // Bubble propagation is explicit; stale data is never valid.
            out_e_valid <= in_valid;
            out_s_valid <= in_valid && !in_load && in_n_valid;
            if (in_valid) begin
                out_e     <= in_w;
                out_e_load <= in_load;
                out_e_signed <= in_signed;
                out_e_col <= in_col;
                if (in_load) begin
                    if (in_col == THIS_COLUMN)
                        weight_q <= $signed(in_w);
                end else if (in_n_valid) begin
                    out_s <= mac_result;
                end
            end
        end
    end
endmodule

`default_nettype wire
