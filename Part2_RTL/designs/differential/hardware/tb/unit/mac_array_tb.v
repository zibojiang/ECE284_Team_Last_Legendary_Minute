`timescale 1ns/1ps
`default_nettype none

// Independent arithmetic and cycle scoreboard for the systolic array.
// Stimulus changes on falling edges; observations occur after rising-edge NBA
// updates. The expected dot products use integer arithmetic, not RTL helpers.
// Execute tokens carry their activation type: unsigned, or signed for a
// differential input. Load tokens and bubbles drive the type bit high to show
// that it matters only for the token it accompanies.
// Parameters may be overridden at compilation to check rectangular arrays.
module mac_array_tb;
    parameter ROWS = 8;
    parameter COLS = 8;
    parameter COL_W = 3;
    localparam BW = 4;
    localparam PSUM_W = 32;
    localparam MAX_TRANSACTIONS = 256;

    reg clk;
    reg reset;
    reg [ROWS*BW-1:0] in_data;
    reg in_valid;
    reg in_load;
    reg in_signed;
    reg [COL_W-1:0] in_col;
    wire [COLS*PSUM_W-1:0] out_data;
    wire [COLS-1:0] out_valid;
    wire busy;

    integer weights [0:ROWS*COLS-1];
    integer expected [0:MAX_TRANSACTIONS*COLS-1];
    integer due_cycle [0:MAX_TRANSACTIONS*COLS-1];
    integer received [0:COLS-1];
    integer sent;
    integer cycle_count;
    integer last_busy_cycle;
    integer checked;
    integer failures;
    integer monitor_col;
    integer monitor_index;
    integer actual;
    integer i;
    integer phase;
    reg expected_valid;

    mac_array #(
        .BW(BW), .PSUM_W(PSUM_W), .ROWS(ROWS),
        .COLS(COLS), .COL_W(COL_W)
    ) dut (
        .clk(clk), .reset(reset), .in_data(in_data),
        .in_valid(in_valid), .in_load(in_load), .in_signed(in_signed),
        .in_col(in_col),
        .out_data(out_data), .out_valid(out_valid), .busy(busy)
    );

    always #5 clk = ~clk;

    // This also checks the full busy lifetime of load tokens, which must not
    // produce output-valid pulses but must keep the fence asserted in flight.
    always @(posedge clk) begin
        cycle_count = cycle_count + 1;
        if (reset)
            last_busy_cycle = 0;
        else if (in_valid)
            last_busy_cycle = cycle_count + ROWS + COLS - 2;
        #1;
        if (!reset) begin
            if (busy !== (cycle_count <= last_busy_cycle)) begin
                $display("FAIL busy at cycle %0d: actual=%b expected=%b",
                         cycle_count, busy, cycle_count <= last_busy_cycle);
                failures = failures + 1;
            end
            for (monitor_col = 0; monitor_col < COLS;
                 monitor_col = monitor_col + 1) begin
                monitor_index = received[monitor_col]*COLS + monitor_col;
                expected_valid = (received[monitor_col] < sent) &&
                    (due_cycle[monitor_index] == cycle_count);
                if (out_valid[monitor_col] !== expected_valid) begin
                    $display("FAIL valid at cycle %0d col %0d: actual=%b expected=%b",
                             cycle_count, monitor_col,
                             out_valid[monitor_col], expected_valid);
                    failures = failures + 1;
                end
                if (expected_valid) begin
                    actual = $signed(out_data[monitor_col*PSUM_W +: PSUM_W]);
                    if (actual !== expected[monitor_index]) begin
                        $display("FAIL result cycle %0d col %0d: actual=%0d expected=%0d",
                                 cycle_count, monitor_col,
                                 actual, expected[monitor_index]);
                        failures = failures + 1;
                    end
                    received[monitor_col] = received[monitor_col] + 1;
                    checked = checked + 1;
                end
            end
        end else if (out_valid !== {COLS{1'b0}}) begin
            $display("FAIL reset left a valid output");
            failures = failures + 1;
        end
    end

    task idle;
        input integer cycles;
        integer n;
        begin
            for (n = 0; n < cycles; n = n + 1) begin
                @(negedge clk);
                in_valid = 1'b0;
                in_load = 1'b0;
                in_signed = 1'b1;
                in_data = {ROWS*BW{1'b0}};
            end
        end
    endtask

    // The first configuration explicitly exercises both signed extrema. All
    // other lanes vary by input AND output channel to detect swapped indices.
    task load_weights;
        input integer configuration;
        integer col;
        integer row;
        integer value;
        begin
            for (col = 0; col < COLS; col = col + 1) begin
                @(negedge clk);
                in_valid = 1'b1;
                in_load = 1'b1;
                in_signed = 1'b1;
                in_col = col;
                for (row = 0; row < ROWS; row = row + 1) begin
                    if (configuration == 0 && col == 0)
                        value = -8;
                    else if (configuration == 0 && col == 1)
                        value = 7;
                    else
                        value = ((col*5 + row*3 + configuration*7) % 16) - 8;
                    weights[col*ROWS+row] = value;
                    in_data[row*BW +: BW] = value;
                end
            end
            idle(ROWS+COLS+2);
        end
    endtask

    // The same four-bit pattern is 0..15 as an unsigned activation and
    // -8..7 as a signed one. Vector 100 is the pattern 1000 in every lane:
    // 8 unsigned, -8 signed.
    task execute_mode;
        input integer vector_id;
        input integer signed_mode;
        integer row;
        integer col;
        integer value;
        integer dot_product;
        integer activation_values [0:ROWS-1];
        begin
            @(negedge clk);
            in_valid = 1'b1;
            in_load = 1'b0;
            in_signed = (signed_mode != 0);
            in_col = {COL_W{1'b0}};
            for (row = 0; row < ROWS; row = row + 1) begin
                if (vector_id == 0)
                    value = 15;
                else if (vector_id == 1)
                    value = 0;
                else if (vector_id == 100)
                    value = 8;
                else
                    value = (vector_id*7 + row*11 + 3) % 16;
                in_data[row*BW +: BW] = value;
                if (signed_mode != 0 && value >= 8)
                    value = value - 16;
                activation_values[row] = value;
            end
            for (col = 0; col < COLS; col = col + 1) begin
                dot_product = 0;
                for (row = 0; row < ROWS; row = row + 1)
                    dot_product = dot_product +
                        activation_values[row]*weights[col*ROWS+row];
                expected[sent*COLS+col] = dot_product;
                due_cycle[sent*COLS+col] = cycle_count + ROWS + col;
            end
            sent = sent + 1;
        end
    endtask

    task execute;
        input integer vector_id;
        begin
            execute_mode(vector_id, 0);
        end
    endtask

    initial begin
        clk = 1'b0;
        reset = 1'b1;
        in_data = {ROWS*BW{1'b0}};
        in_valid = 1'b0;
        in_load = 1'b0;
        in_signed = 1'b0;
        in_col = {COL_W{1'b0}};
        sent = 0;
        cycle_count = 0;
        last_busy_cycle = 0;
        checked = 0;
        failures = 0;
        for (i = 0; i < COLS; i = i + 1)
            received[i] = 0;
        for (i = 0; i < ROWS*COLS; i = i + 1)
            weights[i] = 0;

        idle(3);
        reset = 1'b0;
        // Unloaded/reset weights must compute exactly zero.
        execute(0);
        idle(ROWS+COLS+2);

        for (phase = 0; phase < 2; phase = phase + 1) begin
            load_weights(phase);
            for (i = 0; i < 40; i = i + 1) begin
                execute(i);
                if ((i % 5) == 3)
                    idle(1);
                if ((i % 11) == 8)
                    idle(3);
            end
            idle(ROWS+COLS+2);
        end

        // Signed and unsigned tokens back to back, without a fence between
        // them, against weights that include -8 and 7. The pattern 1000 is
        // sent in both types, as is 1111 (vector 0: 15 or -1).
        load_weights(0);
        execute_mode(100, 1);
        execute_mode(100, 0);
        execute_mode(0, 1);
        execute_mode(0, 0);
        for (i = 2; i < 42; i = i + 1) begin
            execute_mode(i, (i % 3) != 0);
            if ((i % 7) == 5)
                idle(2);
        end
        idle(ROWS+COLS+2);

        // Reset again after using nonzero weights: the next execution must
        // return zero, proving weight storage participates in reset as well.
        @(negedge clk);
        reset = 1'b1;
        idle(3);
        for (i = 0; i < ROWS*COLS; i = i + 1)
            weights[i] = 0;
        reset = 1'b0;
        execute(0);
        idle(ROWS+COLS+3);
        for (i = 0; i < COLS; i = i + 1) begin
            if (received[i] != sent) begin
                $display("FAIL col %0d missing output: received=%0d sent=%0d",
                         i, received[i], sent);
                failures = failures + 1;
            end
        end
        if (failures == 0) begin
            $display("PASS mac_array_tb: %0dx%0d, %0d vectors, %0d signed results, cycle/valid/busy checks",
                     ROWS, COLS, sent, checked);
            $finish;
        end else begin
            $display("FAIL mac_array_tb: %0d failures", failures);
            $finish_and_return(1);
        end
    end

    initial begin
        #100000;
        $display("FAIL mac_array_tb: timeout");
        $finish_and_return(1);
    end
endmodule

`default_nettype wire
