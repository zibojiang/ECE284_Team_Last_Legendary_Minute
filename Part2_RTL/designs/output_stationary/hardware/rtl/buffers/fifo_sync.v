`timescale 1ns / 1ps
`default_nettype none

// Single-clock FIFO with an asynchronous, non-destructive head read.
// A pop is accepted only when an item already exists. At full capacity a
// simultaneous accepted pop makes room for a push. At empty, push + pop stores
// the new item without bypassing it to the consumer in that same cycle.
module fifo_sync #(
    parameter WIDTH = 32,
    parameter DEPTH = 64
) (
    input  wire                 clk,
    input  wire                 reset,
    input  wire                 push,
    input  wire                 pop,
    input  wire [WIDTH-1:0]     din,
    output wire [WIDTH-1:0]     dout,
    output wire                 full,
    output wire                 empty
);
    // Keeping at least one pointer bit also permits DEPTH = 1.
    function integer bits_needed;
        input integer values;
        integer value;
        begin
            bits_needed = 0;
            value = values - 1;
            while (value > 0) begin
                bits_needed = bits_needed + 1;
                value = value >> 1;
            end
            if (bits_needed == 0)
                bits_needed = 1;
        end
    endfunction

    localparam PTR_W = bits_needed(DEPTH);
    localparam COUNT_W = bits_needed(DEPTH + 1);

    reg [WIDTH-1:0] storage [0:DEPTH-1];
    reg [PTR_W-1:0] read_ptr;
    reg [PTR_W-1:0] write_ptr;
    reg [COUNT_W-1:0] count;

    wire accept_pop;
    wire accept_push;

    assign empty = (count == 0);
    assign full = (count == DEPTH);
    assign accept_pop = pop && !empty;
    assign accept_push = push && (!full || accept_pop);
    // Uninitialized RAM contents never escape through the empty interface.
    assign dout = empty ? {WIDTH{1'b0}} : storage[read_ptr];

    always @(posedge clk) begin
        if (reset) begin
            read_ptr <= {PTR_W{1'b0}};
            write_ptr <= {PTR_W{1'b0}};
            count <= {COUNT_W{1'b0}};
        end else begin
            // Explicit end-of-buffer comparisons support non-power-of-two
            // depths; truncating the binary pointer would not be sufficient.
            if (accept_pop) begin
                if (read_ptr == DEPTH - 1)
                    read_ptr <= {PTR_W{1'b0}};
                else
                    read_ptr <= read_ptr + 1'b1;
            end
            if (accept_push) begin
                storage[write_ptr] <= din;
                if (write_ptr == DEPTH - 1)
                    write_ptr <= {PTR_W{1'b0}};
                else
                    write_ptr <= write_ptr + 1'b1;
            end
            case ({accept_push, accept_pop})
                2'b10: count <= count + 1'b1;
                2'b01: count <= count - 1'b1;
                default: count <= count;
            endcase
        end
    end
endmodule

`default_nettype wire
