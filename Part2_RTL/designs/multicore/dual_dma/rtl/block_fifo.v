`timescale 1ns/1ps
`default_nettype none

// First-word fall-through FIFO with its storage in block RAM.
// A word pushed on one edge can be popped two edges later. dout is the block
// RAM output and holds while valid is high and pop is low. One push and one pop
// are possible in every cycle.
//
// full is a register output. The user must not push while it is high. fetch
// reports that a word leaves the RAM, which frees one of the DEPTH places.
module block_fifo #(
    parameter WIDTH = 64,
    parameter DEPTH = 512               // power of two
) (
    input  wire             clk,
    input  wire             reset,
    input  wire             push,
    input  wire [WIDTH-1:0] din,
    output wire             full,
    output reg              valid,
    output reg  [WIDTH-1:0] dout,
    input  wire             pop,
    output wire             fetch
);
    localparam A = $clog2(DEPTH);
    (* ram_style = "block" *) reg [WIDTH-1:0] ram [0:DEPTH-1];
    reg [A-1:0] write_ptr, read_ptr;
    reg [A:0] stored;                   // words in the RAM, without dout

    assign full = stored[A];
    assign fetch = (stored != 0) && (!valid || pop);

    // The write and read addresses are equal only when the RAM is empty (no
    // fetch) or full (no push), so the ports never collide.
    always @(posedge clk) begin
        if (push)
            ram[write_ptr] <= din;
        if (fetch)
            dout <= ram[read_ptr];
    end

    always @(posedge clk) begin
        if (reset) begin
            write_ptr <= 0;
            read_ptr <= 0;
            stored <= 0;
            valid <= 1'b0;
        end else begin
            if (push)
                write_ptr <= write_ptr + 1'b1;
            if (fetch)
                read_ptr <= read_ptr + 1'b1;
            if (push && !fetch)
                stored <= stored + 1'b1;
            else if (!push && fetch)
                stored <= stored - 1'b1;
            if (fetch)
                valid <= 1'b1;
            else if (pop)
                valid <= 1'b0;
        end
    end

    // synthesis translate_off
    always @(posedge clk) if (!reset && push && full) begin
        $display("ERROR: block_fifo overflow in %m");
        $finish;
    end
    // synthesis translate_on
endmodule

`default_nettype wire
