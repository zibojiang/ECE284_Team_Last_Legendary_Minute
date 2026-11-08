`timescale 1ns/1ps
// Template-compatible core: corelet + HW7 SRAMs. Ports match the course
// core_tb.v template (clk, reset, inst[33:0], D_xmem, ofifo_valid, sfp_out) plus
// one extra control bit, inst_relu (SFU ReLU select, stage 7).
//   xmem (L1, activations at 0.., weights at 1024..): one 2048 x 32 HW7 bank.
//   pmem (psum): psum_bw*col bits = 128 -> four 2048 x 32 HW7 banks (psum_bw=16).
// The SRAM controls come straight from inst; corelet supplies pmem write data.
// Plain Verilog-2001. Design note: docs/overnight/2026-11-02/PART3_DESIGN.md
// The previous command-bus design is kept as cmd_core / cmd_corelet.
module core #(
    parameter integer bw = 4,
    parameter integer psum_bw = 16,
    parameter integer col = 8,
    parameter integer row = 8,
    parameter integer ACT_UNSIGNED = 1
) (
    input  wire clk,
    input  wire reset,
    input  wire [33:0] inst,
    input  wire inst_relu,
    input  wire [bw*row-1:0] D_xmem,
    output wire ofifo_valid,
    output wire [psum_bw*col-1:0] sfp_out
);
    wire [bw*row-1:0] xmem_q;
    wire [psum_bw*col-1:0] pmem_q, pmem_d;

    corelet #(.bw(bw), .psum_bw(psum_bw), .col(col), .row(row),
              .ACT_UNSIGNED(ACT_UNSIGNED)) u_corelet (
        .clk(clk), .reset(reset), .inst(inst), .inst_relu(inst_relu),
        .xmem_q(xmem_q), .pmem_q(pmem_q), .pmem_d(pmem_d),
        .ofifo_valid(ofifo_valid), .sfp_out(sfp_out)
    );
    course_sram #(.WIDTH(bw*row), .ADDR_W(11)) u_xmem (
        .clk(clk), .en(~inst[19]), .we(~inst[18]), .addr(inst[17:7]),
        .wdata(D_xmem), .rdata(xmem_q)
    );
    course_sram #(.WIDTH(psum_bw*col), .ADDR_W(11)) u_pmem (
        .clk(clk), .en(~inst[32]), .we(~inst[31]), .addr(inst[30:20]),
        .wdata(pmem_d), .rdata(pmem_q)
    );

    // The datapath is a fixed 8x8 array of 4-bit operands; psum lanes are at
    // most the verified signed-32 width. Stop simulation on other parameters.
    initial begin
        if (bw != 4 || row != 8 || col != 8 || psum_bw < 4 || psum_bw > 32 || (psum_bw % 4) != 0) begin
            $display("PARAMETER_ERROR core: requires bw=4 row=8 col=8 and psum_bw in 4,8,..,32 (psum SRAM = psum_bw*col bits in 32-bit HW7 banks) (got bw=%0d row=%0d col=%0d psum_bw=%0d)",
                     bw, row, col, psum_bw);
            $finish;
        end
    end
endmodule
