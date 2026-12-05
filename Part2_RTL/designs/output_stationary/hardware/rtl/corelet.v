`timescale 1ns/1ps
`default_nettype none

// SRAM-free top for the course template's 34-bit cycle-control interface,
// built around the OUTPUT-STATIONARY array. Instructions drive datapath
// enables directly; the external testbench is the scheduler. In particular,
// it must wait for array_busy to clear before shifting partial sums out, and
// provide separate read/compute/write edges for SRAM and SFU.
// This module has no command/response protocol.
//
// Activations enter from the west through L0 and weights from the north
// through IFIFO; partial sums stay in the processing elements. One execute
// token pops both buffers and is one (kernel position, input channel) term.
// Lane r in the L0 word Q_xmem[r*bw +: bw] is the unsigned activation of
// output pixel (array row) r. Lane c in the IFIFO word Q_xmem[c*bw +: bw] is
// the signed weight of output channel (array column) c. Both come from the
// same scratchpad word, so this integration assumes col <= row.
// Lane c in Q_pmem/D_pmem[c*psum_bw +: psum_bw] is a signed partial sum.
//
// psum_shift moves the accumulators one row south into OFIFO. Exactly `row`
// accepted shifts unload one tile, bottom row first, and clear the array.
// Execution is refused while such an unload is only partly done.
module corelet #(
    parameter bw = 4,
    parameter psum_bw = 32,
    parameter row = 8,
    parameter col = 8,
    parameter FIFO_DEPTH = 16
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
    input  wire                       psum_shift,
    output wire                       pmem_write_ready,
    output wire                       ofifo_valid,
    output wire [psum_bw*col-1:0]     sfp_out,
    output wire                       array_busy,
    output wire                       l0_ready,
    output wire                       l0_full,
    output wire                       ififo_ready,
    output wire                       ififo_full,
    output reg                        error
);
    localparam SHIFT_W = (row < 2) ? 1 : $clog2(row);

    reg xmem_read_valid_q;
    reg pmem_read_valid_q;
    reg [SHIFT_W-1:0] shift_count;

    wire [row*bw-1:0] l0_data;
    wire [col*bw-1:0] ififo_data;
    wire l0_empty;
    wire ififo_empty;
    wire l0_push_accept;
    wire ififo_push_accept;
    wire execute_accept;
    wire shift_accept;
    wire unload_open;
    wire [col*psum_bw-1:0] array_data;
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
    wire pmem_write_request;
    wire pmem_write_mode_valid;
    wire bad_cycle;

    // inst[0] is the weight-stationary kernel-load bit. This array holds no
    // weights, so the bit has no function here and must remain zero.
    assign reserved_bad = inst[0];
    assign enabled = !reset && !reserved_bad;
    assign l0_ready = !reset && !l0_empty;
    assign ififo_ready = !reset && !ififo_empty;
    assign ofifo_valid = !reset && ofifo_ready;
    assign unload_open = (shift_count != {SHIFT_W{1'b0}});

    // One token needs an activation vector AND a weight vector, so both
    // buffers are popped together or not at all. A token launched between two
    // shifts of the same tile would land in half-moved accumulators.
    assign execute_accept = enabled && inst[1] && inst[3] && inst[4] &&
                            !l0_empty && !ififo_empty &&
                            !psum_shift && !unload_open;

    // Pop-only remains independent. If this cycle also requests a PMEM store,
    // a rejected store must retain the vector.
    // Mode validity depends only on controls, avoiding a write-ready/pop loop.
    assign ofifo_pop_accept = enabled && inst[6] && ofifo_ready &&
                              (!pmem_write_request || pmem_write_mode_valid);

    // A shift writes the bottom row into OFIFO on the same edge, so it needs
    // an idle array and a free vector slot. No output capacity is reserved at
    // launch: results leave the array only on this explicit request.
    assign shift_accept = enabled && psum_shift && !inst[1] && !array_busy &&
                          (!ofifo_full || ofifo_pop_accept);

    // The original SRAM registers its read ADDRESS at an edge. Q therefore
    // changes after that edge, and its consumer must wait until the next edge.
    // This one-bit pipeline tracks that preceding read while allowing a new
    // read and a buffer push on every clock during a streaming transfer.
    // One scratchpad word is either an activation or a weight vector.
    assign l0_push_accept = enabled && inst[2] && !inst[5] &&
                            xmem_read_valid_q &&
                            (!l0_full || execute_accept);
    assign ififo_push_accept = enabled && inst[5] && !inst[2] &&
                               xmem_read_valid_q &&
                               (!ififo_full || execute_accept);
    assign acc_accept = enabled && inst[33] && pmem_read_valid_q && !acc_clear;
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
        ((inst[1] || inst[3] || inst[4]) && !execute_accept) ||
        (inst[2] && !l0_push_accept) ||
        (inst[5] && !ififo_push_accept) ||
        (psum_shift && !shift_accept) ||
        (inst[6] && !ofifo_pop_accept) ||
        (inst[33] && (!pmem_read_valid_q || acc_clear)) ||
        (sfu_relu && !pmem_read_valid_q) ||
        (pmem_write_request && !pmem_write_ready) ||
        ofifo_overflow;

    l0 #(.BW(bw), .ROWS(row), .DEPTH(FIFO_DEPTH)) input_buffer (
        .clk(clk), .reset(reset), .push(l0_push_accept), .pop(execute_accept),
        .din(Q_xmem), .dout(l0_data), .full(l0_full), .empty(l0_empty)
    );

    ififo #(.BW(bw), .COLS(col), .DEPTH(FIFO_DEPTH)) weight_buffer (
        .clk(clk), .reset(reset), .push(ififo_push_accept),
        .pop(execute_accept), .din(Q_xmem[col*bw-1:0]), .dout(ififo_data),
        .full(ififo_full), .empty(ififo_empty)
    );

    os_mac_array #(
        .BW(bw), .PSUM_W(psum_bw), .ROWS(row), .COLS(col)
    ) array (
        .clk(clk), .reset(reset), .in_act(l0_data), .in_weight(ififo_data),
        .in_valid(execute_accept), .in_shift(shift_accept),
        .out_data(array_data), .busy(array_busy)
    );

    // All columns of a shifted row are valid together.
    ofifo #(.PSUM_W(psum_bw), .COLS(col), .DEPTH(FIFO_DEPTH)) output_buffer (
        .clk(clk), .reset(reset), .push({col{shift_accept}}),
        .pop(ofifo_pop_accept), .din(array_data), .dout(ofifo_data),
        .ready(ofifo_ready), .full(ofifo_full), .overflow(ofifo_overflow)
    );

    sfu #(.PSUM_W(psum_bw), .COLS(col)) special_function_unit (
        .clk(clk), .reset(reset), .acc_clear(enabled && acc_clear),
        .acc_en(acc_accept), .relu_en(relu_accept), .din(Q_pmem),
        .acc_out(accumulator_data), .relu_out(relu_data)
    );

    always @(posedge clk) begin
        if (reset) begin
            xmem_read_valid_q <= 1'b0;
            pmem_read_valid_q <= 1'b0;
            shift_count <= {SHIFT_W{1'b0}};
            error <= 1'b0;
        end else begin
            // Match the wrapper's request gating: a blocked reserved-bit read
            // must not qualify stale SRAM Q for consumption on the next edge.
            xmem_read_valid_q <= enabled && !inst[19] && inst[18];
            pmem_read_valid_q <= enabled && !inst[32] && inst[31];

            if (shift_accept) begin
                if (shift_count == row - 1)
                    shift_count <= {SHIFT_W{1'b0}};
                else
                    shift_count <= shift_count + 1'b1;
            end

            if (bad_cycle)
                error <= 1'b1;
        end
    end
endmodule

`default_nettype wire
