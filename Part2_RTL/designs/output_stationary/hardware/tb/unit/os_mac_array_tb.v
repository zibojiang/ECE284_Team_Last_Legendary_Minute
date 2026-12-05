`timescale 1ns/1ps
`default_nettype none

// Independent arithmetic and cycle scoreboard for the output-stationary array.
// Stimulus changes on falling edges; observations occur after rising-edge NBA
// updates. Expected sums use integer arithmetic, not RTL helpers. Operands are
// random garbage whenever no token is presented, so a design that accumulates
// them without a token fails.
// Parameters may be overridden at compilation to check rectangular arrays.
module os_mac_array_tb;
    parameter ROWS = 8;
    parameter COLS = 8;
    localparam BW = 4;
    localparam PSUM_W = 32;
    localparam TILE_TOKENS = 72; // Nine kernel positions x eight input channels.

    reg clk;
    reg reset;
    reg [ROWS*BW-1:0] in_act;
    reg [COLS*BW-1:0] in_weight;
    reg in_valid;
    reg in_shift;
    wire [COLS*PSUM_W-1:0] out_data;
    wire busy;

    integer model [0:ROWS*COLS-1];
    integer last_act [0:ROWS-1];
    integer last_weight [0:COLS-1];
    integer tokens;
    integer unloads;
    integer cycle_count;
    integer last_busy_cycle;
    integer checked;
    integer failures;
    integer seed;
    integer i;

    os_mac_array #(
        .BW(BW), .PSUM_W(PSUM_W), .ROWS(ROWS), .COLS(COLS)
    ) dut (
        .clk(clk), .reset(reset), .in_act(in_act), .in_weight(in_weight),
        .in_valid(in_valid), .in_shift(in_shift),
        .out_data(out_data), .busy(busy)
    );

    always #5 clk = ~clk;

    // A token presented before edge n keeps the array busy through the cycle
    // in which the far corner forwards it, i.e. ROWS+COLS-2 edges later.
    always @(posedge clk) begin
        cycle_count = cycle_count + 1;
        if (reset)
            last_busy_cycle = 0;
        else if (in_valid)
            last_busy_cycle = cycle_count + ROWS + COLS - 2;
        #1;
        if (!reset && busy !== (cycle_count <= last_busy_cycle)) begin
            $display("FAIL busy at cycle %0d: actual=%b expected=%b",
                     cycle_count, busy, cycle_count <= last_busy_cycle);
            failures = failures + 1;
        end
    end

    task drive_garbage;
        integer lane;
        begin
            for (lane = 0; lane < ROWS; lane = lane + 1)
                in_act[lane*BW +: BW] = $random(seed);
            for (lane = 0; lane < COLS; lane = lane + 1)
                in_weight[lane*BW +: BW] = $random(seed);
        end
    endtask

    task idle;
        input integer cycles;
        integer n;
        begin
            for (n = 0; n < cycles; n = n + 1) begin
                @(negedge clk);
                in_valid = 1'b0;
                in_shift = 1'b0;
                drive_garbage;
            end
        end
    endtask

    // kind 0: random operands. 1: largest positive product (15 * 7).
    // 2: largest negative product (15 * -8). 3: zero activations with random
    // weights. 4: random activations with zero weights.
    task token;
        input integer kind;
        integer row;
        integer col;
        integer value;
        begin
            @(negedge clk);
            in_valid = 1'b1;
            in_shift = 1'b0;
            for (row = 0; row < ROWS; row = row + 1) begin
                if (kind == 1 || kind == 2)
                    value = 15;
                else if (kind == 3)
                    value = 0;
                else
                    value = {$random(seed)} % 16;
                last_act[row] = value;
                in_act[row*BW +: BW] = value;
            end
            for (col = 0; col < COLS; col = col + 1) begin
                if (kind == 1)
                    value = 7;
                else if (kind == 2)
                    value = -8;
                else if (kind == 4)
                    value = 0;
                else
                    value = ({$random(seed)} % 16) - 8;
                last_weight[col] = value;
                in_weight[col*BW +: BW] = value;
            end
            for (row = 0; row < ROWS; row = row + 1)
                for (col = 0; col < COLS; col = col + 1)
                    model[row*COLS+col] = model[row*COLS+col] +
                        last_act[row]*last_weight[col];
            tokens = tokens + 1;
        end
    endtask

    // Only the bottom row is visible at out_data. With a cleared array, the
    // product of one token must appear in column c exactly ROWS-1+c edges
    // after the edge that samples the token, and not one edge earlier.
    task timed_token;
        integer edge_index;
        integer col;
        integer actual;
        integer expected;
        begin
            token(0);
            for (edge_index = 0; edge_index < ROWS + COLS; edge_index = edge_index + 1) begin
                @(posedge clk);
                #1;
                for (col = 0; col < COLS; col = col + 1) begin
                    actual = $signed(out_data[col*PSUM_W +: PSUM_W]);
                    if (edge_index >= ROWS - 1 + col)
                        expected = last_act[ROWS-1]*last_weight[col];
                    else
                        expected = 0;
                    if (actual !== expected) begin
                        $display("FAIL timing edge %0d col %0d: actual=%0d expected=%0d",
                                 edge_index, col, actual, expected);
                        failures = failures + 1;
                    end
                    checked = checked + 1;
                end
                @(negedge clk);
                in_valid = 1'b0;
                drive_garbage;
            end
        end
    endtask

    // Wait for the pipeline, then shift every row out and compare it. The
    // bottom row leaves first; afterwards the array must hold only zeros.
    task unload;
        integer step;
        integer col;
        integer actual;
        integer expected;
        begin
            idle(ROWS + COLS);
            if (busy !== 1'b0) begin
                $display("FAIL array still busy before unload %0d", unloads);
                failures = failures + 1;
            end
            for (step = 0; step < ROWS; step = step + 1) begin
                @(negedge clk);
                in_valid = 1'b0;
                in_shift = 1'b1;
                drive_garbage;
                #1;
                for (col = 0; col < COLS; col = col + 1) begin
                    actual = $signed(out_data[col*PSUM_W +: PSUM_W]);
                    expected = model[(ROWS-1-step)*COLS+col];
                    if (actual !== expected) begin
                        $display("FAIL unload %0d row %0d col %0d: actual=%0d expected=%0d",
                                 unloads, ROWS-1-step, col, actual, expected);
                        failures = failures + 1;
                    end
                    checked = checked + 1;
                end
            end
            @(negedge clk);
            in_shift = 1'b0;
            #1;
            if (out_data !== {COLS*PSUM_W{1'b0}}) begin
                $display("FAIL unload %0d left a nonzero bottom row", unloads);
                failures = failures + 1;
            end
            for (step = 0; step < ROWS*COLS; step = step + 1)
                model[step] = 0;
            unloads = unloads + 1;
        end
    endtask

    initial begin
        clk = 1'b0;
        reset = 1'b1;
        in_act = {ROWS*BW{1'b0}};
        in_weight = {COLS*BW{1'b0}};
        in_valid = 1'b0;
        in_shift = 1'b0;
        tokens = 0;
        unloads = 0;
        cycle_count = 0;
        last_busy_cycle = 0;
        checked = 0;
        failures = 0;
        seed = 32'h28402026;
        for (i = 0; i < ROWS*COLS; i = i + 1)
            model[i] = 0;

        idle(3);
        reset = 1'b0;
        // A reset array unloads zeros even though garbage was on its inputs.
        unload;

        // Skew alignment, then the rest of one complete tile.
        timed_token;
        for (i = 1; i < TILE_TOKENS; i = i + 1)
            token(0);
        unload;

        // Both signed extremes of a full 3x3x8 window: 7560 and -8640.
        for (i = 0; i < TILE_TOKENS; i = i + 1)
            token(1);
        unload;
        for (i = 0; i < TILE_TOKENS; i = i + 1)
            token(2);
        unload;

        // Bubbles inside a burst must not disturb neighbouring tokens.
        for (i = 0; i < 40; i = i + 1) begin
            token(0);
            if ((i % 5) == 3)
                idle(1);
            if ((i % 11) == 8)
                idle(3);
        end
        unload;

        // Sums persist across idle gaps longer than the pipeline, as between
        // two kernel positions. Zero operands contribute nothing.
        for (i = 0; i < 8; i = i + 1)
            token(0);
        idle(ROWS + COLS + 3);
        for (i = 0; i < 8; i = i + 1)
            token(3 + (i % 2));
        for (i = 0; i < 8; i = i + 1)
            token(0);
        unload;

        // Reset with tokens still in flight clears operands and sums alike.
        for (i = 0; i < 10; i = i + 1)
            token(0);
        @(negedge clk);
        reset = 1'b1;
        in_valid = 1'b0;
        idle(3);
        for (i = 0; i < ROWS*COLS; i = i + 1)
            model[i] = 0;
        reset = 1'b0;
        unload;
        for (i = 0; i < 5; i = i + 1)
            token(0);
        unload;

        if (failures == 0) begin
            $display("PASS os_mac_array_tb: %0dx%0d, %0d tokens, %0d unloads, %0d signed sums, cycle/busy checks",
                     ROWS, COLS, tokens, unloads, checked);
            $finish;
        end else begin
            $display("FAIL os_mac_array_tb: %0d failures", failures);
            $finish_and_return(1);
        end
    end

    initial begin
        #200000;
        $display("FAIL os_mac_array_tb: timeout");
        $finish_and_return(1);
    end
endmodule

`default_nettype wire
