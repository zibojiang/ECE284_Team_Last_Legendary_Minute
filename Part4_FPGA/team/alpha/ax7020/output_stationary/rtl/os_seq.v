`timescale 1ns/1ps
`default_nettype none

// Hardware replay of the output-stationary hardware/tb/core_tb.v (branch
// output_stationary @ 246b858), task run_case, for one case and one schedule.
//
// One sequencer step = one board clock = one core_tb.v tick. During a step the
// t_* outputs are the testbench-level register values that core_tb.v holds
// before that tick. os_selftest registers them like the *_q always block of
// core_tb.v; t_rst drives the core reset directly, like the testbench's reset
// reg. A_xmem, A_pmem and D_xmem are sticky (t_ax_set, t_ap_set, t_dx_set).
//
// Step order (tw = tap-wise schedule, latched at start):
//   reset_datapath (10 reset + 2)
//   2 x tile { 72 activation writes (A = 72*tile + t) + 2 }
//   9 x kij  { 8 weight writes (A = 1024 + 8*kij + t) + 2 }
//   2 x tile { 9 x kij {
//                 fill_buffer(1024 + 8*kij, 8, IFIFO) 9 + 2 |
//                 fill_buffer(72*tile + 8*kij, 8, L0) 9 + 2 |
//                 execute 8 (execute, l0_rd, ififo_rd) |
//                 tw: unload_tile(16*kij + 8*tile) | 8 x read_pmem, compare kernel_psum }
//              !tw: unload_tile(512 + 8*tile) | 8 x read_pmem, compare out.txt }
//   tw: 16 x { acc_clear 1 | 9 PMEM reads from acc_addr.txt with acc + 1 | 2 |
//              compare sfp_out | write accumulator 1 + 2 | read_pmem, compare }
//   16 x { ReLU read 1 | sfu_relu 1 | 1 | write ReLU 1 + 2 | read_pmem, compare }
//   2 idle
// unload_tile = wait_array_idle (1 idle step, idle steps while array_busy,
// 1 final step) | psum_shift 8 + 1 | 8 OFIFO -> PMEM writes (A = base+7-t) | 2.
//
// Checks: k_req asks for one 8-lane comparison during the NEXT step, which is
// where core_tb.v compares. Golden word index k_gidx within a case slot:
//   0..143 kernel_psum.txt, 144..159 out.txt, 160..175 relu.txt.
// Protocol checks, made in the step before whose tick core_tb.v checks:
//   t_ofifo_chk : ofifo_valid must be 1 (each OFIFO -> PMEM step)
//   t_empty_chk : ofifo_valid must be 0 (2 steps after the OFIFO reads)
//   t_buf_chk   : l0_ready and ififo_ready must be 1 (first execute step)
// Plain Verilog-2001.
module os_seq #(
    parameter integer DRAIN_LIMIT = 128      // core_tb.v wait_array_idle limit
) (
    input  wire        clk,
    input  wire        rst,                   // synchronous, active high
    input  wire        start,                 // one-cycle request, accepted when idle
    input  wire        tapwise_in,            // schedule for the requested run
    input  wire        array_busy,
    output reg         busy,
    output reg         done,                  // set at the end of a run, cleared by start
    output reg         tw,                    // schedule of the current / last run
    output wire        step,                  // this cycle is a core_tb.v tick
    // testbench-level registers for this step
    output reg         t_rst,
    output reg         t_cen_x,
    output reg         t_wen_x,
    output reg         t_ax_set,
    output reg  [10:0] t_ax,
    output reg         t_dx_set,              // D_xmem <= stimulus word t_dx_idx
    output reg  [7:0]  t_dx_idx,              // 0..143 activations, 144 + 8*kij + t weights
    output reg         t_cen_p,
    output reg         t_wen_p,
    output reg         t_ap_set,
    output reg         t_ap_rom,              // A_pmem from acc_addr.txt (stage 6)
    output reg  [10:0] t_ap,
    output wire [7:0]  t_aidx_nxt,            // acc_addr.txt line for the next cycle
    output reg         t_ofifo_rd,
    output reg         t_ififo_wr,
    output reg         t_ififo_rd,
    output reg         t_l0_rd,
    output reg         t_l0_wr,
    output reg         t_execute,
    output reg         t_acc,
    output reg         t_aclr,
    output reg         t_relu,
    output reg  [1:0]  t_wsel,                // pmem_write_sel
    output reg         t_shift,               // psum_shift
    // check requests and protocol events
    output reg         t_ofifo_chk,
    output reg         t_empty_chk,
    output reg         t_buf_chk,
    output reg         t_timeout,
    output reg         k_req,
    output reg  [1:0]  k_kind,                // 0 OFIFO -> PMEM, 1 sfp_out, 2 acc readback, 3 relu readback
    output reg  [7:0]  k_gidx,
    output reg  [8:0]  k_idx                  // core_tb.v compare index (or OFIFO address)
);
    localparam [4:0] PH_IDLE = 5'd0,  PH_RST = 5'd1,  PH_ACT = 5'd2,  PH_WW  = 5'd3,
                     PH_FW   = 5'd4,  PH_FA  = 5'd5,  PH_EX  = 5'd6,  PH_DR0 = 5'd7,
                     PH_DRW  = 5'd8,  PH_SH  = 5'd9,  PH_OF  = 5'd10, PH_OG  = 5'd11,
                     PH_RD   = 5'd12, PH_S6  = 5'd13, PH_S7  = 5'd14, PH_END = 5'd15,
                     PH_FIN  = 5'd16;
    localparam [1:0] K_OF = 2'd0, K_SFP = 2'd1, K_ACC = 2'd2, K_RELU = 2'd3;
    localparam [7:0] G_OUT = 8'd144, G_RELU = 8'd160;

    reg [4:0] ph;
    reg [6:0] ti;          // step within a phase; read index t in PH_RD
    reg [1:0] rr;          // read_pmem step 0..2
    reg [3:0] kij;
    reg       tl;          // pixel tile
    reg [3:0] oi;          // stage 6/7 output index
    reg [7:0] wc;          // drain wait steps
    reg [7:0] aidx;        // acc_addr.txt line used by this step

    wire [7:0]  kij8   = {1'b0, kij, 3'd0};                 // 8*kij
    wire [7:0]  kij16  = {kij, 4'd0};                       // 16*kij
    wire [7:0]  tile72 = tl ? 8'd72 : 8'd0;
    wire [7:0]  tile8  = {4'd0, tl, 3'd0};
    // unload / readback base: tap-wise 16*kij + 8*tile, in place 512 + 8*tile
    wire [10:0] ubase  = tw ? {3'd0, kij16 + tile8} : (11'd512 + {3'd0, tile8});
    wire [7:0]  ti8    = {1'b0, ti};
    wire [10:0] res_addr = 11'd512 + {7'd0, oi};
    wire drain_end = !array_busy || (wc == DRAIN_LIMIT);

    assign step = (ph != PH_IDLE) && (ph != PH_FIN);
    assign t_aidx_nxt = (ph == PH_IDLE && start) ? 8'd0 :
                        (ph == PH_S6 && ti >= 7'd1 && ti <= 7'd9) ? aidx + 8'd1 : aidx;

    always @(*) begin
        t_rst = 1'b0;
        t_cen_x = 1'b1; t_wen_x = 1'b1; t_ax_set = 1'b0; t_ax = 11'd0;
        t_dx_set = 1'b0; t_dx_idx = 8'd0;
        t_cen_p = 1'b1; t_wen_p = 1'b1; t_ap_set = 1'b0; t_ap_rom = 1'b0; t_ap = 11'd0;
        t_ofifo_rd = 1'b0; t_ififo_wr = 1'b0; t_ififo_rd = 1'b0; t_l0_rd = 1'b0; t_l0_wr = 1'b0;
        t_execute = 1'b0; t_acc = 1'b0; t_aclr = 1'b0; t_relu = 1'b0; t_wsel = 2'd0; t_shift = 1'b0;
        t_ofifo_chk = 1'b0; t_empty_chk = 1'b0; t_buf_chk = 1'b0; t_timeout = 1'b0;
        k_req = 1'b0; k_kind = K_OF; k_gidx = 8'd0; k_idx = 9'd0;
        case (ph)
            PH_RST: t_rst = (ti < 7'd10);
            PH_ACT: begin                        // A_xmem = 72*tile + t; then A_xmem = 0 (2 steps)
                t_ax_set = 1'b1;
                if (ti < 7'd72) begin
                    t_cen_x = 1'b0; t_wen_x = 1'b0; t_ax = {3'd0, tile72 + ti8};
                    t_dx_set = 1'b1; t_dx_idx = tile72 + ti8;
                end
            end
            PH_WW: begin                         // A_xmem = 1024 + 8*kij + t; then A_xmem = 0
                t_ax_set = 1'b1;
                if (ti < 7'd8) begin
                    t_cen_x = 1'b0; t_wen_x = 1'b0; t_ax = 11'd1024 + {3'd0, kij8 + ti8};
                    t_dx_set = 1'b1; t_dx_idx = 8'd144 + kij8 + ti8;
                end
            end
            PH_FW: begin                         // fill_buffer(1024 + 8*kij, 8, IFIFO)
                if (ti <= 7'd8) t_cen_x = (ti == 7'd8);
                if (ti < 7'd8) begin t_ax_set = 1'b1; t_ax = 11'd1024 + {3'd0, kij8 + ti8}; end
                t_ififo_wr = (ti >= 7'd1) && (ti <= 7'd8);
            end
            PH_FA: begin                         // fill_buffer(72*tile + 8*kij, 8, L0)
                if (ti <= 7'd8) t_cen_x = (ti == 7'd8);
                if (ti < 7'd8) begin t_ax_set = 1'b1; t_ax = {3'd0, tile72 + kij8 + ti8}; end
                t_l0_wr = (ti >= 7'd1) && (ti <= 7'd8);
            end
            PH_EX: begin
                t_execute = 1'b1; t_l0_rd = 1'b1; t_ififo_rd = 1'b1;
                t_buf_chk = (ti == 7'd0);
            end
            PH_DRW: t_timeout = array_busy && (wc == DRAIN_LIMIT);
            PH_SH: t_shift = (ti < 7'd8);
            PH_OF: begin                         // OFIFO -> PMEM, pmem_write_sel = 0
                t_cen_p = 1'b0; t_wen_p = 1'b0; t_ap_set = 1'b1; t_ap = ubase + 11'd7 - {4'd0, ti};
                t_ofifo_rd = 1'b1; t_ofifo_chk = 1'b1; k_idx = t_ap[8:0];
            end
            PH_RD: begin                         // read_pmem(ubase + t), compare
                if (rr == 2'd0) begin
                    t_cen_p = 1'b0; t_ap_set = 1'b1; t_ap = ubase + {4'd0, ti};
                    t_empty_chk = (ti == 7'd0);
                end
                if (rr == 2'd1) begin
                    k_req = 1'b1; k_kind = K_OF;
                    k_gidx = tw ? (kij16 + tile8 + ti8) : (G_OUT + tile8 + ti8);
                    k_idx  = tw ? {1'b0, kij16 + tile8 + ti8} : {1'b0, tile8 + ti8};
                end
            end
            PH_S6: begin                         // tap-wise only; ti = 0..18
                t_aclr = (ti == 7'd0);
                if (ti >= 7'd1 && ti <= 7'd9) begin t_cen_p = 1'b0; t_ap_set = 1'b1; t_ap_rom = 1'b1; end
                t_acc = (ti >= 7'd2) && (ti <= 7'd10);
                if (ti == 7'd12) begin k_req = 1'b1; k_kind = K_SFP; k_gidx = G_OUT + {4'd0, oi}; k_idx = {5'd0, oi}; end
                if (ti >= 7'd13 && ti <= 7'd15) t_wsel = 2'd1;
                if (ti == 7'd13) begin t_cen_p = 1'b0; t_wen_p = 1'b0; t_ap_set = 1'b1; t_ap = res_addr; end
                if (ti == 7'd16) begin t_cen_p = 1'b0; t_ap_set = 1'b1; t_ap = res_addr; end
                if (ti == 7'd17) begin k_req = 1'b1; k_kind = K_ACC; k_gidx = G_OUT + {4'd0, oi}; k_idx = {5'd0, oi}; end
            end
            PH_S7: begin                         // ti = 0..8
                if (ti <= 7'd5) t_wsel = 2'd2;
                if (ti == 7'd0) begin t_cen_p = 1'b0; t_ap_set = 1'b1; t_ap = res_addr; end
                if (ti == 7'd1) t_relu = 1'b1;
                if (ti == 7'd3) begin t_cen_p = 1'b0; t_wen_p = 1'b0; end
                if (ti == 7'd6) begin t_cen_p = 1'b0; t_ap_set = 1'b1; t_ap = res_addr; end
                if (ti == 7'd7) begin k_req = 1'b1; k_kind = K_RELU; k_gidx = G_RELU + {4'd0, oi}; k_idx = {5'd0, oi}; end
            end
            default: ;                           // PH_DR0, PH_OG, PH_END: idle controls
        endcase
    end

    always @(posedge clk) begin
        if (rst) begin
            ph <= PH_IDLE; ti <= 7'd0; rr <= 2'd0; kij <= 4'd0; tl <= 1'b0; oi <= 4'd0; wc <= 8'd0;
            aidx <= 8'd0; busy <= 1'b0; done <= 1'b0; tw <= 1'b0;
        end else begin
            aidx <= t_aidx_nxt;
            case (ph)
                PH_IDLE: if (start) begin
                    ph <= PH_RST; ti <= 7'd0; rr <= 2'd0; kij <= 4'd0; tl <= 1'b0; oi <= 4'd0;
                    tw <= tapwise_in; busy <= 1'b1; done <= 1'b0;
                end
                PH_RST:  if (ti == 7'd11) begin ti <= 7'd0; tl <= 1'b0; ph <= PH_ACT; end
                         else ti <= ti + 7'd1;
                PH_ACT:  if (ti == 7'd73) begin
                             ti <= 7'd0;
                             if (tl) begin tl <= 1'b0; kij <= 4'd0; ph <= PH_WW; end
                             else tl <= 1'b1;
                         end else ti <= ti + 7'd1;
                PH_WW:   if (ti == 7'd9) begin
                             ti <= 7'd0;
                             if (kij == 4'd8) begin kij <= 4'd0; tl <= 1'b0; ph <= PH_FW; end
                             else kij <= kij + 4'd1;
                         end else ti <= ti + 7'd1;
                PH_FW:   if (ti == 7'd10) begin ti <= 7'd0; ph <= PH_FA; end else ti <= ti + 7'd1;
                PH_FA:   if (ti == 7'd10) begin ti <= 7'd0; ph <= PH_EX; end else ti <= ti + 7'd1;
                PH_EX:   if (ti == 7'd7) begin
                             ti <= 7'd0;
                             if (tw || kij == 4'd8) ph <= PH_DR0;
                             else begin kij <= kij + 4'd1; ph <= PH_FW; end
                         end else ti <= ti + 7'd1;
                PH_DR0:  begin wc <= 8'd0; ph <= PH_DRW; end
                PH_DRW:  if (drain_end) begin ti <= 7'd0; ph <= PH_SH; end else wc <= wc + 8'd1;
                PH_SH:   if (ti == 7'd8) begin ti <= 7'd0; ph <= PH_OF; end else ti <= ti + 7'd1;
                PH_OF:   if (ti == 7'd7) begin ti <= 7'd0; ph <= PH_OG; end else ti <= ti + 7'd1;
                PH_OG:   if (ti == 7'd1) begin ti <= 7'd0; rr <= 2'd0; ph <= PH_RD; end
                         else ti <= ti + 7'd1;
                PH_RD:   if (rr == 2'd2) begin
                             rr <= 2'd0;
                             if (ti == 7'd7) begin
                                 ti <= 7'd0;
                                 if (tw && kij != 4'd8) begin kij <= kij + 4'd1; ph <= PH_FW; end
                                 else begin
                                     kij <= 4'd0;
                                     if (!tl) begin tl <= 1'b1; ph <= PH_FW; end
                                     else begin tl <= 1'b0; oi <= 4'd0; ph <= tw ? PH_S6 : PH_S7; end
                                 end
                             end else ti <= ti + 7'd1;
                         end else rr <= rr + 2'd1;
                PH_S6:   if (ti == 7'd18) begin
                             ti <= 7'd0;
                             if (oi == 4'd15) begin oi <= 4'd0; ph <= PH_S7; end
                             else oi <= oi + 4'd1;
                         end else ti <= ti + 7'd1;
                PH_S7:   if (ti == 7'd8) begin
                             ti <= 7'd0;
                             if (oi == 4'd15) begin oi <= 4'd0; ph <= PH_END; end
                             else oi <= oi + 4'd1;
                         end else ti <= ti + 7'd1;
                PH_END:  if (ti == 7'd1) begin ti <= 7'd0; ph <= PH_FIN; end else ti <= ti + 7'd1;
                // Two non-step cycles let the selftest's registered event
                // pipeline settle, so every counter is final when done rises.
                PH_FIN:  if (ti == 7'd1) begin ti <= 7'd0; ph <= PH_IDLE; busy <= 1'b0; done <= 1'b1; end
                         else ti <= ti + 7'd1;
                default: ph <= PH_IDLE;
            endcase
        end
    end
endmodule

`default_nettype wire
