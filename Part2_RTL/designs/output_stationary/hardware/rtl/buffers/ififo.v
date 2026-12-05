`timescale 1ns / 1ps
`default_nettype none

// IFIFO stores one complete weight vector in each FIFO entry and feeds the
// north edge of the output-stationary array. Lane c occupies bits
// [c*BW +: BW] and belongs to output channel (array column) c. The array
// supplies column skew, so this buffer must preserve vector alignment.
module ififo #(
    parameter BW = 4,
    parameter COLS = 8,
    parameter DEPTH = 16
) (
    input  wire                   clk,
    input  wire                   reset,
    input  wire                   push,
    input  wire                   pop,
    input  wire [COLS*BW-1:0]     din,
    output wire [COLS*BW-1:0]     dout,
    output wire                   full,
    output wire                   empty
);
    fifo_sync #(
        .WIDTH(COLS*BW),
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
