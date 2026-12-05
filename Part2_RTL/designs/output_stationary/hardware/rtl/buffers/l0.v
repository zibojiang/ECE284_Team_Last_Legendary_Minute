`timescale 1ns / 1ps
`default_nettype none

// L0 stores a complete input-channel vector in each FIFO entry. Both weights
// and activations use this path. Lane r occupies bits [r*BW +: BW]. The MAC
// array supplies row skew, so this buffer must preserve vector alignment.
module l0 #(
    parameter BW = 4,
    parameter ROWS = 8,
    parameter DEPTH = 64
) (
    input  wire                   clk,
    input  wire                   reset,
    input  wire                   push,
    input  wire                   pop,
    input  wire [ROWS*BW-1:0]     din,
    output wire [ROWS*BW-1:0]     dout,
    output wire                   full,
    output wire                   empty
);
    fifo_sync #(
        .WIDTH(ROWS*BW),
        .DEPTH(DEPTH)
    ) vector_fifo (
        .clk(clk),
        .reset(reset),
        .push(push),
        .pop(pop),
        .din(din),
        .dout(dout),
        .full(full),
        .empty(empty)
    );
endmodule

`default_nettype wire
