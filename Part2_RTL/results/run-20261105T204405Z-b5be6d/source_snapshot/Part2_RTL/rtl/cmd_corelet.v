`timescale 1ns/1ps
// Command-bus corelet (renamed from corelet on 2026-11-02; logic unchanged).
// Local command interface. Scratchpad SRAM instances belong to cmd_core, not here.
// All scratchpad addresses are 11-bit word addresses (2048 words per bank).
// This is independent of the existing M5 ISA and AX7020 hierarchy.
// Each accepted command completes with a one-cycle done (including errors).
module cmd_corelet #(
    parameter integer ACT_UNSIGNED = 0
) (
    input wire clk, rst,
    input wire cmd_valid,
    output wire cmd_ready,
    input wire [3:0] cmd,
    input wire [10:0] cmd_addr, cmd_aux_addr,
    input wire [2:0] cmd_slot,
    input wire [255:0] cmd_data,
    output wire busy,
    output reg done, error,
    output reg [3:0] error_code,
    output reg rd_valid,
    output reg [255:0] rd_data,
    output reg l1_en, l1_we,
    output reg [10:0] l1_addr,
    output reg [31:0] l1_wdata,
    input wire [31:0] l1_rdata,
    output reg psum_en, psum_we,
    output reg [10:0] psum_addr,
    output reg [255:0] psum_wdata,
    input wire [255:0] psum_rdata
);
    localparam [4:0] S_IDLE=0, S_DISPATCH=1,
        S_L1_WRITE=2, S_L1_READ=3, S_L1_RESP=4,
        S_L0_READ=5, S_L0_CAPTURE=6, S_KERNEL_SHIFT=7,
        S_ACT_READ=8, S_ACT_CAPTURE=9, S_EXEC_START=10, S_EXEC_WAIT=11,
        S_OFIFO_STORE=12, S_SFU_SRC_READ=13, S_SFU_SRC_CAPTURE=14,
        S_SFU_DST_READ=15, S_SFU_DST_CAPTURE=16, S_SFU_WRITE=17,
        S_PSUM_READ=18, S_PSUM_RESP=19, S_PSUM_WRITE=20;
    reg [4:0] state;
    reg [3:0] operation;
    reg [10:0] address, aux_address;
    reg [2:0] slot, shift_index;
    reg [255:0] write_data;
    reg kernel_ready;
    reg [255:0] sfu_source, sfu_destination;
    wire [255:0] sfu_result;
    wire [31:0] l0_weight_data, l0_act_data;
    wire [7:0] l0_weight_valid;
    wire act_valid;
    wire array_busy, array_out_valid;
    wire [255:0] array_out_data;
    wire [255:0] fifo_front;
    wire fifo_full, fifo_empty;
    wire [1:0] fifo_count;
    wire exec_start = (state == S_EXEC_START) && !rst;
    wire fifo_push = (state == S_EXEC_WAIT) && array_out_valid && !rst;
    wire fifo_pop = (state == S_OFIFO_STORE) && !rst;
    assign cmd_ready = (state == S_IDLE) && !rst;
    assign busy = (state != S_IDLE);

    course_l0 u_l0 (
        .clk(clk), .rst(rst),
        .weight_we((state == S_L0_CAPTURE) && !rst), .weight_slot(slot),
        .write_data(l1_rdata), .weight_read_slot(shift_index),
        .weight_data(l0_weight_data), .weight_valid(l0_weight_valid),
        .act_we((state == S_ACT_CAPTURE) && !rst), .act_consume(exec_start),
        .act_data(l0_act_data), .act_valid(act_valid)
    );
    course_ws_array #(.ACT_UNSIGNED(ACT_UNSIGNED)) u_array (
        .clk(clk), .rst(rst),
        .weight_shift((state == S_KERNEL_SHIFT) && !rst),
        .weight_data(l0_weight_data), .start(exec_start), .act_data(l0_act_data),
        .busy(array_busy), .out_valid(array_out_valid), .out_data(array_out_data)
    );
    course_ofifo u_ofifo (
        .clk(clk), .rst(rst), .push(fifo_push), .pop(fifo_pop),
        .push_data(array_out_data), .front_data(fifo_front),
        .full(fifo_full), .empty(fifo_empty), .count(fifo_count)
    );
    course_sfu u_sfu (
        .relu(operation == 4'd9), .source(sfu_source),
        .destination(sfu_destination), .result(sfu_result)
    );

    // SRAM addresses count packed words, not bytes. Unused command fields and
    // high L1_WRITE data bits are ignored. Caller initializes every read word.
    // HW7 reads latch the address at the READ edge; the following RESP/CAPTURE
    // edge consumes Q. Write-edge changes to Q are not used as read responses.
    always @* begin
        l1_en = 1'b0;
        l1_we = 1'b0;
        l1_addr = address;
        l1_wdata = write_data[31:0];
        psum_en = 1'b0;
        psum_we = 1'b0;
        psum_addr = address;
        psum_wdata = write_data;
        // Reset aborts the command without modifying either scratchpad.
        if (!rst) begin
            case (state)
                S_L1_WRITE: begin l1_en=1'b1; l1_we=1'b1; end
                S_L1_READ, S_L0_READ, S_ACT_READ: l1_en=1'b1;
                S_OFIFO_STORE: begin
                    psum_en=1'b1; psum_we=1'b1; psum_wdata=fifo_front;
                end
                S_SFU_SRC_READ, S_PSUM_READ: psum_en=1'b1;
                S_SFU_DST_READ: begin psum_en=1'b1; psum_addr=aux_address; end
                S_SFU_WRITE: begin
                    psum_en=1'b1; psum_we=1'b1; psum_wdata=sfu_result;
                    psum_addr=(operation == 4'd9) ? address : aux_address;
                end
                S_PSUM_WRITE: begin psum_en=1'b1; psum_we=1'b1; end
                default: begin end
            endcase
        end
    end

    always @(posedge clk) begin
        if (rst) begin
            state <= S_IDLE;
            operation <= 4'b0;
            address <= 11'b0;
            aux_address <= 11'b0;
            slot <= 3'b0;
            shift_index <= 3'b0;
            write_data <= 256'b0;
            kernel_ready <= 1'b0;
            sfu_source <= 256'b0;
            sfu_destination <= 256'b0;
            done <= 1'b0;
            error <= 1'b0;
            error_code <= 4'b0;
            rd_valid <= 1'b0;
            rd_data <= 256'b0;
        end else begin
            done <= 1'b0;
            rd_valid <= 1'b0;
            case (state)
                S_IDLE: if (cmd_valid) begin
                    operation <= cmd;
                    address <= cmd_addr;
                    aux_address <= cmd_aux_addr;
                    slot <= cmd_slot;
                    write_data <= cmd_data;
                    state <= S_DISPATCH;
                end
                S_DISPATCH: begin
                    case (operation)
                        4'd1: state <= S_L1_WRITE;
                        4'd2: state <= S_L1_READ;
                        4'd3: state <= S_L0_READ;
                        4'd4: begin
                            if (&l0_weight_valid) begin
                                shift_index <= 3'b0;
                                state <= S_KERNEL_SHIFT;
                            end else begin
                                if (!error) error_code <= 4'd2;
                                error <= 1'b1; done <= 1'b1; state <= S_IDLE;
                            end
                        end
                        4'd5: state <= S_ACT_READ;
                        4'd6: begin
                            if (!kernel_ready || !act_valid) begin
                                if (!error) error_code <= 4'd2;
                                error <= 1'b1; done <= 1'b1; state <= S_IDLE;
                            end else if (fifo_full) begin
                                if (!error) error_code <= 4'd3;
                                error <= 1'b1; done <= 1'b1; state <= S_IDLE;
                            end else state <= S_EXEC_START;
                        end
                        4'd7: begin
                            if (fifo_empty) begin
                                if (!error) error_code <= 4'd2;
                                error <= 1'b1; done <= 1'b1; state <= S_IDLE;
                            end else state <= S_OFIFO_STORE;
                        end
                        4'd8, 4'd9: state <= S_SFU_SRC_READ;
                        4'd10: state <= S_PSUM_READ;
                        4'd11: state <= S_PSUM_WRITE;
                        default: begin
                            if (!error) error_code <= 4'd1;
                            error <= 1'b1; done <= 1'b1; state <= S_IDLE;
                        end
                    endcase
                end
                S_L1_WRITE, S_PSUM_WRITE: begin done<=1'b1; state<=S_IDLE; end
                S_L1_READ: state <= S_L1_RESP;
                S_L1_RESP: begin
                    rd_data <= {224'b0, l1_rdata};
                    rd_valid <= 1'b1; done <= 1'b1; state <= S_IDLE;
                end
                S_L0_READ: state <= S_L0_CAPTURE;
                S_L0_CAPTURE: begin
                    kernel_ready <= 1'b0;
                    done <= 1'b1; state <= S_IDLE;
                end
                S_KERNEL_SHIFT: begin
                    if (shift_index == 3'd7) begin
                        kernel_ready <= 1'b1;
                        done <= 1'b1; state <= S_IDLE;
                    end else shift_index <= shift_index + 1'b1;
                end
                S_ACT_READ: state <= S_ACT_CAPTURE;
                S_ACT_CAPTURE: begin done<=1'b1; state<=S_IDLE; end
                S_EXEC_START: state <= S_EXEC_WAIT;
                S_EXEC_WAIT: if (array_out_valid) begin done<=1'b1; state<=S_IDLE; end
                S_OFIFO_STORE: begin done<=1'b1; state<=S_IDLE; end
                S_SFU_SRC_READ: state <= S_SFU_SRC_CAPTURE;
                S_SFU_SRC_CAPTURE: begin
                    sfu_source <= psum_rdata;
                    state <= (operation == 4'd9) ? S_SFU_WRITE : S_SFU_DST_READ;
                end
                S_SFU_DST_READ: state <= S_SFU_DST_CAPTURE;
                S_SFU_DST_CAPTURE: begin
                    sfu_destination <= psum_rdata;
                    state <= S_SFU_WRITE;
                end
                S_SFU_WRITE: begin done<=1'b1; state<=S_IDLE; end
                S_PSUM_READ: state <= S_PSUM_RESP;
                S_PSUM_RESP: begin
                    rd_data <= psum_rdata;
                    rd_valid <= 1'b1; done <= 1'b1; state <= S_IDLE;
                end
                default: begin
                    if (!error) error_code <= 4'd1;
                    error <= 1'b1; done <= 1'b1; state <= S_IDLE;
                end
            endcase
        end
    end
endmodule
