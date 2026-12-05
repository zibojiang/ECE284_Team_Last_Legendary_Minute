`timescale 1ns/1ps
`default_nettype none

// Supplemental command-interface regression core. The course-template
// testbench uses core.v instead. SRAMs surround command_corelet. The SRAM models
// are preserved copies of the course HW7 behavioral memories. FPGA synthesis
// must select corelet, not this wrapper, as the top-level module.
module command_core #(
    parameter FIFO_DEPTH = 64
) (
    input  wire         clk,
    input  wire         reset,
    input  wire         cmd_valid,
    output wire         cmd_ready,
    input  wire [3:0]   cmd_opcode,
    input  wire [10:0]  cmd_addr,
    input  wire [31:0]  cmd_data,
    input  wire [2:0]   cmd_col,
    output wire         rsp_valid,
    output wire [255:0] rsp_data,
    output wire [3:0]   rsp_error
);
    wire [10:0] xmem_a, pmem_a;
    wire [31:0] xmem_d, xmem_q;
    wire [255:0] pmem_d, pmem_q;
    wire xmem_cen_n, xmem_wen_n, pmem_cen_n, pmem_wen_n;

    command_corelet #(.FIFO_DEPTH(FIFO_DEPTH)) datapath (
        .clk(clk), .reset(reset),
        .cmd_valid(cmd_valid), .cmd_ready(cmd_ready), .cmd_opcode(cmd_opcode),
        .cmd_addr(cmd_addr), .cmd_data(cmd_data), .cmd_col(cmd_col),
        .rsp_valid(rsp_valid), .rsp_data(rsp_data), .rsp_error(rsp_error),
        .xmem_a(xmem_a), .xmem_d(xmem_d), .xmem_q(xmem_q),
        .xmem_cen_n(xmem_cen_n), .xmem_wen_n(xmem_wen_n),
        .pmem_a(pmem_a), .pmem_d(pmem_d), .pmem_q(pmem_q),
        .pmem_cen_n(pmem_cen_n), .pmem_wen_n(pmem_wen_n)
    );

    sram_32b_w2048 xmem (
        .CLK(clk), .D(xmem_d), .Q(xmem_q),
        .CEN(xmem_cen_n), .WEN(xmem_wen_n), .A(xmem_a)
    );

    // Width banking, NOT two independently accessible memory ports. Both
    // banks access the same logical address on each operation.
    sram_128b_w2048 pmem_low (
        .CLK(clk), .D(pmem_d[127:0]), .Q(pmem_q[127:0]),
        .CEN(pmem_cen_n), .WEN(pmem_wen_n), .A(pmem_a)
    );
    sram_128b_w2048 pmem_high (
        .CLK(clk), .D(pmem_d[255:128]), .Q(pmem_q[255:128]),
        .CEN(pmem_cen_n), .WEN(pmem_wen_n), .A(pmem_a)
    );
endmodule
`default_nettype wire
