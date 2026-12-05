`timescale 1ns / 1ps
`default_nettype none

// Each output column arrives on its own valid cycle. Independent lane FIFOs
// collect these staggered values; a single vector pop consumes one item from
// EVERY lane only when all lanes contain an item. Lane c maps to
// [c*PSUM_W +: PSUM_W], with output channel zero in the least-significant bits.
module ofifo #(
    parameter PSUM_W = 32,
    parameter COLS = 8,
    parameter DEPTH = 64
) (
    input  wire                       clk,
    input  wire                       reset,
    input  wire [COLS-1:0]            push,
    input  wire                       pop,
    input  wire [COLS*PSUM_W-1:0]     din,
    output wire [COLS*PSUM_W-1:0]     dout,
    output wire                       ready,
    output wire                       full,
    output wire                       overflow
);
    wire [COLS-1:0] lane_full;
    wire [COLS-1:0] lane_empty;
    wire accept_vector_pop;

    assign ready = ~(|lane_empty);
    assign full = |lane_full;
    assign accept_vector_pop = pop && ready;
    // Combinational indication of a rejected write in this cycle. A full
    // lane can accept its replacement item when a vector pop is accepted.
    assign overflow = |(push & lane_full & {COLS{!accept_vector_pop}});

    genvar col;
    generate
        for (col = 0; col < COLS; col = col + 1) begin : g_lane
            fifo_sync #(
                .WIDTH(PSUM_W),
                .DEPTH(DEPTH)
            ) lane_fifo (
                .clk(clk),
                .reset(reset),
                .push(push[col]),
                .pop(accept_vector_pop),
                .din(din[col*PSUM_W +: PSUM_W]),
                .dout(dout[col*PSUM_W +: PSUM_W]),
                .full(lane_full[col]),
                .empty(lane_empty[col])
            );
        end
    endgenerate
endmodule

`default_nettype wire
