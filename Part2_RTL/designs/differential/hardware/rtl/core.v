`timescale 1ns/1ps
`default_nettype none

// Course-template simulation top: corelet plus the original HW7 SRAM models.
// The testbench constructs inst[33:0] and registers it before this interface.
// There is deliberately NO second instruction register or command sequencer.
// FPGA synthesis must select corelet, which excludes behavioral SRAMs.
//
// inst[33]    SFU accumulator enable (consumes a preceding PMEM read)
// inst[32:31] PMEM CEN/WEN, active low; inst[30:20] PMEM address
// inst[19:18] XMEM CEN/WEN, active low; inst[17:7]  XMEM address
// inst[6]     OFIFO vector pop
// inst[5:4]   Reserved former IFIFO controls; must remain zero
// inst[3:0]   L0 pop, L0 push, execute, weight load
//
// Explicit extensions fill the template's unfinished SFU/writeback sections:
// acc_clear clears all accumulators, sfu_relu registers ReLU of a PMEM read,
// and pmem_write_sel chooses 0=OFIFO, 1=accumulator, 2=registered ReLU.
// The normal integration is 8x8 W4A4; psum_bw supports 16 or 32 bits.
//
// Differential-input extensions: act_signed, sfu_ofifo, and sfu_shift pass to
// the corelet. pmem_bank selects which psum memory the PMEM access of this
// cycle addresses: 0 the working bank, 1 the dedicated Y0 reference bank.
// These four inputs are tri0 nets, so a testbench written for the W4A4 layer
// that leaves them unconnected still sees them as zero.
module core #(
    parameter bw = 4,
    parameter psum_bw = 32,
    parameter row = 8,
    parameter col = 8,
    parameter FIFO_DEPTH = 64
) (
    input  wire                       clk,
    input  wire                       reset,
    input  wire [33:0]                inst,
    input  wire [bw*row-1:0]          D_xmem,
    input  wire                       acc_clear,
    input  wire                       sfu_relu,
    input  wire [1:0]                 pmem_write_sel,
    input  tri0                       act_signed,
    input  tri0                       sfu_ofifo,
    input  tri0                       sfu_shift,
    input  tri0                       pmem_bank,
    output wire                       ofifo_valid,
    output wire [psum_bw*col-1:0]     sfp_out,
    output wire [psum_bw*col-1:0]     pmem_out,
    output wire                       array_busy,
    output wire                       l0_ready,
    output wire                       l0_full,
    output wire                       error
);
    localparam PMEM_WIDTH = psum_bw * col;
    localparam PMEM_BANKS = PMEM_WIDTH / 128;

    wire [bw*row-1:0] Q_xmem;
    wire [PMEM_WIDTH-1:0] D_pmem;
    wire [PMEM_WIDTH-1:0] work_q;
    wire [PMEM_WIDTH-1:0] y0_q;
    wire pmem_write_ready;
    wire xmem_cen_n;
    wire pmem_cen_n;
    reg  read_bank_q;

    // Reset and invalid reserved bits inhibit new SRAM requests without
    // changing stored contents. Scratchpad data survives corelet reset.
    assign xmem_cen_n = reset | (|inst[5:4]) | inst[19];
    // A malformed OFIFO write must not overwrite SRAM with stale/empty data.
    // Legal reads and writes preserve the template's direct signal timing.
    assign pmem_cen_n = reset | (|inst[5:4]) | inst[32] |
                        (!inst[31] && !pmem_write_ready);

    corelet #(
        .bw(bw), .psum_bw(psum_bw), .row(row), .col(col),
        .FIFO_DEPTH(FIFO_DEPTH)
    ) datapath (
        .clk(clk), .reset(reset), .inst(inst),
        .Q_xmem(Q_xmem), .Q_pmem(pmem_out), .D_pmem(D_pmem),
        .acc_clear(acc_clear), .sfu_relu(sfu_relu),
        .pmem_write_sel(pmem_write_sel),
        .act_signed(act_signed), .sfu_ofifo(sfu_ofifo), .sfu_shift(sfu_shift),
        .pmem_write_ready(pmem_write_ready),
        .ofifo_valid(ofifo_valid), .sfp_out(sfp_out),
        .array_busy(array_busy), .l0_ready(l0_ready), .l0_full(l0_full),
        .error(error)
    );

    sram_32b_w2048 xmem (
        .CLK(clk), .D(D_xmem), .Q(Q_xmem),
        .CEN(xmem_cen_n), .WEN(inst[18]), .A(inst[17:7])
    );

    // Parallel width banks share the exact same single-port access controls.
    // 16-bit psums use one 128-bit bank; 32-bit psums use two banks. Bank zero
    // holds the least-significant lanes, preserving output-channel order.
    // The Y0 reference memory has the same shape and shares address, data,
    // and write enable; only its chip enable differs.
    genvar bank;
    generate
        for (bank = 0; bank < PMEM_BANKS; bank = bank + 1) begin : g_pmem
            sram_128b_w2048 memory (
                .CLK(clk), .D(D_pmem[bank*128 +: 128]),
                .Q(work_q[bank*128 +: 128]), .CEN(pmem_cen_n | pmem_bank),
                .WEN(inst[31]), .A(inst[30:20])
            );
        end
        for (bank = 0; bank < PMEM_BANKS; bank = bank + 1) begin : g_y0mem
            sram_128b_w2048 memory (
                .CLK(clk), .D(D_pmem[bank*128 +: 128]),
                .Q(y0_q[bank*128 +: 128]), .CEN(pmem_cen_n | !pmem_bank),
                .WEN(inst[31]), .A(inst[30:20])
            );
        end
    endgenerate

    // Each memory keeps presenting its own last read. The consumer acts one
    // cycle after a read request, so the data mux follows the memory that the
    // most recent read addressed, not the select of the current cycle.
    assign pmem_out = read_bank_q ? y0_q : work_q;

    always @(posedge clk) begin
        if (reset)
            read_bank_q <= 1'b0;
        else if (!pmem_cen_n && inst[31])
            read_bank_q <= pmem_bank;
    end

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
