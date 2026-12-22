`timescale 1ns/1ps
`default_nettype none

// Fused-schedule controller for one complete eight-output-channel tile.
// Fixed workload: Cin=8, Cout=8, H=W=4, K=3, pad=1, W4A4, signed psum32.
//
// Drop-in replacement for ../../autonomous/rtl/tile_sequencer.v: same module
// name, ports, host memory map (36 padded activation words in XMEM[0:35], 72
// weight words in XMEM[1024:1095], final ReLU outputs in PMEM[512:527]) and the
// same unmodified arithmetic core. Compile exactly one of the two files.
//
// What changes is only WHEN the existing core controls are issued:
//   1. Each tap launches the 16 activation vectors its 4x4 outputs use, not all
//      36 padded positions (20 of those results were never read).
//   2. One XMEM read is issued on every clock; its L0 push follows one clock
//      later and its L0 pop (weight load or execute) two clocks later, so the
//      three stages of consecutive vectors overlap.
//   3. Taps follow each other without waiting for the array to empty. A load
//      token carries its target column and travels the same registers as the
//      execute tokens, so stream order alone keeps old vectors on old weights.
//   4. OFIFO vectors are popped into PMEM as soon as they are complete, while
//      later vectors are still being launched. Partial sums use PMEM[tap*16+pixel].
//   5. The SFU pass issues one PMEM access per clock: the nine tap reads are
//      back-to-back, and the previous pixel's ReLU and ReLU write share clocks
//      with the next pixel's accumulation.
//
// No status input feeds back combinationally except ofifo_valid, which is a
// function of FIFO registers only. array_busy is deliberately unused.
//
// The raw observation is a registered simulation/debug event from the read that
// ReLU already requires. It is not a host output port or a free data-transfer
// path. Applications can leave these diagnostic outputs unconnected.
module tile_sequencer (
    input  wire         clk,
    input  wire         reset,
    input  wire         start,
    input  wire         array_busy,
    input  wire         l0_ready,
    input  wire         l0_full,
    input  wire         ofifo_valid,
    input  wire [255:0] pmem_data,
    output wire         busy,
    output wire         done,
    output reg          error,
    output reg  [33:0]  inst,
    output reg          acc_clear,
    output reg          sfu_relu,
    output reg  [1:0]   pmem_write_sel,
    output reg          cmd_valid,
    output wire         execute_valid,
    output reg  [3:0]   phase,
    output reg          raw_valid,
    output reg  [3:0]   raw_pixel,
    output reg  [255:0] raw_data
);
    localparam [33:0] IDLE_INST =
        (34'd1 << 32) | (34'd1 << 31) |
        (34'd1 << 19) | (34'd1 << 18);
    localparam [2:0] S_IDLE = 0, S_STREAM = 1, S_SFU = 2, S_TAIL = 3,
                     S_DONE = 4, S_FAULT = 5;
    localparam [7:0] STORES = 8'd144;      // 9 taps x 16 output pixels
    // Diagnostics: 0 idle, 3 operand stream (reads, pushes, loads, executes,
    // overlapped partial writeback), 4 remaining partial writeback only,
    // 5 SFU, 6 completed, 15 fault.

    reg [2:0] state;

    // Operand stream. A tap is 24 tokens: 8 weight words, then 16 activation
    // words. rd_* describe the token whose XMEM read is issued this clock;
    // push_* and pop_* follow it down the read -> L0 push -> L0 pop pipeline.
    reg       rd_active;
    reg [1:0] rd_ky;
    reg [1:0] rd_kx;
    reg [3:0] rd_tap;                      // ky*3+kx
    reg [4:0] rd_token;                    // 0..7 weights, 8..23 activations
    reg       push_valid;
    reg       push_activation;
    reg       pop_valid;
    reg       pop_activation;

    // Partial writeback. Vectors leave the OFIFO in launch order, so the
    // running count is also the PMEM address tap*16+pixel.
    reg [7:0] store_count;
    reg [5:0] stall;

    // SFU pass.
    reg [3:0] pixel;
    reg [3:0] step;

    wire        rd_activation = rd_token[4] | rd_token[3];
    // Pixel is y*4+x = rd_token-8, hence y = {token[4], token[2]}.
    wire [2:0]  rd_row = {rd_token[4], rd_token[2]} + rd_ky;   // 0..5
    wire [2:0]  rd_column = rd_token[1:0] + rd_kx;             // 0..5
    wire [10:0] activation_address =
        {rd_row, 2'b00} + {rd_row, 1'b0} + rd_column;          // row*6+column
    wire [10:0] weight_address = {1'b1, 3'b000, rd_tap, rd_token[2:0]};
    wire [10:0] output_address = 11'd512 + pixel;
    wire [10:0] previous_output_address = 11'd511 + pixel;

    wire stream_idle = !rd_active && !push_valid && !pop_valid;
    wire store_now = (state == S_STREAM) && ofifo_valid &&
                     (store_count != STORES);
    wire bad_resource = (state == S_STREAM) &&
        ((push_valid && l0_full) || (pop_valid && !l0_ready) || (&stall));

    assign busy = (state != S_IDLE) && (state != S_DONE);
    assign done = state == S_DONE;
    assign execute_valid = cmd_valid && inst[1] && inst[3];

    always @* begin
        inst = IDLE_INST;
        acc_clear = 1'b0;
        sfu_relu = 1'b0;
        pmem_write_sel = 2'd0;
        phase = 4'd0;
        if (!reset) begin
            case (state)
                S_STREAM: begin
                    phase = stream_idle ? 4'd4 : 4'd3;
                    if (rd_active) begin
                        inst[19:18] = 2'b01;
                        inst[17:7] = rd_activation ? activation_address
                                                   : weight_address;
                    end
                    if (push_valid)
                        inst[2] = 1'b1;
                    if (pop_valid) begin
                        inst[3] = 1'b1;
                        if (pop_activation) inst[1] = 1'b1;
                        else inst[0] = 1'b1;
                    end
                    if (store_now) begin
                        inst[6] = 1'b1;
                        inst[32:31] = 2'b00;
                        inst[30:20] = {3'd0, store_count};
                    end
                end
                S_SFU: begin
                    phase = 4'd5;
                    case (step)
                        // Tap 0 read. The accumulator is free: its previous
                        // sum was stored at step 10. The read issued at step 11
                        // of the previous pixel is consumed by ReLU here.
                        4'd0: begin
                            inst[32:31] = 2'b01;
                            inst[30:20] = {7'd0, pixel};
                            acc_clear = 1'b1;
                            sfu_relu = pixel != 4'd0;
                        end
                        // Last add needs no PMEM access; the port stores the
                        // previous pixel's registered ReLU value instead.
                        4'd9: begin
                            inst[33] = 1'b1;
                            if (pixel != 4'd0) begin
                                inst[32:31] = 2'b00;
                                inst[30:20] = previous_output_address;
                                pmem_write_sel = 2'd2;
                            end
                        end
                        4'd10: begin
                            inst[32:31] = 2'b00;
                            inst[30:20] = output_address;
                            pmem_write_sel = 2'd1;
                        end
                        4'd11: begin
                            inst[32:31] = 2'b01;
                            inst[30:20] = output_address;
                        end
                        // Steps 1..8: add the previous tap, read the next one.
                        default: begin
                            inst[33] = 1'b1;
                            inst[32:31] = 2'b01;
                            inst[30:20] = {3'd0, step, pixel};
                        end
                    endcase
                end
                S_TAIL: begin
                    phase = 4'd5;
                    if (step == 4'd0) begin
                        sfu_relu = 1'b1;
                    end else begin
                        inst[32:31] = 2'b00;
                        inst[30:20] = 11'd527;
                        pmem_write_sel = 2'd2;
                    end
                end
                S_DONE: phase = 4'd6;
                S_FAULT: phase = 4'd15;
                default: begin end
            endcase
        end
        cmd_valid = (inst != IDLE_INST) || acc_clear || sfu_relu;
    end

    always @(posedge clk) begin
        if (reset) begin
            state <= S_IDLE;
            rd_active <= 1'b0;
            rd_ky <= 2'd0;
            rd_kx <= 2'd0;
            rd_tap <= 4'd0;
            rd_token <= 5'd0;
            push_valid <= 1'b0;
            push_activation <= 1'b0;
            pop_valid <= 1'b0;
            pop_activation <= 1'b0;
            store_count <= 8'd0;
            stall <= 6'd0;
            pixel <= 4'd0;
            step <= 4'd0;
            error <= 1'b0;
            raw_valid <= 1'b0;
            raw_pixel <= 4'd0;
            raw_data <= 256'd0;
        end else begin
            raw_valid <= 1'b0;
            if (bad_resource) begin
                error <= 1'b1;
                state <= S_FAULT;
            end else begin
                case (state)
                    S_IDLE: if (start) begin
                        rd_active <= 1'b1;
                        rd_ky <= 2'd0;
                        rd_kx <= 2'd0;
                        rd_tap <= 4'd0;
                        rd_token <= 5'd0;
                        push_valid <= 1'b0;
                        pop_valid <= 1'b0;
                        store_count <= 8'd0;
                        stall <= 6'd0;
                        pixel <= 4'd0;
                        step <= 4'd0;
                        state <= S_STREAM;
                    end
                    S_STREAM: begin
                        push_valid <= rd_active;
                        push_activation <= rd_activation;
                        pop_valid <= push_valid;
                        pop_activation <= push_activation;
                        if (rd_active) begin
                            if (rd_token == 5'd23) begin
                                rd_token <= 5'd0;
                                if (rd_tap == 4'd8) begin
                                    rd_active <= 1'b0;
                                end else begin
                                    rd_tap <= rd_tap + 1'b1;
                                    if (rd_kx == 2'd2) begin
                                        rd_kx <= 2'd0;
                                        rd_ky <= rd_ky + 1'b1;
                                    end else begin
                                        rd_kx <= rd_kx + 1'b1;
                                    end
                                end
                            end else begin
                                rd_token <= rd_token + 1'b1;
                            end
                        end
                        if (store_now) begin
                            store_count <= store_count + 1'b1;
                            stall <= 6'd0;
                            if (store_count == STORES - 1'b1)
                                state <= S_SFU;
                        end else if (stream_idle) begin
                            // Every launched vector must reach the OFIFO; a
                            // missing one becomes a visible fault, not a hang.
                            stall <= stall + 1'b1;
                        end
                    end
                    S_SFU: begin
                        if (step == 4'd0 && pixel != 4'd0) begin
                            raw_valid <= 1'b1;
                            raw_pixel <= pixel - 1'b1;
                            raw_data <= pmem_data;
                        end
                        if (step == 4'd11) begin
                            step <= 4'd0;
                            if (pixel == 4'd15) state <= S_TAIL;
                            else pixel <= pixel + 1'b1;
                        end else begin
                            step <= step + 1'b1;
                        end
                    end
                    S_TAIL: begin
                        if (step == 4'd0) begin
                            raw_valid <= 1'b1;
                            raw_pixel <= 4'd15;
                            raw_data <= pmem_data;
                            step <= 4'd1;
                        end else begin
                            state <= S_DONE;
                        end
                    end
                    S_DONE: begin end // Release/allocate resets the controller.
                    default: begin error <= 1'b1; state <= S_FAULT; end
                endcase
            end
        end
    end
endmodule

`default_nettype wire
