`timescale 1ns/1ps
`default_nettype none

// SRAM-free top for the course template's 34-bit cycle-control interface.
// Instructions drive datapath enables directly; the external testbench is the
// scheduler. In particular, it must fence weight loading and execution using
// array_busy, and provide separate read/compute/write edges for SRAM and SFU.
// This module has no IFIFO and no command/response protocol.
//
// Lane r in Q_xmem[r*bw +: bw] is one activation or signed weight.
// Lane c in Q_pmem/D_pmem[c*psum_bw +: psum_bw] is a signed partial sum.
// L0 preserves input-vector alignment; row skew is supplied by mac_array.
// Eight accepted load tokens target output columns 0..7 in order, then wrap.
//
// Differential-input extensions; all three are zero for a W4A4 layer:
//   act_signed  activation type of the token executed in this cycle:
//               0 unsigned (nibble of an 8-bit input), 1 signed (delta input)
//   sfu_ofifo   the accumulate cycle adds the OFIFO head instead of PMEM read
//               data; it must pop that vector (inst[6]) in the same cycle
//   sfu_shift   the accumulate cycle adds its term times 16
module corelet #(
    parameter bw = 4,
    parameter psum_bw = 32,
    parameter row = 8,
    parameter col = 8,
    parameter FIFO_DEPTH = 64
) (
    input  wire                       clk,
    input  wire                       reset,
    input  wire [33:0]                inst,
    input  wire [bw*row-1:0]          Q_xmem,
    input  wire [psum_bw*col-1:0]     Q_pmem,
    output wire [psum_bw*col-1:0]     D_pmem,
    input  wire                       acc_clear,
    input  wire                       sfu_relu,
    input  wire [1:0]                 pmem_write_sel,
    input  wire                       act_signed,
    input  wire                       sfu_ofifo,
    input  wire                       sfu_shift,
    output wire                       pmem_write_ready,
    output wire                       ofifo_valid,
    output wire [psum_bw*col-1:0]     sfp_out,
    output wire                       array_busy,
    output wire                       l0_ready,
    output wire                       l0_full,
    output reg                        error
);
    localparam COUNT_W = (FIFO_DEPTH < 2) ? 1 : $clog2(FIFO_DEPTH + 1);
    localparam COL_W = (col < 2) ? 1 : $clog2(col);

    reg xmem_read_valid_q;
    reg pmem_read_valid_q;
    reg [COL_W-1:0] load_column;
    reg [COUNT_W-1:0] outstanding;

    wire [row*bw-1:0] l0_data;
    wire l0_empty;
    wire l0_push_accept;
    wire l0_pop_accept;
    wire load_accept;
    wire execute_accept;
    wire [col*psum_bw-1:0] array_data;
    wire [col-1:0] array_result_valid;
    wire [col*psum_bw-1:0] ofifo_data;
    wire ofifo_ready;
    wire ofifo_full;
    wire ofifo_overflow;
    wire ofifo_pop_accept;
    wire [col*psum_bw-1:0] accumulator_data;
    wire [col*psum_bw-1:0] relu_data;
    wire acc_accept;
    wire relu_accept;
    wire reserved_bad;
    wire enabled;
    wire issue_mode_valid;
    wire output_slot_available;
    wire pmem_write_request;
    wire pmem_write_mode_valid;
    wire bad_cycle;

    assign reserved_bad = |inst[5:4];
    assign enabled = !reset && !reserved_bad;
    assign issue_mode_valid = inst[1] ^ inst[0];
    assign l0_ready = !reset && !l0_empty;
    assign ofifo_valid = !reset && ofifo_ready;

    // Reserve one entire OFIFO vector for EVERY launched activation, including
    // waves still inside the array. Counting only completed outputs can permit
    // an unstoppably moving systolic wave to overflow the FIFO several cycles
    // later. A simultaneous vector pop frees one reservation immediately.
    // Pop-only remains independent. If this cycle also requests a PMEM store,
    // a rejected store must retain the vector and its output reservation.
    // Mode validity depends only on controls, avoiding a write-ready/pop loop.
    assign ofifo_pop_accept = enabled && inst[6] && ofifo_ready &&
                              (outstanding != 0) &&
                              (!pmem_write_request || pmem_write_mode_valid);
    assign output_slot_available = (outstanding < FIFO_DEPTH) ||
                                   ofifo_pop_accept;
    assign load_accept = enabled && inst[3] && inst[0] && !inst[1] &&
                         !l0_empty;
    assign execute_accept = enabled && inst[3] && inst[1] && !inst[0] &&
                            !l0_empty && output_slot_available;
    assign l0_pop_accept = load_accept || execute_accept;

    // The original SRAM registers its read ADDRESS at an edge. Q therefore
    // changes after that edge, and its consumer must wait until the next edge.
    // This one-bit pipeline tracks that preceding read while allowing a new
    // read and an L0 push on every clock during a streaming transfer.
    assign l0_push_accept = enabled && inst[2] && xmem_read_valid_q &&
                            (!l0_full || l0_pop_accept);
    // An accumulate cycle consumes its term exactly once: PMEM read data is
    // valid for one cycle, and an OFIFO term leaves the FIFO as it is added.
    assign acc_accept = enabled && inst[33] && !acc_clear &&
                        (sfu_ofifo ? ofifo_pop_accept : pmem_read_valid_q);
    assign relu_accept = enabled && sfu_relu && pmem_read_valid_q;

    // Values are already registered by the SFU. A store must occur AFTER its
    // computation edge; writing on the same edge would capture the old value.
    assign sfp_out = (pmem_write_sel == 2'd2) ? relu_data : accumulator_data;
    assign D_pmem = (pmem_write_sel == 2'd0) ? ofifo_data : sfp_out;
    assign pmem_write_request = !inst[32] && !inst[31];
    assign pmem_write_mode_valid = (pmem_write_sel == 2'd0) ||
        ((pmem_write_sel == 2'd1) && !inst[33] && !acc_clear) ||
        ((pmem_write_sel == 2'd2) && !sfu_relu);
    assign pmem_write_ready = enabled && pmem_write_mode_valid &&
        ((pmem_write_sel != 2'd0) || ofifo_pop_accept);

    // Sticky diagnostics make malformed cycle controls visible to a testbench.
    // Rejected FIFO operations do not consume entries; invalid PMEM writes
    // are inhibited by core. Reset clears the diagnostic and datapath state.
    assign bad_cycle = reserved_bad ||
        (inst[0] && inst[1]) ||
        (inst[3] && (!issue_mode_valid || !l0_pop_accept)) ||
        (inst[2] && !l0_push_accept) ||
        (inst[6] && !ofifo_pop_accept) ||
        (inst[33] && !acc_accept) ||
        (sfu_relu && !pmem_read_valid_q) ||
        (pmem_write_request && !pmem_write_ready) ||
        ofifo_overflow;

    l0 #(.BW(bw), .ROWS(row), .DEPTH(FIFO_DEPTH)) input_buffer (
        .clk(clk), .reset(reset), .push(l0_push_accept), .pop(l0_pop_accept),
        .din(Q_xmem), .dout(l0_data), .full(l0_full), .empty(l0_empty)
    );

    mac_array #(
        .BW(bw), .PSUM_W(psum_bw), .ROWS(row), .COLS(col), .COL_W(COL_W)
    ) array (
        .clk(clk), .reset(reset), .in_data(l0_data),
        .in_valid(l0_pop_accept), .in_load(load_accept),
        .in_signed(act_signed), .in_col(load_column),
        .out_data(array_data), .out_valid(array_result_valid), .busy(array_busy)
    );

    ofifo #(.PSUM_W(psum_bw), .COLS(col), .DEPTH(FIFO_DEPTH)) output_buffer (
        .clk(clk), .reset(reset), .push(array_result_valid),
        .pop(ofifo_pop_accept), .din(array_data), .dout(ofifo_data),
        .ready(ofifo_ready), .full(ofifo_full), .overflow(ofifo_overflow)
    );

    sfu #(.PSUM_W(psum_bw), .COLS(col)) special_function_unit (
        .clk(clk), .reset(reset), .acc_clear(enabled && acc_clear),
        .acc_en(acc_accept), .relu_en(relu_accept),
        .acc_src(sfu_ofifo), .acc_shift(sfu_shift),
        .din(Q_pmem), .ofifo_din(ofifo_data),
        .acc_out(accumulator_data), .relu_out(relu_data)
    );

    always @(posedge clk) begin
        if (reset) begin
            xmem_read_valid_q <= 1'b0;
            pmem_read_valid_q <= 1'b0;
            load_column <= {COL_W{1'b0}};
            outstanding <= {COUNT_W{1'b0}};
            error <= 1'b0;
        end else begin
            // Match the wrapper's request gating: a blocked reserved-bit read
            // must not qualify stale SRAM Q for consumption on the next edge.
            xmem_read_valid_q <= enabled && !inst[19] && inst[18];
            pmem_read_valid_q <= enabled && !inst[32] && inst[31];

            if (load_accept) begin
                if (load_column == col - 1)
                    load_column <= {COL_W{1'b0}};
                else
                    load_column <= load_column + 1'b1;
            end

            case ({execute_accept, ofifo_pop_accept})
                2'b10: outstanding <= outstanding + 1'b1;
                2'b01: outstanding <= outstanding - 1'b1;
                default: outstanding <= outstanding;
            endcase

            if (bad_cycle)
                error <= 1'b1;
        end
    end
endmodule

`default_nettype wire
