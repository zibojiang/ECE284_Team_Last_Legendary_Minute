`timescale 1ns/1ps
// Alpha3 hardware sequencer: replays the Part3 template TB (Part3_TB/core_tb.v)
// step by step. One step = one clock cycle = one TB pair
//   "#0.5 clk = 1'b0; <assignments>; #0.5 clk = 1'b1;".
// The t_* outputs are the TB-level regs of the current step. They are
// combinational from the state (and, in the OFIFO wait step only, from
// ofifo_valid, exactly like the TB's negedge while-loop). The caller registers
// them into inst (the TB's *_q always block); t_rst drives the core reset
// directly, like the TB's reset reg. Steps, in TB order:
//   reset(11 x rst=1, 2 idle) | stage1 act write 36+1 |
//   9 x kij { reset 13 | weight write 8+1 | L0 write 8+1 | load 8+1 | gap 10 |
//             36 x { l0_wr act, execute, idle, wait ofifo_valid, ofifo->psum, idle } } |
//   [check_intermediate: 324 x sfu_read raw] | stage6 16 x 14 + 1 | stage7 16 x 5 |
//   read-back 16 x (sfu_read acc, sfu_read relu)
// k_* request a check of sfp_out during the NEXT cycle (where the TB compares).
// Fields the core ignores (A_pmem while CEN_pmem=1, A_xmem while CEN_xmem=1 and
// no l0_wr, D_xmem while not writing) are driven 0 instead of the TB's sticky value.
// Plain Verilog-2001.
module a3_seq #(
    parameter integer WAIT_LIMIT = 200   // core_tb.v WAIT_LIMIT
) (
    input  wire clk,
    input  wire rst,            // synchronous, active high
    input  wire start,          // one-cycle request; accepted when idle
    input  wire inter_in,       // latched at start (= +check_intermediate)
    input  wire ofifo_valid,
    output reg  busy,
    output reg  done,           // set at the end of a run, cleared by the next start
    output reg  inter,
    output wire step,           // this cycle is a TB step (cycle counter enable)
    output reg  t_rst,
    output reg  t_xcen, t_xwen,
    output reg  [10:0] t_xa,
    output reg  [6:0]  t_xidx,  // xin ROM index driving D_xmem
    output reg  t_pcen, t_pwen,
    output reg  t_pa_rom,       // A_pmem taken from the aad ROM (acc_address.txt)
    output reg  [10:0] t_pa,
    output wire [7:0]  t_aidx,  // aad ROM index
    output reg  t_ofrd, t_l0rd, t_l0wr, t_exe, t_ld, t_acc, t_relu,
    output reg  k_raw, k_finr, k_fin, k_acc,
    output reg  [8:0] k_idx,
    output reg  wd_err
);
    localparam [3:0] PH_IDLE = 4'd0, PH_RST = 4'd1, PH_ACTW = 4'd2, PH_WW = 4'd3,
                     PH_L0 = 4'd4, PH_LD = 4'd5, PH_GAP = 4'd6, PH_EX = 4'd7,
                     PH_RAW = 4'd8, PH_S6 = 4'd9, PH_S7 = 4'd10, PH_RB = 4'd11,
                     PH_FIN = 4'd12;
    reg [3:0] ph, sub;
    reg [8:0] oi;          // kij / raw address / stage6 i / output index o
    reg [5:0] ti;          // step within a phase / nij t
    reg [7:0] wc;          // OFIFO wait cycles
    reg [7:0] aidx;        // acc_address.txt line
    reg gflag;             // the reset phase is the global (first) one

    assign step = (ph != PH_IDLE) && (ph != PH_FIN);
    assign t_aidx = aidx;
    wire ex_go = ofifo_valid || (wc == WAIT_LIMIT);

    always @(*) begin
        t_rst = 1'b0; t_xcen = 1'b1; t_xwen = 1'b1; t_xa = 11'd0; t_xidx = 7'd0;
        t_pcen = 1'b1; t_pwen = 1'b1; t_pa_rom = 1'b0; t_pa = 11'd0;
        t_ofrd = 1'b0; t_l0rd = 1'b0; t_l0wr = 1'b0; t_exe = 1'b0; t_ld = 1'b0;
        t_acc = 1'b0; t_relu = 1'b0;
        k_raw = 1'b0; k_finr = 1'b0; k_fin = 1'b0; k_acc = 1'b0; k_idx = 9'd0;
        wd_err = 1'b0;
        case (ph)
            PH_RST:  t_rst = (ti <= 6'd10);
            PH_ACTW: if (ti < 6'd36) begin
                         t_xcen = 1'b0; t_xwen = 1'b0; t_xa = {5'd0, ti}; t_xidx = {1'b0, ti};
                     end
            PH_WW:   if (ti < 6'd8) begin
                         t_xcen = 1'b0; t_xwen = 1'b0; t_xa = 11'd1024 + ti;
                         t_xidx = 7'd36 + {oi[3:0], 3'b000} + ti;
                     end
            PH_L0:   if (ti < 6'd8) begin t_xcen = 1'b0; t_l0wr = 1'b1; t_xa = 11'd1024 + ti; end
            PH_LD:   if (ti < 6'd8) begin t_l0rd = 1'b1; t_ld = 1'b1; end
            PH_EX: case (sub)
                4'd0: begin t_xcen = 1'b0; t_xa = {5'd0, ti}; t_l0wr = 1'b1; end
                4'd1: begin t_l0rd = 1'b1; t_exe = 1'b1; end
                4'd3: if (ex_go) begin
                          t_ofrd = 1'b1; t_pcen = 1'b0; t_pwen = 1'b0;
                          t_pa = oi[3:0] * 11'd36 + ti;
                          wd_err = !ofifo_valid;
                      end
                default: ;
            endcase
            PH_RAW: case (sub[1:0])
                2'd0: t_rst = 1'b1;
                2'd1: begin t_pcen = 1'b0; t_pa = oi; end
                2'd2: t_acc = 1'b1;
                2'd3: begin k_raw = 1'b1; k_idx = oi; end
            endcase
            PH_S6: begin
                if (sub == 4'd0 && oi != 9'd0) begin k_finr = 1'b1; k_acc = inter; k_idx = oi - 9'd1; end
                if (sub == 4'd1) t_rst = 1'b1;
                if (sub >= 4'd3 && sub <= 4'd11) begin t_pcen = 1'b0; t_pa_rom = 1'b1; end
                if (sub >= 4'd4 && sub <= 4'd12) t_acc = 1'b1;
                if (sub == 4'd13) begin t_pcen = 1'b0; t_pwen = 1'b0; t_pa = 11'd512 + oi; end
            end
            PH_S7: case (sub)
                4'd0: t_rst = 1'b1;
                4'd1: begin t_pcen = 1'b0; t_pa = 11'd512 + oi; end
                4'd2: begin t_acc = 1'b1; t_relu = 1'b1; end
                4'd3: begin t_pcen = 1'b0; t_pwen = 1'b0; t_pa = 11'd768 + oi; end
                4'd4: begin k_fin = 1'b1; k_idx = oi; end
                default: ;
            endcase
            PH_RB: case (sub[1:0])
                2'd0: t_rst = 1'b1;
                2'd1: begin t_pcen = 1'b0; t_pa = (sub[2] ? 11'd768 : 11'd512) + oi; end
                2'd2: t_acc = 1'b1;
                2'd3: begin
                    if (sub[2]) k_fin = 1'b1;
                    else begin k_finr = 1'b1; k_acc = inter; end
                    k_idx = oi;
                end
            endcase
            default: ;
        endcase
    end

    always @(posedge clk) begin
        if (rst) begin
            ph <= PH_IDLE; sub <= 4'd0; oi <= 9'd0; ti <= 6'd0; wc <= 8'd0; aidx <= 8'd0;
            gflag <= 1'b0; busy <= 1'b0; done <= 1'b0; inter <= 1'b0;
        end else begin
            case (ph)
                PH_IDLE: if (start) begin
                    ph <= PH_RST; sub <= 4'd0; oi <= 9'd0; ti <= 6'd0; wc <= 8'd0; aidx <= 8'd0;
                    gflag <= 1'b1; busy <= 1'b1; done <= 1'b0; inter <= inter_in;
                end
                PH_RST:  if (ti == 6'd12) begin ti <= 6'd0; ph <= gflag ? PH_ACTW : PH_WW; end
                         else ti <= ti + 6'd1;
                PH_ACTW: if (ti == 6'd36) begin ti <= 6'd0; gflag <= 1'b0; oi <= 9'd0; ph <= PH_RST; end
                         else ti <= ti + 6'd1;
                PH_WW:   if (ti == 6'd8) begin ti <= 6'd0; ph <= PH_L0; end else ti <= ti + 6'd1;
                PH_L0:   if (ti == 6'd8) begin ti <= 6'd0; ph <= PH_LD; end else ti <= ti + 6'd1;
                PH_LD:   if (ti == 6'd8) begin ti <= 6'd0; ph <= PH_GAP; end else ti <= ti + 6'd1;
                PH_GAP:  if (ti == 6'd9) begin ti <= 6'd0; sub <= 4'd0; wc <= 8'd0; ph <= PH_EX; end
                         else ti <= ti + 6'd1;
                PH_EX: case (sub)
                    4'd3: if (ex_go) begin sub <= 4'd4; wc <= 8'd0; end else wc <= wc + 8'd1;
                    4'd4: begin
                        sub <= 4'd0;
                        if (ti == 6'd35) begin
                            ti <= 6'd0;
                            if (oi == 9'd8) begin oi <= 9'd0; ph <= inter ? PH_RAW : PH_S6; end
                            else begin oi <= oi + 9'd1; ph <= PH_RST; end
                        end else ti <= ti + 6'd1;
                    end
                    default: sub <= sub + 4'd1;
                endcase
                PH_RAW: if (sub == 4'd3) begin
                            sub <= 4'd0;
                            if (oi == 9'd323) begin oi <= 9'd0; ph <= PH_S6; end else oi <= oi + 9'd1;
                        end else sub <= sub + 4'd1;
                PH_S6: begin
                    if (sub >= 4'd3 && sub <= 4'd11) aidx <= aidx + 8'd1;
                    if (sub == 4'd0 && oi == 9'd16) begin oi <= 9'd0; ph <= PH_S7; end
                    else if (sub == 4'd13) begin sub <= 4'd0; oi <= oi + 9'd1; end
                    else sub <= sub + 4'd1;
                end
                PH_S7: if (sub == 4'd4) begin
                           sub <= 4'd0;
                           if (oi == 9'd15) begin oi <= 9'd0; ph <= PH_RB; end else oi <= oi + 9'd1;
                       end else sub <= sub + 4'd1;
                PH_RB: if (sub == 4'd7) begin
                           sub <= 4'd0;
                           if (oi == 9'd15) begin oi <= 9'd0; ph <= PH_FIN; end else oi <= oi + 9'd1;
                       end else sub <= sub + 4'd1;
                PH_FIN: begin ph <= PH_IDLE; busy <= 1'b0; done <= 1'b1; end
                default: ph <= PH_IDLE;
            endcase
        end
    end
endmodule
