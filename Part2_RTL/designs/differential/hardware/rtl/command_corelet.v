`timescale 1ns/1ps
`default_nettype none
`include "core_commands.vh"

// Supplemental command-interface datapath retained for stress regressions.
// The primary course-template integration uses corelet.v and raw inst controls.
// Synthesizable command sequencer; contains no SRAMs.
// Operands: eight unsigned 4-bit activations or signed 4-bit weights, lane 0
// in the least-significant nibble. Psum vectors contain eight signed 32-bit
// lanes, channel 0 in bits [31:0]. There is deliberately no IFIFO.
//
// Memory interfaces match the course single-port behavioral SRAM timing:
// address is captured on a read edge; its data is consumed on a later edge.
// Write and read phases are separate, including SFU read/modify/write.
module command_corelet #(
    parameter FIFO_DEPTH = 64
) (
    input  wire         clk,
    input  wire         reset,
    input  wire         cmd_valid,
    output wire         cmd_ready,
    input  wire [3:0]   cmd_opcode,
    input  wire [10:0]  cmd_addr,
    input  wire [31:0]  cmd_data,
    input  wire [2:0]   cmd_col,
    output reg          rsp_valid,
    output reg  [255:0] rsp_data,
    output reg  [3:0]   rsp_error,

    output reg  [10:0]  xmem_a,
    output reg  [31:0]  xmem_d,
    input  wire [31:0]  xmem_q,
    output reg          xmem_cen_n,
    output reg          xmem_wen_n,
    output reg  [10:0]  pmem_a,
    output reg  [255:0] pmem_d,
    input  wire [255:0] pmem_q,
    output reg          pmem_cen_n,
    output reg          pmem_wen_n
);
    localparam COUNT_W = (FIFO_DEPTH < 2) ? 1 : $clog2(FIFO_DEPTH + 1);
    localparam [4:0]
        S_IDLE = 0, S_XWRITE = 1, S_XREAD = 2, S_L0_PUSH = 3,
        S_WEIGHT_WAIT = 4, S_WEIGHT_LAUNCH = 5, S_WEIGHT_DRAIN = 6,
        S_EXEC = 7, S_STORE_WAIT = 8, S_STORE = 9, S_CLEAR = 10,
        S_PREAD_ACC = 11, S_ACC = 12, S_WRITE_ACC = 13,
        S_PREAD_RELU = 14, S_RELU = 15, S_WRITE_RELU = 16,
        S_PREAD_HOST = 17, S_READ_REPLY = 18, S_FENCE = 19, S_DONE = 20;

    reg [4:0] state;
    reg [10:0] address_q;
    reg [31:0] data_q;
    reg [2:0] column_q;
    reg [255:0] reply_data;
    reg [3:0] reply_error;
    reg fault_latched;

    // Each execution reserves one location in EVERY OFIFO lane, including
    // results still in flight. Only a completed PMEM store frees that slot.
    // This prevents overflow without trying to stall a moving systolic wave.
    reg [COUNT_W-1:0] outstanding;

    wire [31:0] l0_data;
    wire l0_full, l0_empty;
    reg l0_push, l0_pop;
    reg array_valid, array_load;
    wire [255:0] array_data;
    wire [7:0] array_result_valid;
    wire array_busy;
    wire [255:0] ofifo_data;
    wire ofifo_ready, ofifo_full, ofifo_overflow;
    reg ofifo_pop;
    reg acc_clear, acc_en, relu_en;
    wire [255:0] accumulator_data, relu_data;

    assign cmd_ready = (state == S_IDLE) && !reset;

    l0 #(.BW(4), .ROWS(8), .DEPTH(FIFO_DEPTH)) input_buffer (
        .clk(clk), .reset(reset), .push(l0_push), .pop(l0_pop),
        .din(xmem_q), .dout(l0_data), .full(l0_full), .empty(l0_empty)
    );

    mac_array #(.BW(4), .PSUM_W(32), .ROWS(8), .COLS(8), .COL_W(3)) array (
        .clk(clk), .reset(reset), .in_data(l0_data),
        .in_valid(array_valid), .in_load(array_load), .in_signed(1'b0),
        .in_col(column_q),
        .out_data(array_data), .out_valid(array_result_valid), .busy(array_busy)
    );

    ofifo #(.PSUM_W(32), .COLS(8), .DEPTH(FIFO_DEPTH)) output_buffer (
        .clk(clk), .reset(reset), .push(array_result_valid), .pop(ofifo_pop),
        .din(array_data), .dout(ofifo_data), .ready(ofifo_ready),
        .full(ofifo_full), .overflow(ofifo_overflow)
    );

    sfu #(.PSUM_W(32), .COLS(8)) special_function_unit (
        .clk(clk), .reset(reset), .acc_clear(acc_clear), .acc_en(acc_en),
        .relu_en(relu_en), .acc_src(1'b0), .acc_shift(1'b0),
        .din(pmem_q), .ofifo_din(256'd0),
        .acc_out(accumulator_data), .relu_out(relu_data)
    );

    // Moore-style enables keep SRAM controls and FIFO data stable before the
    // sampling edge. The PMEM data assignments infer its three-way write mux.
    always @* begin
        xmem_a = address_q;
        xmem_d = data_q;
        xmem_cen_n = 1'b1;
        xmem_wen_n = 1'b1;
        pmem_a = address_q;
        pmem_d = ofifo_data;
        pmem_cen_n = 1'b1;
        pmem_wen_n = 1'b1;
        l0_push = 1'b0;
        l0_pop = 1'b0;
        array_valid = 1'b0;
        array_load = 1'b0;
        ofifo_pop = 1'b0;
        acc_clear = 1'b0;
        acc_en = 1'b0;
        relu_en = 1'b0;

        if (!reset) begin
            case (state)
                S_XWRITE: begin
                    xmem_cen_n = 1'b0;
                    xmem_wen_n = 1'b0;
                end
                S_XREAD: xmem_cen_n = 1'b0;
                S_L0_PUSH: l0_push = 1'b1;
                S_WEIGHT_LAUNCH: begin
                    l0_pop = 1'b1;
                    array_valid = 1'b1;
                    array_load = 1'b1;
                end
                S_EXEC: begin
                    l0_pop = 1'b1;
                    array_valid = 1'b1;
                end
                S_STORE: begin
                    ofifo_pop = 1'b1;
                    pmem_cen_n = 1'b0;
                    pmem_wen_n = 1'b0;
                end
                S_CLEAR: acc_clear = 1'b1;
                S_PREAD_ACC, S_PREAD_RELU, S_PREAD_HOST:
                    pmem_cen_n = 1'b0;
                S_ACC: acc_en = 1'b1;
                S_RELU: relu_en = 1'b1;
                S_WRITE_ACC: begin
                    pmem_d = accumulator_data;
                    pmem_cen_n = 1'b0;
                    pmem_wen_n = 1'b0;
                end
                S_WRITE_RELU: begin
                    pmem_d = relu_data;
                    pmem_cen_n = 1'b0;
                    pmem_wen_n = 1'b0;
                end
                default: begin end
            endcase
        end
    end

    always @(posedge clk) begin
        if (reset) begin
            state <= S_IDLE;
            address_q <= 0;
            data_q <= 0;
            column_q <= 0;
            reply_data <= 0;
            reply_error <= `ERR_OK;
            rsp_valid <= 1'b0;
            rsp_data <= 0;
            rsp_error <= `ERR_OK;
            outstanding <= 0;
            fault_latched <= 1'b0;
        end else begin
            rsp_valid <= 1'b0;
            if (ofifo_overflow)
                fault_latched <= 1'b1;

            case (state)
                S_IDLE: begin
                    if (cmd_valid) begin
                        address_q <= cmd_addr;
                        data_q <= cmd_data;
                        column_q <= cmd_col;
                        reply_data <= 0;
                        reply_error <= `ERR_OK;
                        if (fault_latched) begin
                            reply_error <= `ERR_INTERNAL;
                            state <= S_DONE;
                        end else begin
                            case (cmd_opcode)
                                `CMD_XWRITE: state <= S_XWRITE;
                                `CMD_L0_PUSH: begin
                                    if (l0_full) begin
                                        reply_error <= `ERR_L0_FULL;
                                        state <= S_DONE;
                                    end else state <= S_XREAD;
                                end
                                `CMD_LOAD_WEIGHT: begin
                                    if (l0_empty) begin
                                        reply_error <= `ERR_L0_EMPTY;
                                        state <= S_DONE;
                                    end else state <= S_WEIGHT_WAIT;
                                end
                                `CMD_EXECUTE: begin
                                    if (l0_empty) begin
                                        reply_error <= `ERR_L0_EMPTY;
                                        state <= S_DONE;
                                    end else if (outstanding == FIFO_DEPTH) begin
                                        reply_error <= `ERR_OUTPUT_FULL;
                                        state <= S_DONE;
                                    end else state <= S_EXEC;
                                end
                                `CMD_STORE_PSUM: begin
                                    if (outstanding == 0) begin
                                        reply_error <= `ERR_OUTPUT_EMPTY;
                                        state <= S_DONE;
                                    end else state <= S_STORE_WAIT;
                                end
                                `CMD_ACC_CLEAR: state <= S_CLEAR;
                                `CMD_ACCUMULATE: state <= S_PREAD_ACC;
                                `CMD_STORE_ACC: state <= S_WRITE_ACC;
                                `CMD_RELU: state <= S_PREAD_RELU;
                                `CMD_PREAD: state <= S_PREAD_HOST;
                                `CMD_FENCE: state <= S_FENCE;
                                default: begin
                                    reply_error <= `ERR_BAD_CMD;
                                    state <= S_DONE;
                                end
                            endcase
                        end
                    end
                end
                S_XWRITE: state <= S_DONE;
                S_XREAD: state <= S_L0_PUSH;
                S_L0_PUSH: state <= S_DONE;
                // Never change a PE weight while earlier activations are
                // still passing through the array. A load also drains before
                // returning, so its response guarantees that weight is usable.
                S_WEIGHT_WAIT: if (!array_busy) state <= S_WEIGHT_LAUNCH;
                S_WEIGHT_LAUNCH: state <= S_WEIGHT_DRAIN;
                S_WEIGHT_DRAIN: if (!array_busy) state <= S_DONE;
                S_EXEC: begin
                    outstanding <= outstanding + 1'b1;
                    state <= S_DONE;
                end
                S_STORE_WAIT: if (ofifo_ready) state <= S_STORE;
                S_STORE: begin
                    outstanding <= outstanding - 1'b1;
                    state <= S_DONE;
                end
                S_CLEAR: state <= S_DONE;
                S_PREAD_ACC: state <= S_ACC;
                S_ACC: state <= S_DONE;
                S_WRITE_ACC: state <= S_DONE;
                S_PREAD_RELU: state <= S_RELU;
                S_RELU: state <= S_WRITE_RELU;
                S_WRITE_RELU: state <= S_DONE;
                S_PREAD_HOST: state <= S_READ_REPLY;
                S_READ_REPLY: begin
                    reply_data <= pmem_q;
                    state <= S_DONE;
                end
                S_FENCE: if (!array_busy) state <= S_DONE;
                S_DONE: begin
                    rsp_valid <= 1'b1;
                    rsp_data <= reply_data;
                    rsp_error <= (fault_latched || ofifo_overflow)
                                 ? `ERR_INTERNAL : reply_error;
                    state <= S_IDLE;
                end
                default: begin
                    reply_error <= `ERR_INTERNAL;
                    fault_latched <= 1'b1;
                    state <= S_DONE;
                end
            endcase
        end
    end
endmodule
`default_nettype wire
