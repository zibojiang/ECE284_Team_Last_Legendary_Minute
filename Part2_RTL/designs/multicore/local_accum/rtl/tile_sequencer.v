`timescale 1ns/1ps
`default_nettype none

// Fixed 8x8 W4A4 convolution, 4x4 output, nine taps, padding one.
// Preserve the fused issue order and overlap OFIFO reduction with issue.
// This module must be paired with local_accum/core.v.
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
    output wire         acc_clear,
    output wire         sfu_relu,
    output wire [1:0]   pmem_write_sel,
    output wire         cmd_valid,
    output wire         execute_valid,
    output reg  [3:0]   phase,
    output reg          raw_valid,
    output reg  [3:0]   raw_pixel,
    output reg  [255:0] raw_data
);
    localparam [33:0] IDLE_INST = (34'd3 << 31) | (34'd3 << 18);
    localparam [1:0] IDLE = 0, STREAM = 1, COMPLETE = 2, FAULT = 3;
    reg [1:0] state;
    reg rd_active, push_valid, pop_valid, push_activation, pop_activation;
    reg [1:0] ky, kx;
    reg [3:0] tap;
    reg [4:0] token;
    reg [7:0] store_count;
    reg [5:0] stall;

    // Each tap comprises eight weights followed by 16 pixel vectors.
    // For token 8..23 the two high bits of (token-8) are {token[4],token[2]}.
    wire activation = token >= 5'd8;
    wire [2:0] y = {token[4],token[2]} + ky;
    wire [2:0] x = token[1:0] + kx;
    wire [10:0] input_addr = {y,2'b00} + {y,1'b0} + x;
    wire [10:0] weight_addr = {4'b1000,tap,token[2:0]};
    wire drain = !rd_active && !push_valid && !pop_valid;
    wire store = (state == STREAM) && ofifo_valid;

    assign acc_clear = 1'b0;
    assign sfu_relu = 1'b0;
    assign pmem_write_sel = 2'b00;
    assign busy = (state == STREAM) || (state == FAULT);
    assign done = state == COMPLETE;
    assign cmd_valid = inst != IDLE_INST;
    assign execute_valid = inst[3] && inst[1];

    always @* begin
        inst = IDLE_INST;
        phase = 4'd0;
        if (!reset) begin
            case (state)
                STREAM: begin
                    phase = drain ? 4'd4 : 4'd3;
                    if (rd_active) begin
                        inst[19:18] = 2'b01;
                        inst[17:7] = activation ? input_addr : weight_addr;
                    end
                    inst[2] = push_valid;
                    if (pop_valid) begin
                        inst[3] = 1'b1;
                        inst[1:0] = pop_activation ? 2'b10 : 2'b01;
                    end
                    if (store) begin
                        inst[6] = 1'b1;
                        inst[32:31] = 2'b00;
                        inst[30:20] = {3'd0,store_count};
                    end
                end
                COMPLETE: phase = 4'd6;
                FAULT: phase = 4'd15;
                default: begin end
            endcase
        end
    end

    // Ownership changes pulse reset before reuse, so every START is issued
    // from a freshly reset IDLE state. The wrapper checks array_busy on release.
    always @(posedge clk) begin
        if (reset) begin
            state <= IDLE;
            rd_active <= 1'b0;
            ky <= 0;
            kx <= 0;
            tap <= 0;
            token <= 0;
            push_valid <= 0;
            push_activation <= 0;
            pop_valid <= 0;
            pop_activation <= 0;
            store_count <= 0;
            stall <= 0;
            error <= 0;
            raw_valid <= 0;
            raw_pixel <= 0;
            raw_data <= 0;
        end else begin
            raw_valid <= 1'b0;
            if (state == IDLE && start) begin
                rd_active <= 1'b1;
                state <= STREAM;
            end else if (state == STREAM) begin
                push_valid <= rd_active;
                push_activation <= activation;
                pop_valid <= push_valid;
                pop_activation <= push_activation;
                if (rd_active) begin
                    if (token == 5'd23) begin
                        token <= 0;
                        if (tap == 4'd8)
                            rd_active <= 1'b0;
                        else begin
                            tap <= tap + 1'b1;
                            if (kx == 2'd2) begin
                                kx <= 0;
                                ky <= ky + 1'b1;
                            end else kx <= kx + 1'b1;
                        end
                    end else token <= token + 1'b1;
                end
                if ((push_valid && l0_full) || (pop_valid && !l0_ready) || (&stall)) begin
                    state <= FAULT;
                    error <= 1'b1;
                end else if (store) begin
                    stall <= 0;
                    store_count <= store_count + 1'b1;
                    // Pop order is tap*16+pixel. The final 16 writes are
                    // already complete raw results, including the current tap.
                    if (store_count[7]) begin
                        raw_valid <= 1'b1;
                        raw_pixel <= store_count[3:0];
                        raw_data <= pmem_data;
                    end
                    if (store_count == 8'd143)
                        state <= COMPLETE;
                end else if (drain) begin
                    stall <= stall + 1'b1;
                end
            end
        end
    end
endmodule

`default_nettype wire
