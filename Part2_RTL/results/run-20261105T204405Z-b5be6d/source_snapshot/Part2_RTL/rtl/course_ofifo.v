`timescale 1ns/1ps
// Two complete eight-lane vectors; the controller rejects full/empty accesses.
module course_ofifo (
    input wire clk, rst,
    input wire push, pop,
    input wire [255:0] push_data,
    output wire [255:0] front_data,
    output wire full, empty,
    output reg [1:0] count
);
    reg [255:0] storage [0:1];
    reg read_ptr, write_ptr;
    assign front_data = storage[read_ptr];
    assign full = (count == 2);
    assign empty = (count == 0);
    always @(posedge clk) begin
        if (rst) begin
            read_ptr <= 1'b0;
            write_ptr <= 1'b0;
            count <= 2'b0;
        end else begin
            if (push && !full) begin
                storage[write_ptr] <= push_data;
                write_ptr <= ~write_ptr;
            end
            if (pop && !empty) read_ptr <= ~read_ptr;
            case ({push && !full, pop && !empty})
                2'b10: count <= count + 1'b1;
                2'b01: count <= count - 1'b1;
                default: count <= count;
            endcase
        end
    end
endmodule
