`timescale 1ns/1ps
// Banked adapter around the unmodified 2025 HW7 sram_32b_w2048 model.
// en/we are active high; native CEN/WEN are active low. Addresses count words.
// Bank b maps to bits [32*b +: 32], so bank zero is the least-significant lane.
//
// Timing is the native HW7 contract: an enabled read latches its address at the
// rising edge, and Q is the combinational contents of that remembered address.
// An enabled write updates memory at the edge without changing the read address.
// Thus writing the last-read address can change Q on that write edge. Q is NOT
// a read-data holding register. No reset is added; callers initialize read words.
// Narrow addresses select the low region of the physical 2048-word memory.
module course_sram #(
    parameter integer WIDTH = 32,
    parameter integer ADDR_W = 11
) (
    input wire clk,
    input wire en,
    input wire we,
    input wire [ADDR_W-1:0] addr,
    input wire [WIDTH-1:0] wdata,
    output wire [WIDTH-1:0] rdata
);
    genvar bank;
    generate
        if ((WIDTH > 0) && ((WIDTH % 32) == 0) &&
            (ADDR_W >= 1) && (ADDR_W <= 11)) begin: g_valid
            wire [10:0] hw7_addr;
            assign hw7_addr = {{(11-ADDR_W){1'b0}}, addr};
            for (bank=0; bank<WIDTH/32; bank=bank+1) begin: banks
                sram_32b_w2048 u_sram (
                    .CLK(clk), .CEN(~en), .WEN(~we), .A(hw7_addr),
                    .D(wdata[32*bank +: 32]), .Q(rdata[32*bank +: 32])
                );
            end
        end else begin: g_invalid
            // This model is excluded from the corelet-only FPGA source list.
            // Plain Verilog-2001 ($fatal is SystemVerilog): report and stop.
            initial begin
                $display("PARAMETER_ERROR course_sram: WIDTH must be a positive multiple of 32 and ADDR_W must be 1..11");
                $finish;
            end
        end
    endgenerate
endmodule
