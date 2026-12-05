`timescale 1ns/1ps
`default_nettype none

// Course-template simulation top: the output-stationary corelet plus the
// original HW7 SRAM models.
// The testbench constructs inst[33:0] and registers it before this interface.
// There is deliberately NO second instruction register or command sequencer.
// FPGA synthesis must select corelet, which excludes behavioral SRAMs.
//
// inst[33]    SFU accumulator enable (consumes a preceding PMEM read)
// inst[32:31] PMEM CEN/WEN, active low; inst[30:20] PMEM address
// inst[19:18] XMEM CEN/WEN, active low; inst[17:7]  XMEM address
// inst[6]     OFIFO vector pop
// inst[5:4]   IFIFO push, IFIFO pop (weights for the array's north edge)
// inst[3:2]   L0 pop, L0 push (activations for the array's west edge)
// inst[1]     Execute: one token, pops L0 and IFIFO together
// inst[0]     Weight-stationary kernel load; reserved here, must remain zero
//
// Explicit extensions fill the template's unfinished SFU/writeback sections:
// acc_clear clears all accumulators, sfu_relu registers ReLU of a PMEM read,
// and pmem_write_sel chooses 0=OFIFO, 1=accumulator, 2=registered ReLU.
// psum_shift moves the array's partial sums one row south into OFIFO.
// The normal integration is 8x8 W4A4; psum_bw supports 16 or 32 bits.
module core #(
    parameter bw = 4,
    parameter psum_bw = 32,
    parameter row = 8,
    parameter col = 8,
    parameter FIFO_DEPTH = 16
) (
    input  wire                       clk,
    input  wire                       reset,
    input  wire [33:0]                inst,
    input  wire [bw*row-1:0]          D_xmem,
    input  wire                       acc_clear,
    input  wire                       sfu_relu,
    input  wire [1:0]                 pmem_write_sel,
    input  wire                       psum_shift,
    output wire                       ofifo_valid,
    output wire [psum_bw*col-1:0]     sfp_out,
    output wire [psum_bw*col-1:0]     pmem_out,
    output wire                       array_busy,
    output wire                       l0_ready,
    output wire                       l0_full,
    output wire                       ififo_ready,
    output wire                       ififo_full,
    output wire                       error
);
    localparam PMEM_WIDTH = psum_bw * col;
    localparam PMEM_BANKS = PMEM_WIDTH / 128;

    wire [bw*row-1:0] Q_xmem;
    wire [PMEM_WIDTH-1:0] D_pmem;
    wire pmem_write_ready;
    wire xmem_cen_n;
    wire pmem_cen_n;

    // Reset and the reserved bit inhibit new SRAM requests without
    // changing stored contents. Scratchpad data survives corelet reset.
    assign xmem_cen_n = reset | inst[0] | inst[19];
    // A malformed OFIFO write must not overwrite SRAM with stale/empty data.
    // Legal reads and writes preserve the template's direct signal timing.
    assign pmem_cen_n = reset | inst[0] | inst[32] |
                        (!inst[31] && !pmem_write_ready);

    corelet #(
        .bw(bw), .psum_bw(psum_bw), .row(row), .col(col),
        .FIFO_DEPTH(FIFO_DEPTH)
    ) datapath (
        .clk(clk), .reset(reset), .inst(inst),
        .Q_xmem(Q_xmem), .Q_pmem(pmem_out), .D_pmem(D_pmem),
        .acc_clear(acc_clear), .sfu_relu(sfu_relu),
        .pmem_write_sel(pmem_write_sel), .psum_shift(psum_shift),
        .pmem_write_ready(pmem_write_ready),
        .ofifo_valid(ofifo_valid), .sfp_out(sfp_out),
        .array_busy(array_busy), .l0_ready(l0_ready), .l0_full(l0_full),
        .ififo_ready(ififo_ready), .ififo_full(ififo_full),
        .error(error)
    );

    sram_32b_w2048 xmem (
        .CLK(clk), .D(D_xmem), .Q(Q_xmem),
        .CEN(xmem_cen_n), .WEN(inst[18]), .A(inst[17:7])
    );

    // Parallel width banks share the exact same single-port access controls.
    // 16-bit psums use one 128-bit bank; 32-bit psums use two banks. Bank zero
    // holds the least-significant lanes, preserving output-channel order.
    genvar bank;
    generate
        for (bank = 0; bank < PMEM_BANKS; bank = bank + 1) begin : g_pmem
            sram_128b_w2048 memory (
                .CLK(clk), .D(D_pmem[bank*128 +: 128]),
                .Q(pmem_out[bank*128 +: 128]), .CEN(pmem_cen_n),
                .WEN(inst[31]), .A(inst[30:20])
            );
        end
    endgenerate

    // synthesis translate_off
    initial begin
        if (bw != 4 || row != 8 || col != 8 ||
            (psum_bw != 16 && psum_bw != 32) || FIFO_DEPTH < 1) begin
            $display("ERROR: core requires W4A4 8x8, psum_bw=16/32, FIFO_DEPTH>=1");
            $finish;
        end
    end
    // synthesis translate_on
endmodule

`default_nettype wire
