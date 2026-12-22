`timescale 1ns/1ps
// Alpha3 PL self-test: hardware replay of the Part3 template TB around the
// unmodified Part2 `core` (corelet + xmem/pmem SRAMs).
//   a3_seq     : TB step sequence (one step per cycle)
//   inst_q     : the TB's *_q register stage (inst, inst_relu, D_xmem)
//   ROMs       : stimulus (xin, aad) and golden (fin, acc, kij) from gen_mem.py,
//                three samples per ROM, selected by `sample` (latched at start)
//   compare    : the same checks as core_tb.v, one cycle after the step that
//                requests them (registered golden read), counted in hardware.
// PASS = done, no mismatch, no OFIFO watchdog and the check count of core_tb.v
// (420 with check_intermediate, 64 without). `cycles` counts TB steps, i.e. the
// posedges core_tb.v reports as CORE_TB_CYCLES total.
// Plain Verilog-2001.
module a3_selftest #(
    parameter MEM_DIR = "",            // directory of the .mem files, with trailing '/'
    parameter integer AUTO_START = 1   // start one run (sample_in, inter_in) after reset
) (
    input  wire clk,
    input  wire rst,                   // synchronous, active high (reset synchronizer)
    input  wire start,                 // level; a rising edge requests a run
    input  wire [1:0] sample_in,       // 0..2 (3 is clamped to 2)
    input  wire inter_in,              // 1 = +check_intermediate
    output wire busy,
    output wire done,
    output wire pass,
    output wire fail,
    output reg  [1:0] sample,
    output wire inter,
    output reg  [15:0] mismatches,
    output reg  [15:0] checks,
    output reg  [15:0] wd_count,
    output reg  [15:0] runs,
    output reg  [31:0] cycles,
    output reg  [31:0] first_fail      // {1, raw, finr, fin, acc, 18'b0, idx[8:0]}
);
    // ---------------- ROMs ----------------
    reg [31:0]  xin_rom [0:383];
    reg [10:0]  aad_rom [0:767];
    reg [255:0] fin_rom [0:63];
    reg [255:0] acc_rom [0:63];
    reg [255:0] kij_rom [0:1023];
    initial begin
        $readmemb({MEM_DIR, "xin.mem"}, xin_rom);
        $readmemb({MEM_DIR, "aad.mem"}, aad_rom);
        $readmemb({MEM_DIR, "fin.mem"}, fin_rom);
        $readmemb({MEM_DIR, "acc.mem"}, acc_rom);
        $readmemb({MEM_DIR, "kij.mem"}, kij_rom);
    end

    // ---------------- start request ----------------
    reg start_d, auto_pending;
    wire start_req = (start && !start_d) || auto_pending;
    wire go = start_req && !busy;
    always @(posedge clk) begin
        if (rst) begin
            start_d <= 1'b1;               // a level held through reset is not an edge
            auto_pending <= (AUTO_START != 0);
            sample <= 2'd0;
        end else begin
            start_d <= start;
            if (go) begin
                auto_pending <= 1'b0;
                sample <= (sample_in == 2'd3) ? 2'd2 : sample_in;
            end
        end
    end

    // ---------------- sequencer ----------------
    wire step, t_rst, t_xcen, t_xwen, t_pcen, t_pwen, t_pa_rom;
    wire t_ofrd, t_l0rd, t_l0wr, t_exe, t_ld, t_acc, t_relu;
    wire [10:0] t_xa, t_pa;
    wire [6:0] t_xidx;
    wire [7:0] t_aidx;
    wire k_raw, k_finr, k_fin, k_acc, wd_err;
    wire [8:0] k_idx;
    wire ofifo_valid;
    wire [255:0] sfp_out;

    a3_seq u_seq (
        .clk(clk), .rst(rst), .start(go), .inter_in(inter_in), .ofifo_valid(ofifo_valid),
        .busy(busy), .done(done), .inter(inter), .step(step),
        .t_rst(t_rst), .t_xcen(t_xcen), .t_xwen(t_xwen), .t_xa(t_xa), .t_xidx(t_xidx),
        .t_pcen(t_pcen), .t_pwen(t_pwen), .t_pa_rom(t_pa_rom), .t_pa(t_pa), .t_aidx(t_aidx),
        .t_ofrd(t_ofrd), .t_l0rd(t_l0rd), .t_l0wr(t_l0wr), .t_exe(t_exe), .t_ld(t_ld),
        .t_acc(t_acc), .t_relu(t_relu),
        .k_raw(k_raw), .k_finr(k_finr), .k_fin(k_fin), .k_acc(k_acc), .k_idx(k_idx),
        .wd_err(wd_err)
    );

    // ---------------- TB *_q stage -> core ----------------
    // idle: acc=0, CEN/WEN_pmem=1, A_pmem=0, CEN/WEN_xmem=1, A_xmem=0, rest 0
    localparam [33:0] INST_IDLE = {1'b0, 1'b1, 1'b1, 11'd0, 1'b1, 1'b1, 11'd0, 7'd0};
    reg [33:0] inst_q;
    reg relu_q;
    reg [31:0] dx_q;
    wire [10:0] pa_now = t_pa_rom ? aad_rom[{sample, t_aidx}] : t_pa;
    always @(posedge clk) begin
        if (rst) begin
            inst_q <= INST_IDLE;
            relu_q <= 1'b0;
        end else begin
            inst_q <= {t_acc, t_pcen, t_pwen, pa_now, t_xcen, t_xwen, t_xa,
                       t_ofrd, 1'b0, 1'b0, t_l0rd, t_l0wr, t_exe, t_ld};
            relu_q <= t_relu;
        end
        dx_q <= xin_rom[{sample, t_xidx}];
    end

    core #(.bw(4), .psum_bw(32), .col(8), .row(8)) u_core (
        .clk(clk), .reset(rst | t_rst), .inst(inst_q), .inst_relu(relu_q),
        .D_xmem(dx_q), .ofifo_valid(ofifo_valid), .sfp_out(sfp_out)
    );

    // ---------------- compare ----------------
    // Golden words are read with the request (registered ROM read) and compared
    // with sfp_out in the next cycle, which is the cycle core_tb.v compares in.
    wire [9:0] kij_base = {sample, 8'd0} + {sample, 6'd0} + {sample, 2'd0};  // sample*324
    reg [255:0] kij_q, fin_q, acc_q;
    reg c_raw, c_finr, c_fin, c_acc;
    reg [8:0] c_idx;
    always @(posedge clk) begin
        kij_q <= kij_rom[kij_base + k_idx];
        fin_q <= fin_rom[{sample, k_idx[3:0]}];
        acc_q <= acc_rom[{sample, k_idx[3:0]}];
        c_idx <= k_idx;
        if (rst) begin
            c_raw <= 1'b0; c_finr <= 1'b0; c_fin <= 1'b0; c_acc <= 1'b0;
        end else begin
            c_raw <= k_raw; c_finr <= k_finr; c_fin <= k_fin; c_acc <= k_acc;
        end
    end

    wire [255:0] sfp_relu;
    genvar lane;
    generate
        for (lane = 0; lane < 8; lane = lane + 1) begin: g_relu
            assign sfp_relu[32*lane +: 32] = sfp_out[32*lane + 31] ? 32'd0 : sfp_out[32*lane +: 32];
        end
    endgenerate
    wire e_raw  = c_raw  && (sfp_out  != kij_q);
    wire e_finr = c_finr && (sfp_relu != fin_q);
    wire e_fin  = c_fin  && (sfp_out  != fin_q);
    wire e_acc  = c_acc  && (sfp_out  != acc_q);
    wire e_any  = e_raw || e_finr || e_fin || e_acc;

    reg done_d;
    always @(posedge clk) begin
        if (rst || go) begin
            mismatches <= 16'd0; checks <= 16'd0; wd_count <= 16'd0;
            cycles <= 32'd0; first_fail <= 32'd0;
        end else begin
            checks <= checks + c_raw + c_finr + c_fin + c_acc;
            mismatches <= mismatches + e_raw + e_finr + e_fin + e_acc;
            if (wd_err) wd_count <= wd_count + 16'd1;
            if (step) cycles <= cycles + 32'd1;
            if (e_any && !first_fail[31])
                first_fail <= {1'b1, e_raw, e_finr, e_fin, e_acc, 18'd0, c_idx};
        end
        if (rst) begin
            runs <= 16'd0; done_d <= 1'b0;
        end else begin
            done_d <= done;
            if (done && !done_d) runs <= runs + 16'd1;
        end
    end

    wire [15:0] exp_checks = inter ? 16'd420 : 16'd64;
    assign pass = done && (mismatches == 16'd0) && (wd_count == 16'd0) && (checks == exp_checks);
    assign fail = done && !pass;
endmodule
