`timescale 1ns/1ps
`default_nettype none

// Reset synchronizer: asynchronous assert, synchronous release (STAGES flops).
// rst is active high and is used as a synchronous reset downstream.
module ax_reset_sync #(
    parameter integer STAGES = 3
) (
    input  wire clk,
    input  wire arst,     // asynchronous, active high
    output wire rst
);
    (* ASYNC_REG = "TRUE" *) reg [STAGES-1:0] sync = {STAGES{1'b1}};
    always @(posedge clk or posedge arst) begin
        if (arst) sync <= {STAGES{1'b1}};
        else      sync <= {sync[STAGES-2:0], 1'b0};
    end
    assign rst = sync[STAGES-1];
endmodule

`default_nettype wire
