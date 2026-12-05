`timescale 1ns/1ps
// Part6 Alpha2 corelet: copy of Part2_RTL/rtl/corelet.v with the streaming
// (pipelined) array. PORTS AND INST ENCODING ARE IDENTICAL to the baseline, so
// the unchanged Part2_RTL/rtl/core.v instantiates it. Differences from the
// baseline corelet (everything else is byte-for-byte the same logic):
//  1. course_ws_array -> course_ws_array_stream: a new activation vector can
//     enter every cycle (exec_start no longer waits for an idle array).
//  2. course_ofifo -> course_ofifo_stream: per-column deskew + 4-entry FIFO of
//     psum_bw-bit lanes (push and pop in the same cycle allowed).
//  3. ofifo_valid = "the OFIFO holds a vector that is not already claimed by
//     the ofifo_rd currently on inst" (count > inst[6]). With no pop pending this
//     is exactly the baseline "not empty"; with a pop pending it lets the
//     testbench, which samples ofifo_valid at the negedge and pops one cycle
//     later, pop one vector per cycle without ever popping an empty FIFO.
// Design note: Part6_Alpha/Alpha2_PipelinedArray/DESIGN.md. Plain Verilog-2001.
//
// inst[33:0] is identical to the template: [33] acc, [32] CEN_pmem, [31] WEN_pmem,
// [30:20] A_pmem, [19] CEN_xmem, [18] WEN_xmem, [17:7] A_xmem, [6] ofifo_rd,
// [5] ififo_wr (unused, no IFIFO), [4] ififo_rd (unused), [3] l0_rd (accepted, no
// effect), [2] l0_wr, [1] execute, [0] load. Extra bit inst_relu selects ReLU in
// the SFU (stage 7).
//
// Timing (instruction visible on inst during cycle n, i.e. registered by the TB):
//  - ofifo_rd and acc act at the next rising edge, like the SRAMs in core.v.
//  - l0_wr / load / execute pass one decode register and act one edge later, so
//    an l0_wr issued together with an xmem read captures that read's HW7 data.
//    A_xmem[10] (inst[17]) of the l0_wr instruction selects weight slot (1) or
//    activation register (0). An execute consumes the activation written by an
//    earlier l0_wr; l0_wr(vector k+1) and execute(vector k) may share one
//    instruction, so one vector per cycle enters the array.
//  - load must not be issued while activations are in flight in the array.
//  - acc: sfp <= f(sfp + pmem_q) lane-wise with psum_bw wrap; pmem_q is the word
//    read by the previous instruction; f = ReLU when inst_relu, else identity.
//  - reset clears decode, counters, L0, PEs, OFIFO and sfp; SRAM data survives.
module corelet #(
    parameter integer bw = 4,
    parameter integer psum_bw = 16,
    parameter integer col = 8,
    parameter integer row = 8,
    parameter integer ACT_UNSIGNED = 1
) (
    input  wire clk,
    input  wire reset,
    input  wire [33:0] inst,
    input  wire inst_relu,
    input  wire [bw*row-1:0] xmem_q,
    input  wire [psum_bw*col-1:0] pmem_q,
    output wire [psum_bw*col-1:0] pmem_d,
    output wire ofifo_valid,
    output wire [psum_bw*col-1:0] sfp_out
);
    wire acc      = inst[33];
    wire a_xmem10 = inst[17];
    wire ofifo_rd = inst[6];
    wire l0_wr    = inst[2];
    wire execute  = inst[1];
    wire load     = inst[0];

    reg l0_wr_d, l0_weight_d, execute_d, load_d;
    reg [2:0] weight_write_count, weight_shift_count;
    reg [psum_bw*col-1:0] sfp;

    wire [31:0] l0_weight_data, l0_act_data;
    wire [7:0] l0_weight_valid;
    wire act_valid;
    wire [7:0] array_col_valid;
    wire [255:0] array_col_data;
    wire [psum_bw*col-1:0] fifo_front;
    wire fifo_full, fifo_empty;
    wire [2:0] fifo_count;

    wire l0_weight_we = l0_wr_d && l0_weight_d;
    wire l0_act_we    = l0_wr_d && !l0_weight_d;
    wire exec_start   = execute_d && act_valid;   // Alpha2: no "array idle" wait

    // k-th weight word (file line k = output channel k) -> slot 7-k; slot 0 is
    // shifted first and ends in column 7 after eight shifts, so channel k = lane k.
    course_l0 u_l0 (
        .clk(clk), .rst(reset),
        .weight_we(l0_weight_we), .weight_slot(~weight_write_count),
        .write_data(xmem_q), .weight_read_slot(weight_shift_count),
        .weight_data(l0_weight_data), .weight_valid(l0_weight_valid),
        .act_we(l0_act_we), .act_consume(exec_start),
        .act_data(l0_act_data), .act_valid(act_valid)
    );
    course_ws_array_stream #(.ACT_UNSIGNED(ACT_UNSIGNED)) u_array (
        .clk(clk), .rst(reset),
        .weight_shift(load_d), .weight_data(l0_weight_data),
        .in_valid(exec_start), .act_data(l0_act_data),
        .col_valid(array_col_valid), .col_data(array_col_data)
    );
    course_ofifo_stream #(.LANE_W(psum_bw), .DEPTH_LOG2(2)) u_ofifo (
        .clk(clk), .rst(reset),
        .col_valid(array_col_valid), .col_data(array_col_data), .pop(ofifo_rd),
        .front_data(fifo_front), .full(fifo_full), .empty(fifo_empty), .count(fifo_count)
    );
    assign ofifo_valid = (fifo_count > {2'b00, ofifo_rd});

    // SFU: two instances of the verified signed-32 lane SFU. Lanes are
    // sign-extended from psum_bw, added, truncated (psum_bw wrap), then ReLU.
    wire [255:0] add_source, add_destination, add_result, relu_source, relu_result;
    wire [psum_bw*col-1:0] sfp_next;
    genvar lane;
    generate
        for (lane=0; lane<8; lane=lane+1) begin: lanes
            wire signed [psum_bw-1:0] q_lane    = pmem_q[psum_bw*lane +: psum_bw];
            wire signed [psum_bw-1:0] sfp_lane  = sfp[psum_bw*lane +: psum_bw];
            wire signed [psum_bw-1:0] sum_lane  = add_result[32*lane +: psum_bw];
            wire signed [31:0] q_ext   = q_lane;
            wire signed [31:0] sfp_ext = sfp_lane;
            wire signed [31:0] sum_ext = sum_lane;
            assign add_source[32*lane +: 32]      = q_ext;
            assign add_destination[32*lane +: 32] = sfp_ext;
            assign relu_source[32*lane +: 32]     = sum_ext;
            assign sfp_next[psum_bw*lane +: psum_bw] =
                inst_relu ? relu_result[32*lane +: psum_bw] : sum_lane;
            // pmem write data: OFIFO front (stage 5) or SFU register (stages 6/7).
            // The stream OFIFO already holds psum_bw-bit lanes (same truncation
            // as the baseline's pmem write).
            assign pmem_d[psum_bw*lane +: psum_bw] =
                ofifo_rd ? fifo_front[psum_bw*lane +: psum_bw] : sfp_lane;
        end
    endgenerate
    course_sfu u_sfu_add (
        .relu(1'b0), .source(add_source), .destination(add_destination), .result(add_result)
    );
    course_sfu u_sfu_relu (
        .relu(1'b1), .source(relu_source), .destination(256'b0), .result(relu_result)
    );
    assign sfp_out = sfp;

    always @(posedge clk) begin
        if (reset) begin
            l0_wr_d <= 1'b0;
            l0_weight_d <= 1'b0;
            execute_d <= 1'b0;
            load_d <= 1'b0;
            weight_write_count <= 3'b0;
            weight_shift_count <= 3'b0;
            sfp <= {psum_bw*col{1'b0}};
        end else begin
            l0_wr_d <= l0_wr;
            l0_weight_d <= a_xmem10;
            execute_d <= execute;
            load_d <= load;
            if (l0_weight_we) weight_write_count <= weight_write_count + 1'b1;
            if (load_d) weight_shift_count <= weight_shift_count + 1'b1;
            if (acc) sfp <= sfp_next;
        end
    end
endmodule
