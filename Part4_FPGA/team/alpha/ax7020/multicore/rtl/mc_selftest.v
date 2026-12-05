`timescale 1ns/1ps
`default_nettype none

// On-board self-test of the multicore wrapper scalable_core (branch
// alpha-scalable-multicore @ 3df6c1d, NUM_CORES = 2, unchanged `core` copies)
// driven like hardware/tb/scalable_core_tb.v (branch multicore-testbench @ 0dd7d0a).
//
// That testbench applies one operation per clock edge (allocate, reject,
// release, or one tagged command) directly to the wrapper's inputs. Its
// schedule is the same for every case, so it is stored once as a microcode
// program (scripts/mc_program.py, one 58-bit word per edge); the player loads
// one word per clock into the input registers. The case data (activation and
// weight words, accumulation addresses, expected results) come from per-case ROMs.
//
// ROMs (scripts/gen_mem.py):
//   ucode.mem  8192 x 58  : the program; a 3-tile case runs to the END word,
//                           a 2-tile case (part4_golden) stops at W1_END
//   data.mem   1024 x 32  : c*256 + [0..35] input.hex, [36..251] weight.hex
//   acc.mem    1024 x 11  : c*256 + [0..143] acc_addr.hex
//   gold.mem   4272 x 256 : c*1068 + [0..971] tap.hex, [972..1019] raw.hex,
//                           [1020..1067] relu.hex
//   slots.mem     8 x 2   : word c = {slot valid, 3 tiles}
//
// Checks, at the same point as the testbench:
//   before an edge (this word's cycle): allocation ready and round-robin core,
//     rejected allocation / stale command / release, command ready and status
//     valid, release ready, the allocated / busy / OFIFO masks, and in each
//     wait edge that the arrays are still busy (then drained afterwards);
//   after an edge (next cycle): error_mask = 0, pmem_rsp_valid exactly on read
//     edges, the response tag, and the PMEM read data against the golden word.
// The busy-mask check after the first execute index is made with the next
// execute command applied (the testbench samples it with idle inputs); both
// arrays are busy with earlier work either way.
//
// Counters (cleared by each start): checks / mismatches count 32-bit lanes of
// PMEM read data; err_ticks counts edges followed by error_mask != 0; proto
// counts failed protocol checks; responses counts tagged PMEM responses;
// commands counts command edges; cycles counts edges.
// first_fail = {1, code[3:0], lane[2:0], index[12:0], 11'd0}: code 1 PMEM read
// data (index = golden word), 4 error_mask, 5 response valid, 6 response tag,
// 7 allocation, 8 rejected allocation, 9 stale command, 10 command ready /
// status, 11 release, 12 rejected release, 13 mask, 14 wait busy, 15 drained
// (index = program word); first_cycle = edges completed at that event.
// Plain Verilog-2001.
module mc_selftest #(
    parameter MEM_DIR = "",                  // directory of the .mem files, with trailing '/'
    parameter integer AUTO_START = 1,        // start one run (case_in) after reset
    parameter integer W1_END = 4939,         // program index where a 2-tile run ends
    parameter integer EXP_CYCLES_3 = 7544, parameter integer EXP_CHECKS_3 = 8544,
    parameter integer EXP_RSP_3 = 1500,    parameter integer EXP_CMD_3 = 6984,
    parameter integer EXP_CYCLES_2 = 4939, parameter integer EXP_CHECKS_2 = 5696,
    parameter integer EXP_RSP_2 = 1000,    parameter integer EXP_CMD_2 = 4656
) (
    input  wire        clk,
    input  wire        rst,                  // synchronous, active high
    input  wire        start,                // level; a rising edge requests a run
    input  wire [2:0]  case_in,
    output reg         busy,
    output reg         done,
    output wire        pass,
    output wire        fail,
    output reg  [2:0]  case_q,
    output reg         slot_ok,
    output reg  [15:0] mismatches,
    output reg  [15:0] checks,
    output reg  [15:0] err_ticks,
    output reg  [15:0] responses,
    output reg  [15:0] proto,
    output reg  [15:0] commands,
    output reg  [15:0] runs,
    output reg  [31:0] cycles,
    output reg  [31:0] first_fail,
    output reg  [15:0] first_cycle
);
    localparam [2:0] OP_RST = 3'd0, OP_IDLE = 3'd1, OP_ALLOC = 3'd2, OP_REJA = 3'd3,
                     OP_STALE = 3'd4, OP_CMD = 3'd5, OP_REL = 3'd6, OP_REJR = 3'd7;
    localparam [3:0] C_IDLE = 4'd0, C_XW = 4'd1, C_XR = 4'd2, C_L0P = 4'd3, C_LOAD = 4'd4,
                     C_EXEC = 4'd5, C_PW_POP = 4'd6, C_PR = 4'd7, C_PW = 4'd8, C_ACC = 4'd9,
                     C_PR_ACC = 4'd10;
    localparam [33:0] IDLE_INST = (34'd1 << 32) | (34'd1 << 31) | (34'd1 << 19) | (34'd1 << 18);
    localparam integer G_SLOT = 1068;

    // ---------------- ROMs ----------------
    reg [57:0]  ucode_rom [0:8191];
    (* rom_style = "distributed" *) reg [31:0] data_rom [0:1023];
    (* rom_style = "distributed" *) reg [10:0] acc_rom [0:1023];
    reg [255:0] gold_rom [0:4271];
    reg [1:0]   slot_rom [0:7];
    initial begin
        $readmemb({MEM_DIR, "ucode.mem"}, ucode_rom);
        $readmemb({MEM_DIR, "data.mem"}, data_rom);
        $readmemb({MEM_DIR, "acc.mem"}, acc_rom);
        $readmemb({MEM_DIR, "gold.mem"}, gold_rom);
        $readmemb({MEM_DIR, "slots.mem"}, slot_rom);
    end

    // ---------------- DUT ----------------
    reg         in_rst, in_alloc_v, in_rel_v, in_cmd_v, in_aclr, in_relu;
    reg  [7:0]  in_alloc_id, in_rel_id, in_cmd_id;
    reg  [33:0] in_inst;
    reg  [31:0] in_dx;
    reg  [1:0]  in_wsel;
    wire        alloc_ready, release_ready, cmd_ready, status_valid, rsp_valid;
    wire [0:0]  alloc_core;
    wire [7:0]  rsp_tag;
    wire [255:0] rsp_data;
    wire [1:0]  alloc_mask, busy_mask, ofifo_mask, error_mask;

    scalable_core #(.bw(4), .psum_bw(32), .row(8), .col(8), .FIFO_DEPTH(64), .NUM_CORES(2),
                    .TILE_ID_W(8), .CORE_ID_W(1)) u_dut (
        .clk(clk), .reset(in_rst),
        .tile_alloc_valid(in_alloc_v), .tile_alloc_ready(alloc_ready),
        .tile_alloc_id(in_alloc_id), .tile_alloc_core(alloc_core),
        .tile_release_valid(in_rel_v), .tile_release_ready(release_ready),
        .tile_release_id(in_rel_id),
        .tile_cmd_valid(in_cmd_v), .tile_cmd_ready(cmd_ready), .tile_cmd_id(in_cmd_id),
        .tile_cmd_inst(in_inst), .tile_cmd_d_xmem(in_dx), .tile_cmd_acc_clear(in_aclr),
        .tile_cmd_sfu_relu(in_relu), .tile_cmd_pmem_write_sel(in_wsel), .tile_cmd_core(),
        .tile_status_valid(status_valid), .tile_status_ofifo_valid(), .tile_status_sfp_out(),
        .tile_status_array_busy(), .tile_status_l0_ready(), .tile_status_l0_full(),
        .tile_status_error(),
        .pmem_rsp_valid(rsp_valid), .pmem_rsp_tile_id(rsp_tag), .pmem_rsp_data(rsp_data),
        .allocated_mask(alloc_mask), .array_busy_mask(busy_mask),
        .ofifo_valid_mask(ofifo_mask), .error_mask(error_mask)
    );

    // ---------------- start request ----------------
    reg start_d, auto_pending;
    wire start_req = (start && !start_d) || auto_pending;
    wire go = start_req && !busy;
    reg  tiles3;
    reg [12:0] gbase;

    // ---------------- microcode fetch ----------------
    // uq always holds ucode_rom[pc]: the address presented each cycle is pc, or
    // pc + 1 when the current word is loaded into the input registers.
    reg  [12:0] pc;
    reg         run, fin;                    // run: words are being loaded; fin: final check cycle
    reg  [1:0]  fin_n;
    reg  [57:0] uq;
    wire [2:0]  u_op   = uq[2:0];
    wire [7:0]  u_tag  = uq[10:3];
    wire        u_ecore = uq[11];
    wire [3:0]  u_cls  = uq[15:12];
    wire [10:0] u_addr = uq[26:16];
    wire [7:0]  u_dsel = uq[34:27];
    wire [1:0]  u_wsel = uq[36:35];
    wire        u_aclr = uq[37], u_relu = uq[38], u_gchk = uq[39];
    wire [10:0] u_gidx = uq[50:40];
    wire [1:0]  u_mchk = uq[52:51], u_mval = uq[54:53];
    wire        u_wbusy = uq[55], u_wexit = uq[56], u_end = uq[57];
    wire        at_end = u_end || (!tiles3 && pc == W1_END[12:0]);
    wire        load = run && !at_end;       // this cycle loads uq for the next edge
    wire [12:0] ua = go ? 13'd0 : (load ? pc + 13'd1 : pc);
    always @(posedge clk) begin
        uq <= ucode_rom[ua];
        pc <= ua;
    end

    // instruction of a command word
    wire [10:0] acc_addr = acc_rom[{case_q[1:0], u_addr[7:0]}];
    reg  [33:0] u_inst;
    always @(*) begin
        u_inst = IDLE_INST;
        case (u_cls)
            C_XW:     begin u_inst[19:18] = 2'b00; u_inst[17:7] = u_addr; end
            C_XR:     begin u_inst[19:18] = 2'b01; u_inst[17:7] = u_addr; end
            C_L0P:    u_inst[2] = 1'b1;
            C_LOAD:   begin u_inst[3] = 1'b1; u_inst[0] = 1'b1; end
            C_EXEC:   begin u_inst[3] = 1'b1; u_inst[1] = 1'b1; end
            C_PW_POP: begin u_inst[32:31] = 2'b00; u_inst[30:20] = u_addr; u_inst[6] = 1'b1; end
            C_PR:     begin u_inst[32:31] = 2'b01; u_inst[30:20] = u_addr; end
            C_PW:     begin u_inst[32:31] = 2'b00; u_inst[30:20] = u_addr; end
            C_ACC:    u_inst[33] = 1'b1;
            C_PR_ACC: begin u_inst[32:31] = 2'b01; u_inst[30:20] = acc_addr; end
            default: ;
        endcase
    end
    wire [33:0] stale_inst = (IDLE_INST & ~(34'd1 << 32)) | ({23'd0, 11'd512} << 20);

    // ---------------- current word (drives this cycle) and previous word ----------------
    reg         c_val, c_edge;               // c_val: a word or the final check is active
    reg  [2:0]  c_op;
    reg         c_ecore, c_gchk, c_wbusy, c_wexit;
    reg  [1:0]  c_mchk, c_mval;
    reg  [10:0] c_gidx;
    reg  [12:0] c_pc;
    reg         p_edge, p_gchk, p_exp;
    reg  [7:0]  p_cmd_id;
    reg  [10:0] p_gidx;
    reg  [12:0] p_pc;

    always @(posedge clk) begin
        if (rst) begin
            start_d <= 1'b1; auto_pending <= (AUTO_START != 0);
            case_q <= 3'd0; slot_ok <= 1'b0; tiles3 <= 1'b0; gbase <= 13'd0;
            run <= 1'b0; fin <= 1'b0; fin_n <= 2'd0; busy <= 1'b0; done <= 1'b0;
            c_val <= 1'b0; c_edge <= 1'b0;
            in_rst <= 1'b0; in_alloc_v <= 1'b0; in_rel_v <= 1'b0; in_cmd_v <= 1'b0;
            in_alloc_id <= 8'd0; in_rel_id <= 8'd0; in_cmd_id <= 8'd0;
            in_inst <= IDLE_INST; in_dx <= 32'd0; in_aclr <= 1'b0; in_relu <= 1'b0; in_wsel <= 2'd0;
        end else begin
            start_d <= start;
            if (go) begin
                // every run is a fresh testbench invocation: its registers start at their initial values
                auto_pending <= 1'b0;
                case_q <= case_in;
                slot_ok <= slot_rom[case_in][1];
                tiles3 <= slot_rom[case_in][0];
                gbase <= (case_in[1:0] == 2'd0) ? 13'd0 : (case_in[1:0] == 2'd1) ? G_SLOT[12:0] :
                         (case_in[1:0] == 2'd2) ? 2 * G_SLOT : 3 * G_SLOT;
                busy <= 1'b1; done <= 1'b0; run <= 1'b1; fin <= 1'b0;
                in_alloc_id <= 8'd0; in_rel_id <= 8'd0; in_cmd_id <= 8'd0;
            end
            // input registers: the next edge's values
            c_val <= 1'b0; c_edge <= 1'b0;
            in_rst <= 1'b0; in_alloc_v <= 1'b0; in_rel_v <= 1'b0; in_cmd_v <= 1'b0;
            in_inst <= IDLE_INST; in_dx <= 32'd0; in_aclr <= 1'b0; in_relu <= 1'b0; in_wsel <= 2'd0;
            if (load && !go) begin
                c_val <= 1'b1; c_edge <= 1'b1;
                in_rst <= (u_op == OP_RST);
                in_alloc_v <= (u_op == OP_ALLOC) || (u_op == OP_REJA);
                in_rel_v <= (u_op == OP_REL) || (u_op == OP_REJR);
                in_cmd_v <= (u_op == OP_CMD) || (u_op == OP_STALE);
                if ((u_op == OP_ALLOC) || (u_op == OP_REJA)) in_alloc_id <= u_tag;
                if ((u_op == OP_REL) || (u_op == OP_REJR)) in_rel_id <= u_tag;
                if ((u_op == OP_CMD) || (u_op == OP_STALE)) in_cmd_id <= u_tag;
                if (u_op == OP_CMD) begin
                    in_inst <= u_inst;
                    if (u_cls == C_XW) in_dx <= data_rom[{case_q[1:0], u_dsel}];
                    in_aclr <= u_aclr; in_relu <= u_relu; in_wsel <= u_wsel;
                end else if (u_op == OP_STALE)
                    in_inst <= stale_inst;
            end else if (run && at_end && !go) begin
                c_val <= 1'b1;                   // final check cycle: idle inputs, not an edge
                run <= 1'b0; fin <= 1'b1;
            end
            c_op <= u_op; c_ecore <= u_ecore; c_gchk <= u_gchk && !at_end; c_gidx <= u_gidx;
            c_mchk <= u_mchk; c_mval <= u_mval; c_wbusy <= u_wbusy && !at_end; c_wexit <= u_wexit;
            c_pc <= pc;
            // two cycles after the final check every counter is settled
            if (fin) begin
                if (fin_n == 2'd2) begin fin <= 1'b0; fin_n <= 2'd0; busy <= 1'b0; done <= 1'b1; end
                else fin_n <= fin_n + 2'd1;
            end
        end
    end

    // ---------------- checks before this cycle's edge ----------------
    wire is_alloc = c_edge && (c_op == OP_ALLOC), is_reja = c_edge && (c_op == OP_REJA);
    wire is_stale = c_edge && (c_op == OP_STALE), is_cmd = c_edge && (c_op == OP_CMD);
    wire is_rel = c_edge && (c_op == OP_REL), is_rejr = c_edge && (c_op == OP_REJR);
    reg  [1:0] mask_sel;
    always @(*) begin
        case (c_mchk)
            2'd1: mask_sel = alloc_mask;
            2'd2: mask_sel = busy_mask;
            default: mask_sel = ofifo_mask;
        endcase
    end
    wire f_alloc = is_alloc && !(alloc_ready && alloc_core == c_ecore);
    wire f_reja  = is_reja && alloc_ready;
    wire f_stale = is_stale && (cmd_ready || status_valid);
    wire f_cmd   = is_cmd && !(cmd_ready && status_valid);
    wire f_rel   = is_rel && !release_ready;
    wire f_rejr  = is_rejr && release_ready;
    wire f_mask  = c_val && (c_mchk != 2'd0) && (mask_sel != c_mval);
    wire f_wbusy = c_val && c_wbusy && (busy_mask == 2'd0);
    wire f_wexit = c_val && c_wexit && (busy_mask != 2'd0);
    wire exp_rsp = c_edge && in_cmd_v && cmd_ready && (in_inst[32:31] == 2'b01);

    // ---------------- checks after the previous edge ----------------
    reg [255:0] gold_q;
    always @(posedge clk) begin
        gold_q <= gold_rom[gbase + {2'd0, c_gidx}];
        p_edge <= rst ? 1'b0 : c_edge;
        p_gchk <= c_edge && c_gchk;
        p_gidx <= c_gidx;
        p_exp <= exp_rsp;
        p_cmd_id <= in_cmd_id;
        p_pc <= c_pc;
    end
    wire f_err = p_edge && (error_mask != 2'd0);
    wire f_rsp = p_edge && (rsp_valid != p_exp);
    wire f_tag = p_edge && rsp_valid && (rsp_tag != p_cmd_id);
    wire [7:0] lane_bad;
    genvar lane;
    generate
        for (lane = 0; lane < 8; lane = lane + 1) begin : g_lane
            assign lane_bad[lane] = p_gchk && (rsp_data[32*lane +: 32] != gold_q[32*lane +: 32]);
        end
    endgenerate

    // ---------------- events: registered once, then counted ----------------
    reg        e_req, e_err, e_rsp_cnt, e_cmd, e_edge;
    reg [7:0]  e_bad;
    reg [3:0]  e_nproto, e_code;
    reg [12:0] e_idx;
    reg [15:0] e_cyc;
    wire [3:0] pre_n = {3'd0, f_alloc} + {3'd0, f_reja} + {3'd0, f_stale} + {3'd0, f_cmd} + {3'd0, f_rel} +
                       {3'd0, f_rejr} + {3'd0, f_mask} + {3'd0, f_wbusy} + {3'd0, f_wexit};
    wire [3:0] post_n = {3'd0, f_rsp} + {3'd0, f_tag};
    reg  [3:0] code_now;
    reg [12:0] idx_now;
    always @(*) begin
        code_now = 4'd0; idx_now = p_pc;
        if (|lane_bad)    begin code_now = 4'd1; idx_now = {2'd0, p_gidx}; end
        else if (f_err)   code_now = 4'd4;
        else if (f_rsp)   code_now = 4'd5;
        else if (f_tag)   code_now = 4'd6;
        else begin
            idx_now = c_pc;
            if (f_alloc)      code_now = 4'd7;
            else if (f_reja)  code_now = 4'd8;
            else if (f_stale) code_now = 4'd9;
            else if (f_cmd)   code_now = 4'd10;
            else if (f_rel)   code_now = 4'd11;
            else if (f_rejr)  code_now = 4'd12;
            else if (f_mask)  code_now = 4'd13;
            else if (f_wbusy) code_now = 4'd14;
            else if (f_wexit) code_now = 4'd15;
        end
    end
    reg [2:0] bad_lane;
    integer b;
    always @(*) begin
        bad_lane = 3'd0;
        for (b = 7; b >= 0; b = b - 1)
            if (lane_bad[b]) bad_lane = b[2:0];
    end
    reg [2:0] e_lane;
    always @(posedge clk) begin
        if (rst) begin
            e_req <= 1'b0; e_err <= 1'b0; e_rsp_cnt <= 1'b0; e_cmd <= 1'b0; e_edge <= 1'b0;
            e_bad <= 8'd0; e_nproto <= 4'd0; e_code <= 4'd0;
        end else begin
            e_req <= p_gchk; e_err <= f_err; e_rsp_cnt <= p_edge && rsp_valid;
            e_cmd <= is_cmd; e_edge <= c_edge;
            e_bad <= lane_bad; e_nproto <= pre_n + post_n; e_code <= code_now;
        end
        e_idx <= idx_now; e_lane <= bad_lane; e_cyc <= cycles[15:0];
    end
    wire [3:0] n_bad = {3'd0, e_bad[0]} + {3'd0, e_bad[1]} + {3'd0, e_bad[2]} + {3'd0, e_bad[3]} +
                       {3'd0, e_bad[4]} + {3'd0, e_bad[5]} + {3'd0, e_bad[6]} + {3'd0, e_bad[7]};

    reg done_d;
    always @(posedge clk) begin
        if (rst || go) begin
            mismatches <= 16'd0; checks <= 16'd0; err_ticks <= 16'd0; responses <= 16'd0;
            proto <= 16'd0; commands <= 16'd0; cycles <= 32'd0; first_fail <= 32'd0; first_cycle <= 16'd0;
        end else begin
            if (e_req) checks <= checks + 16'd8;
            mismatches <= mismatches + {12'd0, n_bad};
            if (e_err) err_ticks <= err_ticks + 16'd1;
            if (e_rsp_cnt) responses <= responses + 16'd1;
            proto <= proto + {12'd0, e_nproto};
            if (e_cmd) commands <= commands + 16'd1;
            if (c_edge) cycles <= cycles + 32'd1;
            if (!first_fail[31] && e_code != 4'd0) begin
                first_fail <= {1'b1, e_code, (e_code == 4'd1) ? e_lane : 3'd0, e_idx, 11'd0};
                first_cycle <= e_cyc;
            end
        end
        if (rst) begin
            runs <= 16'd0; done_d <= 1'b0;
        end else begin
            done_d <= done;
            if (done && !done_d) runs <= runs + 16'd1;
        end
    end

    wire [31:0] exp_cycles = tiles3 ? EXP_CYCLES_3 : EXP_CYCLES_2;
    wire [15:0] exp_checks = tiles3 ? EXP_CHECKS_3 : EXP_CHECKS_2;
    wire [15:0] exp_rsp_n  = tiles3 ? EXP_RSP_3 : EXP_RSP_2;
    wire [15:0] exp_cmd_n  = tiles3 ? EXP_CMD_3 : EXP_CMD_2;
    assign pass = done && slot_ok && (mismatches == 16'd0) && (err_ticks == 16'd0) && (proto == 16'd0) &&
                  (checks == exp_checks) && (cycles == exp_cycles) &&
                  (responses == exp_rsp_n) && (commands == exp_cmd_n);
    assign fail = done && !pass;
endmodule

`default_nettype wire
