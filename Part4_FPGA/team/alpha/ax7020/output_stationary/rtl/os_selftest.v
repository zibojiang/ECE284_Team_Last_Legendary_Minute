`timescale 1ns/1ps
`default_nettype none

// On-board self-test of the output-stationary core (branch output_stationary
// @ 246b858, hardware/rtl/core.v, psum_bw = 32, FIFO_DEPTH = 16).
//
//   os_seq   : replays that branch's hardware/tb/core_tb.v run_case, one tick
//              per clock, in place or tap-wise (selected per run)
//   *_q      : the testbench's registered control stage (inst, D_xmem,
//              acc_clear, sfu_relu, pmem_write_sel, psum_shift); reset is not
//              registered
//   ROMs     : stimulus and golden data from scripts/gen_mem.py, one slot per
//              case, selected by case_q (latched at start)
//   compare  : the same vector comparisons as core_tb.v (8 signed 32-bit lanes
//              each), plus its core error, drain, OFIFO and buffer checks
//
// ROM slots (case c):
//   xin.mem   2048 x 32  : c*256 + [0..71] activation_tile0.txt,
//                          [72..143] activation_tile1.txt,
//                          [144 + 8*kij + t] weight_itile0_otile0_kij<kij>.txt
//   aad.mem   2048 x 11  : c*256 + [0..143] acc_addr.txt
//   gold.mem  2048 x 256 : c*256 + [0..143] kernel_psum.txt, [144..159] out.txt,
//                          [160..175] relu.txt
//   slots.mem    8 x 1   : word c is 1 when slot c holds a case
// Unused words are zero; xin word 255 of slot 0 gives D_xmem = 0 after reset.
//
// D_xmem, A_xmem and A_pmem are sticky like the testbench regs, so
// consecutive runs of one schedule reproduce core_tb.v running those cases
// back to back. A run whose schedule differs from the previous run's starts
// like a new core_tb.v invocation: the sticky registers return to their
// initial values (addresses 0, D_xmem 0).
//
// Counters (cleared by each start): checks and mismatches count 32-bit lanes;
// err_ticks counts non-reset ticks with core error = 1; timeouts counts
// wait_array_idle timeouts; proto counts failed protocol checks (missing OFIFO
// vector, OFIFO not empty after an unload, L0/IFIFO not ready before execute);
// cycles counts ticks.
// first_fail = {1, code[3:0], index[8:0], lane[2:0], cycle[14:0]} for the first
// event: code 1 OFIFO -> PMEM, 2 SFU accumulation (sfp_out), 3 accumulator ->
// PMEM, 4 ReLU -> PMEM, 5 core error, 6 drain timeout, 7 missing OFIFO vector,
// 8 OFIFO not empty, 9 buffers not ready. index is the core_tb.v compare index
// (or the OFIFO write address), cycle the number of ticks completed when the
// event was detected.
// PASS = done, valid slot, 0 mismatches, 0 error ticks, 0 timeouts, 0 protocol
// failures, and checks / cycles equal to the schedule's core_tb.v counts.
// Plain Verilog-2001.
module os_selftest #(
    parameter MEM_DIR = "",                  // directory of the .mem files, with trailing '/'
    parameter integer AUTO_START = 1,        // start one run (case_in, in place) after reset
    parameter integer EXP_CHECKS_IP = 256,   // in place: 32 vector comparisons x 8 lanes
    parameter integer EXP_CYCLES_IP = 1056,
    parameter integer EXP_CHECKS_TW = 1536,  // tap-wise: 192 vector comparisons x 8 lanes
    parameter integer EXP_CYCLES_TW = 2320
) (
    input  wire        clk,
    input  wire        rst,                  // synchronous, active high
    input  wire        start,                // level; a rising edge requests a run
    input  wire [2:0]  case_in,
    input  wire        tapwise_in,           // schedule of the requested run
    output wire        busy,
    output wire        done,
    output wire        pass,
    output wire        fail,
    output reg  [2:0]  case_q,
    output wire        tw_q,                 // schedule of the current / last run
    output reg         slot_ok,
    output reg  [15:0] mismatches,
    output reg  [15:0] checks,
    output reg  [15:0] err_ticks,
    output reg  [15:0] timeouts,
    output reg  [15:0] proto,
    output reg  [15:0] runs,
    output reg  [31:0] cycles,
    output reg  [31:0] first_fail
);
    localparam [1:0] K_SFP = 2'd1;

    // ---------------- ROMs ----------------
    reg [31:0]  xin_rom  [0:2047];
    reg [10:0]  aad_rom  [0:2047];
    reg [255:0] gold_rom [0:2047];
    // One bit per slot, read with the requested case as address (Vivado 2018.3
    // ignores $readmemb into an array that is only read at constant addresses).
    reg         slot_rom [0:7];
    initial begin
        $readmemb({MEM_DIR, "xin.mem"}, xin_rom);
        $readmemb({MEM_DIR, "aad.mem"}, aad_rom);
        $readmemb({MEM_DIR, "gold.mem"}, gold_rom);
        $readmemb({MEM_DIR, "slots.mem"}, slot_rom);
    end

    // ---------------- start request ----------------
    reg start_d, auto_pending, tw_last;
    wire start_req = (start && !start_d) || auto_pending;
    wire go = start_req && !busy;
    wire tw_req = auto_pending ? 1'b0 : tapwise_in;
    wire reinit = go && (tw_req != tw_last);    // schedule change: new core_tb.v invocation
    always @(posedge clk) begin
        if (rst) begin
            start_d <= 1'b1;                 // a level held through reset is not an edge
            auto_pending <= (AUTO_START != 0);
            case_q <= 3'd0;
            slot_ok <= 1'b0;
            tw_last <= 1'b0;
        end else begin
            start_d <= start;
            if (go) begin
                auto_pending <= 1'b0;
                case_q <= case_in;
                slot_ok <= slot_rom[case_in];
                tw_last <= tw_req;
            end
        end
    end

    // ---------------- sequencer ----------------
    wire step, t_rst, t_cen_x, t_wen_x, t_ax_set, t_dx_set, t_cen_p, t_wen_p, t_ap_set, t_ap_rom;
    wire t_ofifo_rd, t_ififo_wr, t_ififo_rd, t_l0_rd, t_l0_wr, t_execute, t_acc, t_aclr, t_relu, t_shift;
    wire t_ofifo_chk, t_empty_chk, t_buf_chk, t_timeout, k_req;
    wire [10:0] t_ax, t_ap;
    wire [7:0] t_dx_idx, t_aidx_nxt, k_gidx;
    wire [1:0] t_wsel, k_kind;
    wire [8:0] k_idx;
    wire ofifo_valid, array_busy, core_error, l0_ready, ififo_ready;
    wire [255:0] sfp_out, pmem_out;

    os_seq u_seq (
        .clk(clk), .rst(rst), .start(go), .tapwise_in(tw_req), .array_busy(array_busy),
        .busy(busy), .done(done), .tw(tw_q), .step(step),
        .t_rst(t_rst), .t_cen_x(t_cen_x), .t_wen_x(t_wen_x), .t_ax_set(t_ax_set), .t_ax(t_ax),
        .t_dx_set(t_dx_set), .t_dx_idx(t_dx_idx),
        .t_cen_p(t_cen_p), .t_wen_p(t_wen_p), .t_ap_set(t_ap_set), .t_ap_rom(t_ap_rom), .t_ap(t_ap),
        .t_aidx_nxt(t_aidx_nxt),
        .t_ofifo_rd(t_ofifo_rd), .t_ififo_wr(t_ififo_wr), .t_ififo_rd(t_ififo_rd),
        .t_l0_rd(t_l0_rd), .t_l0_wr(t_l0_wr), .t_execute(t_execute),
        .t_acc(t_acc), .t_aclr(t_aclr), .t_relu(t_relu), .t_wsel(t_wsel), .t_shift(t_shift),
        .t_ofifo_chk(t_ofifo_chk), .t_empty_chk(t_empty_chk), .t_buf_chk(t_buf_chk),
        .t_timeout(t_timeout),
        .k_req(k_req), .k_kind(k_kind), .k_gidx(k_gidx), .k_idx(k_idx)
    );

    // ---------------- acc_addr.txt (stage 6 A_pmem) ----------------
    // Addressed with the sequencer's next index so that aad_q always equals
    // aad_rom[case_q, aidx] during the step that uses it.
    reg [10:0] aad_q;
    always @(posedge clk) aad_q <= aad_rom[{case_q, t_aidx_nxt}];

    // ---------------- registered control stage -> core ----------------
    // Reset value = core_tb.v initial values: CEN/WEN = 1, addresses 0, rest 0.
    localparam [33:0] INST_INIT = {1'b0, 1'b1, 1'b1, 11'd0, 1'b1, 1'b1, 11'd0, 7'd0};
    reg [33:0] inst_q;
    reg        aclr_q, relu_q, shift_q;
    reg [1:0]  wsel_q;
    always @(posedge clk) begin
        if (rst) begin
            inst_q <= INST_INIT;
            aclr_q <= 1'b0; relu_q <= 1'b0; wsel_q <= 2'd0; shift_q <= 1'b0;
        end else begin
            inst_q[33] <= t_acc;
            inst_q[32] <= t_cen_p;
            inst_q[31] <= t_wen_p;
            if (reinit)        inst_q[30:20] <= 11'd0;
            else if (t_ap_set) inst_q[30:20] <= t_ap_rom ? aad_q : t_ap;
            inst_q[19] <= t_cen_x;
            inst_q[18] <= t_wen_x;
            if (reinit)        inst_q[17:7] <= 11'd0;
            else if (t_ax_set) inst_q[17:7] <= t_ax;
            inst_q[6] <= t_ofifo_rd;
            inst_q[5] <= t_ififo_wr;
            inst_q[4] <= t_ififo_rd;
            inst_q[3] <= t_l0_rd;
            inst_q[2] <= t_l0_wr;
            inst_q[1] <= t_execute;
            inst_q[0] <= 1'b0;               // weight-stationary load: reserved, always zero
            aclr_q  <= t_aclr;
            relu_q  <= t_relu;
            wsel_q  <= t_wsel;
            shift_q <= t_shift;
        end
    end

    // D_xmem: synchronous ROM read; the address is held between loads.
    localparam [10:0] XIN_ZERO = {3'd0, 8'd255};
    reg  [10:0] xa_hold;
    wire [10:0] xa_now = (rst || reinit) ? XIN_ZERO : (t_dx_set ? {case_q, t_dx_idx} : xa_hold);
    reg  [31:0] dx_q;
    always @(posedge clk) begin
        xa_hold <= xa_now;
        dx_q <= xin_rom[xa_now];
    end

    core #(.bw(4), .psum_bw(32), .row(8), .col(8), .FIFO_DEPTH(16)) u_core (
        .clk(clk), .reset(rst | t_rst), .inst(inst_q), .D_xmem(dx_q),
        .acc_clear(aclr_q), .sfu_relu(relu_q), .pmem_write_sel(wsel_q), .psum_shift(shift_q),
        .ofifo_valid(ofifo_valid), .sfp_out(sfp_out), .pmem_out(pmem_out),
        .array_busy(array_busy), .l0_ready(l0_ready), .l0_full(),
        .ififo_ready(ififo_ready), .ififo_full(), .error(core_error)
    );

    // ---------------- compare ----------------
    // The golden word is read with the request and compared in the next step,
    // the step in which core_tb.v compares. sfp_out is observed for the stage 6
    // accumulation check, pmem_out (SRAM readback) for every other check.
    reg [255:0] gold_q;
    reg        c_req;
    reg [1:0]  c_kind;
    reg [8:0]  c_idx;
    always @(posedge clk) begin
        gold_q <= gold_rom[{case_q, k_gidx}];
        c_kind <= k_kind;
        c_idx  <= k_idx;
        c_req  <= rst ? 1'b0 : k_req;
    end
    wire [255:0] observed = (c_kind == K_SFP) ? sfp_out : pmem_out;
    wire [7:0] lane_bad;
    genvar lane;
    generate
        for (lane = 0; lane < 8; lane = lane + 1) begin : g_lane
            assign lane_bad[lane] = c_req && (observed[32*lane +: 32] != gold_q[32*lane +: 32]);
        end
    endgenerate

    // Testbench checks after each tick: core error outside reset.
    reg step_d, rst_d;
    always @(posedge clk) begin
        step_d <= rst ? 1'b0 : step;
        rst_d  <= t_rst;
    end
    wire e_err = step_d && !rst_d && core_error;
    wire e_ofm = t_ofifo_chk && !ofifo_valid;
    wire e_emp = t_empty_chk && ofifo_valid;
    wire e_buf = t_buf_chk && !(l0_ready && ififo_ready);

    // Events are registered once before counting (timing), then accumulated.
    reg        p_req, p_err, p_tmo, p_ofm, p_emp, p_buf;
    reg [7:0]  p_bad;
    reg [1:0]  p_kind;
    reg [8:0]  p_idx;
    reg [14:0] p_cyc;
    always @(posedge clk) begin
        if (rst) begin
            p_req <= 1'b0; p_err <= 1'b0; p_tmo <= 1'b0; p_ofm <= 1'b0; p_emp <= 1'b0; p_buf <= 1'b0;
            p_bad <= 8'd0;
        end else begin
            p_req <= c_req; p_err <= e_err; p_tmo <= t_timeout; p_ofm <= e_ofm; p_emp <= e_emp;
            p_buf <= e_buf; p_bad <= lane_bad;
        end
        p_kind <= c_kind;
        p_idx  <= t_ofifo_chk ? k_idx : c_idx;
        p_cyc  <= cycles[14:0];
    end

    wire [3:0] n_bad = {3'd0, p_bad[0]} + {3'd0, p_bad[1]} + {3'd0, p_bad[2]} + {3'd0, p_bad[3]} +
                       {3'd0, p_bad[4]} + {3'd0, p_bad[5]} + {3'd0, p_bad[6]} + {3'd0, p_bad[7]};
    wire [1:0] n_proto = {1'b0, p_ofm} + {1'b0, p_emp} + {1'b0, p_buf};
    wire [3:0] p_code = {2'b00, p_kind} + 4'd1;   // compare kinds 0..3 -> codes 1..4
    reg [2:0] bad_lane;                            // lowest mismatching lane
    integer b;
    always @(*) begin
        bad_lane = 3'd0;
        for (b = 7; b >= 0; b = b - 1)
            if (p_bad[b]) bad_lane = b[2:0];
    end

    reg done_d;
    always @(posedge clk) begin
        if (rst || go) begin
            mismatches <= 16'd0; checks <= 16'd0; err_ticks <= 16'd0; timeouts <= 16'd0;
            proto <= 16'd0; cycles <= 32'd0; first_fail <= 32'd0;
        end else begin
            if (p_req) checks <= checks + 16'd8;
            mismatches <= mismatches + {12'd0, n_bad};
            if (p_err) err_ticks <= err_ticks + 16'd1;
            if (p_tmo) timeouts <= timeouts + 16'd1;
            proto <= proto + {14'd0, n_proto};
            if (step) cycles <= cycles + 32'd1;
            if (!first_fail[31]) begin
                if (|p_bad)
                    first_fail <= {1'b1, p_code, p_idx, bad_lane, p_cyc};
                else if (p_err)
                    first_fail <= {1'b1, 4'd5, 9'd0, 3'd0, p_cyc};
                else if (p_tmo)
                    first_fail <= {1'b1, 4'd6, 9'd0, 3'd0, p_cyc};
                else if (p_ofm)
                    first_fail <= {1'b1, 4'd7, p_idx, 3'd0, p_cyc};
                else if (p_emp)
                    first_fail <= {1'b1, 4'd8, 9'd0, 3'd0, p_cyc};
                else if (p_buf)
                    first_fail <= {1'b1, 4'd9, 9'd0, 3'd0, p_cyc};
            end
        end
        if (rst) begin
            runs <= 16'd0; done_d <= 1'b0;
        end else begin
            done_d <= done;
            if (done && !done_d) runs <= runs + 16'd1;
        end
    end

    wire [15:0] exp_checks = tw_q ? EXP_CHECKS_TW : EXP_CHECKS_IP;
    wire [31:0] exp_cycles = tw_q ? EXP_CYCLES_TW : EXP_CYCLES_IP;
    assign pass = done && slot_ok && (mismatches == 16'd0) && (err_ticks == 16'd0) &&
                  (timeouts == 16'd0) && (proto == 16'd0) &&
                  (checks == exp_checks) && (cycles == exp_cycles);
    assign fail = done && !pass;
endmodule

`default_nettype wire
