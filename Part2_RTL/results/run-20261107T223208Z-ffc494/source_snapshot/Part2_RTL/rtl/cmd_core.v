`timescale 1ns/1ps
// Command-bus core (renamed from core on 2026-11-02; logic unchanged).
// Complete local core hierarchy: cmd_corelet plus the HW7 SRAM behavioral models.
// L1 is one 2048x32 bank; psum is eight 2048x32 banks sharing an address.
// The command interface is local; the 2025 core_tb instruction bus is different.
module cmd_core #(
    parameter integer ACT_UNSIGNED = 0
) (
    input wire clk, rst,
    input wire cmd_valid,
    output wire cmd_ready,
    input wire [3:0] cmd,
    input wire [10:0] cmd_addr, cmd_aux_addr,
    input wire [2:0] cmd_slot,
    input wire [255:0] cmd_data,
    output wire busy, done, error,
    output wire [3:0] error_code,
    output wire rd_valid,
    output wire [255:0] rd_data
);
    wire l1_en, l1_we, psum_en, psum_we;
    wire [10:0] l1_addr, psum_addr;
    wire [31:0] l1_wdata, l1_rdata;
    wire [255:0] psum_wdata, psum_rdata;
    cmd_corelet #(.ACT_UNSIGNED(ACT_UNSIGNED)) u_corelet (
        .clk(clk), .rst(rst), .cmd_valid(cmd_valid), .cmd_ready(cmd_ready),
        .cmd(cmd), .cmd_addr(cmd_addr), .cmd_aux_addr(cmd_aux_addr),
        .cmd_slot(cmd_slot), .cmd_data(cmd_data),
        .busy(busy), .done(done), .error(error), .error_code(error_code),
        .rd_valid(rd_valid), .rd_data(rd_data),
        .l1_en(l1_en), .l1_we(l1_we), .l1_addr(l1_addr),
        .l1_wdata(l1_wdata), .l1_rdata(l1_rdata),
        .psum_en(psum_en), .psum_we(psum_we), .psum_addr(psum_addr),
        .psum_wdata(psum_wdata), .psum_rdata(psum_rdata)
    );
    course_sram #(.WIDTH(32), .ADDR_W(11)) u_l1 (
        .clk(clk), .en(l1_en), .we(l1_we), .addr(l1_addr),
        .wdata(l1_wdata), .rdata(l1_rdata)
    );
    course_sram #(.WIDTH(256), .ADDR_W(11)) u_psum (
        .clk(clk), .en(psum_en), .we(psum_we), .addr(psum_addr),
        .wdata(psum_wdata), .rdata(psum_rdata)
    );
endmodule
