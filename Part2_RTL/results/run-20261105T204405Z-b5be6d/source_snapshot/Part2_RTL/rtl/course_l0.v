`timescale 1ns/1ps
// Eight kernel vectors and one activation vector. Lane zero is bits [3:0].
module course_l0 (
    input wire clk, rst,
    input wire weight_we,
    input wire [2:0] weight_slot,
    input wire [31:0] write_data,
    input wire [2:0] weight_read_slot,
    output wire [31:0] weight_data,
    output reg [7:0] weight_valid,
    input wire act_we,
    input wire act_consume,
    output reg [31:0] act_data,
    output reg act_valid
);
    reg [31:0] weights [0:7];
    integer i;
    assign weight_data = weights[weight_read_slot];
    always @(posedge clk) begin
        if (rst) begin
            weight_valid <= 8'b0;
            act_data <= 32'b0;
            act_valid <= 1'b0;
            for (i=0; i<8; i=i+1) weights[i] <= 32'b0;
        end else begin
            if (weight_we) begin
                weights[weight_slot] <= write_data;
                weight_valid[weight_slot] <= 1'b1;
            end
            if (act_consume) act_valid <= 1'b0;
            if (act_we) begin
                act_data <= write_data;
                act_valid <= 1'b1;
            end
        end
    end
endmodule
