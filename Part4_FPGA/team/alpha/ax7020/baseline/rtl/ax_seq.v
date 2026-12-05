`timescale 1ns/1ps
`default_nettype none

// Hardware replay of hardware/tb/core_tb.v, task run_case, for one case.
//
// One sequencer step = one board clock = one core_tb.v tick. During a step the
// t_* outputs are the testbench-level register values that core_tb.v holds
// before that tick (reset, CEN/WEN/A, acc, l0/execute/load, sfu_relu,
// pmem_write_sel, ...). ax_selftest registers them exactly like the *_q
// always block of core_tb.v; t_rst drives the core reset directly, like the
// testbench's reset reg.
//
// Sticky testbench registers are not re-driven here: A_xmem, A_pmem and
// D_xmem change only on steps where core_tb.v assigns them (t_ax_set,
// t_ap_set, t_dx_set); otherwise ax_selftest keeps the previous value, as the
// testbench does, including across consecutive cases.
//
// Step order (core_tb.v run_case):
//   reset_datapath (10 reset + 2) | 36 activation writes + 2 |
//   9 x kij { reset_datapath | 8 weight writes + 2 | fill_l0(1024,8) 9+2 |
//             load 8 | drain_array | 10 idle | fill_l0(0,36) 37+2 |
//             execute 36 | drain_array | 36 OFIFO->PMEM + 2 |
//             36 x read_pmem (3) }
//   16 x { reset_datapath | 9 PMEM reads with acc + 1 | 2 | write acc 1+2 |
//          read_pmem }
//   16 x { read 1 | sfu_relu 1 | 1 | write ReLU 1+2 | read_pmem } | 2 idle
// drain_array = 1 idle step, then idle steps while array_busy is high, then
// one final idle step. array_busy is sampled in the step that follows the
// edge, which is when core_tb.v tests it. More than DRAIN_LIMIT busy steps
// is a timeout (core_tb.v aborts there); the board counts it and continues.
//
// Checks: k_req asks for one 8-lane comparison during the NEXT step, which is
// where core_tb.v compares (it samples readback/sfp_out right after the edge
// that ends the request step). The golden word index k_gidx is a slot offset:
//   0..323 kernel_psum.txt, 324..339 out.txt, 340..355 relu.txt.
// t_ofifo_chk marks the 36 OFIFO->PMEM steps, each of which requires
// ofifo_valid == 1 in that step (checked before the tick by core_tb.v).
// Plain Verilog-2001.
module ax_seq #(
    parameter integer DRAIN_LIMIT = 128      // core_tb.v drain_array limit
) (
    input  wire        clk,
    input  wire        rst,                   // synchronous, active high
    input  wire        start,                 // one-cycle request, accepted when idle
    input  wire        array_busy,
    output reg         busy,
    output reg         done,                  // set at the end of a run, cleared by start
    output wire        step,                  // this cycle is a core_tb.v tick
    // testbench-level registers for this step
    output reg         t_rst,
    output reg         t_cen_x,
    output reg         t_wen_x,
    output reg         t_ax_set,
    output reg  [10:0] t_ax,
    output reg         t_dx_set,              // D_xmem <= stimulus word t_dx_idx
    output reg  [6:0]  t_dx_idx,              // 0..35 activations, 36 + 8*kij + t weights
    output reg         t_cen_p,
    output reg         t_wen_p,
    output reg         t_ap_set,
    output reg         t_ap_rom,              // A_pmem from acc_addr.txt (stage 6)
    output reg  [10:0] t_ap,
    output wire [7:0]  t_aidx_nxt,            // acc_addr.txt line for the next cycle
    output reg         t_ofifo_rd,
    output reg         t_l0_rd,
    output reg         t_l0_wr,
    output reg         t_execute,
    output reg         t_load,
    output reg         t_acc,
    output reg         t_relu,
    output reg  [1:0]  t_wsel,                // pmem_write_sel
    // check requests and protocol events
    output reg         t_ofifo_chk,
    output reg         t_timeout,
    output reg         k_req,
    output reg  [1:0]  k_kind,                // 0 psum, 1 sfp_out, 2 acc readback, 3 relu readback
    output reg  [8:0]  k_gidx,
    output reg  [8:0]  k_idx                  // core_tb.v compare index (also OFIFO index)
);
    localparam [4:0] PH_IDLE = 5'd0,  PH_RST = 5'd1,  PH_ACTW = 5'd2, PH_WW  = 5'd3,
                     PH_L0W  = 5'd4,  PH_LD  = 5'd5,  PH_DR0  = 5'd6, PH_DRW = 5'd7,
                     PH_GAP  = 5'd8,  PH_L0A = 5'd9,  PH_EX   = 5'd10, PH_OF = 5'd11,
                     PH_RD   = 5'd12, PH_S6  = 5'd13, PH_S7   = 5'd14, PH_END = 5'd15,
                     PH_FIN  = 5'd16;
    localparam [1:0] RET_ACTW = 2'd0, RET_WW = 2'd1, RET_S6 = 2'd2;
    localparam [1:0] K_PSUM = 2'd0, K_SFP = 2'd1, K_ACC = 2'd2, K_RELU = 2'd3;

    reg [4:0] ph;
    reg [5:0] ti;          // step within a phase; read index t in PH_RD
    reg [1:0] rr;          // read_pmem step 0..2
    reg [3:0] kij;
    reg [3:0] oi;          // stage 6/7 output index
    reg [7:0] wc;          // drain wait steps
    reg [7:0] aidx;        // acc_addr.txt line used by this step
    reg [1:0] ret;         // phase after reset_datapath
    reg       dsel;        // 0: drain after load, 1: drain after execute

    wire [8:0] kij36 = {kij, 5'd0} + {3'd0, kij, 2'd0};
    wire [8:0] ptr   = kij36 + {3'd0, ti};          // kij*36 + t
    wire [10:0] res_addr = 11'd512 + {7'd0, oi};    // RESULT_BASE + i
    wire drain_end = !array_busy || (wc == DRAIN_LIMIT);

    assign step = (ph != PH_IDLE) && (ph != PH_FIN);
    assign t_aidx_nxt = (ph == PH_IDLE && start) ? 8'd0 :
                        (ph == PH_S6 && ti <= 6'd8) ? aidx + 8'd1 : aidx;

    always @(*) begin
        t_rst = 1'b0;
        t_cen_x = 1'b1; t_wen_x = 1'b1; t_ax_set = 1'b0; t_ax = 11'd0;
        t_dx_set = 1'b0; t_dx_idx = 7'd0;
        t_cen_p = 1'b1; t_wen_p = 1'b1; t_ap_set = 1'b0; t_ap_rom = 1'b0; t_ap = 11'd0;
        t_ofifo_rd = 1'b0; t_l0_rd = 1'b0; t_l0_wr = 1'b0; t_execute = 1'b0; t_load = 1'b0;
        t_acc = 1'b0; t_relu = 1'b0; t_wsel = 2'd0;
        t_ofifo_chk = 1'b0; t_timeout = 1'b0;
        k_req = 1'b0; k_kind = K_PSUM; k_gidx = 9'd0; k_idx = 9'd0;
        case (ph)
            PH_RST: t_rst = (ti < 6'd10);
            PH_ACTW: begin                       // A_xmem = t; D_xmem = activation[t]
                t_ax_set = 1'b1;
                if (ti < 6'd36) begin
                    t_cen_x = 1'b0; t_wen_x = 1'b0; t_ax = {5'd0, ti};
                    t_dx_set = 1'b1; t_dx_idx = {1'b0, ti};
                end                              // then CEN/WEN = 1, A_xmem = 0 (2 steps)
            end
            PH_WW: begin                         // A_xmem = 1024 + t; D_xmem = weight[kij][t]
                t_ax_set = 1'b1;
                if (ti < 6'd8) begin
                    t_cen_x = 1'b0; t_wen_x = 1'b0; t_ax = 11'd1024 + {5'd0, ti};
                    t_dx_set = 1'b1; t_dx_idx = 7'd36 + {kij, 3'd0} + {1'b0, ti};
                end
            end
            PH_L0W: begin                        // fill_l0(1024, 8)
                if (ti < 6'd8) begin t_cen_x = 1'b0; t_ax_set = 1'b1; t_ax = 11'd1024 + {5'd0, ti}; end
                t_l0_wr = (ti >= 6'd1) && (ti <= 6'd8);
            end
            PH_LD: begin t_load = 1'b1; t_l0_rd = 1'b1; end
            PH_DRW: t_timeout = array_busy && (wc == DRAIN_LIMIT);
            PH_L0A: begin                        // fill_l0(0, 36)
                if (ti < 6'd36) begin t_cen_x = 1'b0; t_ax_set = 1'b1; t_ax = {5'd0, ti}; end
                t_l0_wr = (ti >= 6'd1) && (ti <= 6'd36);
            end
            PH_EX: begin t_execute = 1'b1; t_l0_rd = 1'b1; end
            PH_OF: if (ti < 6'd36) begin         // OFIFO -> PMEM, pmem_write_sel = 0
                t_cen_p = 1'b0; t_wen_p = 1'b0; t_ap_set = 1'b1; t_ap = {2'd0, ptr};
                t_ofifo_rd = 1'b1; t_ofifo_chk = 1'b1; k_idx = ptr;
            end
            PH_RD: begin                         // read_pmem(kij*36 + t), compare kernel_psum
                if (rr == 2'd0) begin t_cen_p = 1'b0; t_ap_set = 1'b1; t_ap = {2'd0, ptr}; end
                if (rr == 2'd1) begin k_req = 1'b1; k_kind = K_PSUM; k_gidx = ptr; k_idx = ptr; end
            end
            PH_S6: begin                         // after reset_datapath; ti = 0..17
                if (ti <= 6'd8) begin t_cen_p = 1'b0; t_ap_set = 1'b1; t_ap_rom = 1'b1; end
                t_acc = (ti >= 6'd1) && (ti <= 6'd9);
                if (ti == 6'd11) begin k_req = 1'b1; k_kind = K_SFP; k_gidx = 9'd324 + {5'd0, oi}; k_idx = {5'd0, oi}; end
                if (ti >= 6'd12 && ti <= 6'd14) t_wsel = 2'd1;
                if (ti == 6'd12) begin t_cen_p = 1'b0; t_wen_p = 1'b0; t_ap_set = 1'b1; t_ap = res_addr; end
                if (ti == 6'd15) begin t_cen_p = 1'b0; t_ap_set = 1'b1; t_ap = res_addr; end
                if (ti == 6'd16) begin k_req = 1'b1; k_kind = K_ACC; k_gidx = 9'd324 + {5'd0, oi}; k_idx = {5'd0, oi}; end
            end
            PH_S7: begin                         // ti = 0..8
                if (ti <= 6'd5) t_wsel = 2'd2;
                if (ti == 6'd0) begin t_cen_p = 1'b0; t_ap_set = 1'b1; t_ap = res_addr; end
                if (ti == 6'd1) t_relu = 1'b1;
                if (ti == 6'd3) begin t_cen_p = 1'b0; t_wen_p = 1'b0; end
                if (ti == 6'd6) begin t_cen_p = 1'b0; t_ap_set = 1'b1; t_ap = res_addr; end
                if (ti == 6'd7) begin k_req = 1'b1; k_kind = K_RELU; k_gidx = 9'd340 + {5'd0, oi}; k_idx = {5'd0, oi}; end
            end
            default: ;                           // PH_DR0, PH_GAP, PH_END: idle controls
        endcase
    end

    always @(posedge clk) begin
        if (rst) begin
            ph <= PH_IDLE; ti <= 6'd0; rr <= 2'd0; kij <= 4'd0; oi <= 4'd0; wc <= 8'd0;
            aidx <= 8'd0; ret <= RET_ACTW; dsel <= 1'b0; busy <= 1'b0; done <= 1'b0;
        end else begin
            aidx <= t_aidx_nxt;
            case (ph)
                PH_IDLE: if (start) begin
                    ph <= PH_RST; ret <= RET_ACTW; ti <= 6'd0; rr <= 2'd0;
                    kij <= 4'd0; oi <= 4'd0; busy <= 1'b1; done <= 1'b0;
                end
                PH_RST: if (ti == 6'd11) begin
                            ti <= 6'd0;
                            ph <= (ret == RET_ACTW) ? PH_ACTW : (ret == RET_WW) ? PH_WW : PH_S6;
                        end else ti <= ti + 6'd1;
                PH_ACTW: if (ti == 6'd37) begin ti <= 6'd0; ret <= RET_WW; ph <= PH_RST; end
                         else ti <= ti + 6'd1;
                PH_WW:   if (ti == 6'd9)  begin ti <= 6'd0; ph <= PH_L0W; end else ti <= ti + 6'd1;
                PH_L0W:  if (ti == 6'd10) begin ti <= 6'd0; ph <= PH_LD; end else ti <= ti + 6'd1;
                PH_LD:   if (ti == 6'd7)  begin ti <= 6'd0; dsel <= 1'b0; ph <= PH_DR0; end
                         else ti <= ti + 6'd1;
                PH_DR0:  begin wc <= 8'd0; ph <= PH_DRW; end
                PH_DRW:  if (drain_end) begin ti <= 6'd0; ph <= dsel ? PH_OF : PH_GAP; end
                         else wc <= wc + 8'd1;
                PH_GAP:  if (ti == 6'd9)  begin ti <= 6'd0; ph <= PH_L0A; end else ti <= ti + 6'd1;
                PH_L0A:  if (ti == 6'd38) begin ti <= 6'd0; ph <= PH_EX; end else ti <= ti + 6'd1;
                PH_EX:   if (ti == 6'd35) begin ti <= 6'd0; dsel <= 1'b1; ph <= PH_DR0; end
                         else ti <= ti + 6'd1;
                PH_OF:   if (ti == 6'd37) begin ti <= 6'd0; rr <= 2'd0; ph <= PH_RD; end
                         else ti <= ti + 6'd1;
                PH_RD:   if (rr == 2'd2) begin
                             rr <= 2'd0;
                             if (ti == 6'd35) begin
                                 ti <= 6'd0; ph <= PH_RST;
                                 if (kij == 4'd8) begin kij <= 4'd0; oi <= 4'd0; ret <= RET_S6; end
                                 else begin kij <= kij + 4'd1; ret <= RET_WW; end
                             end else ti <= ti + 6'd1;
                         end else rr <= rr + 2'd1;
                PH_S6:   if (ti == 6'd17) begin
                             ti <= 6'd0;
                             if (oi == 4'd15) begin oi <= 4'd0; ph <= PH_S7; end
                             else begin oi <= oi + 4'd1; ret <= RET_S6; ph <= PH_RST; end
                         end else ti <= ti + 6'd1;
                PH_S7:   if (ti == 6'd8) begin
                             ti <= 6'd0;
                             if (oi == 4'd15) begin oi <= 4'd0; ph <= PH_END; end
                             else oi <= oi + 4'd1;
                         end else ti <= ti + 6'd1;
                PH_END:  if (ti == 6'd1) begin ti <= 6'd0; ph <= PH_FIN; end else ti <= ti + 6'd1;
                // Two non-step cycles let the selftest's registered event
                // pipeline settle, so every counter is final when done rises.
                PH_FIN:  if (ti == 6'd1) begin ti <= 6'd0; ph <= PH_IDLE; busy <= 1'b0; done <= 1'b1; end
                         else ti <= ti + 6'd1;
                default: ph <= PH_IDLE;
            endcase
        end
    end
endmodule

`default_nettype wire
