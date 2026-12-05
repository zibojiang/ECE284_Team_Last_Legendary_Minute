`timescale 1ns / 1ps
`default_nettype none

// Self-checking tests use software-style queue scoreboards, not DUT internals.
// Run with vvp -N so that a failed check ($stop) has a nonzero process status.
module buffers_sfu_tb;
    reg clk;
    reg reset;
    integer checks;
    integer seed;
    integer iteration;
    integer lane;
    reg [255:0] stimulus;
    reg [255:0] stimulus_alt;
    reg [7:0] random_push;
    reg random_pop;

    reg fifo_push;
    reg fifo_pop;
    reg [7:0] fifo_din;
    wire [7:0] fifo_dout;
    wire fifo_full;
    wire fifo_empty;
    wire [7:0] single_dout;
    wire single_full;
    wire single_empty;
    wire [31:0] l0_dout;
    wire l0_full;
    wire l0_empty;

    reg [7:0] queue [0:2];
    integer queue_read;
    integer queue_write;
    integer queue_count;
    reg [7:0] single_value;
    integer single_count;
    integer full_rejections;
    integer full_replacements;
    integer empty_simultaneous;

    reg [7:0] of_push;
    reg of_pop;
    reg [255:0] of_din;
    wire [255:0] of_dout;
    wire of_ready;
    wire of_full;
    wire of_overflow;
    reg [31:0] lane_queue [0:23];
    integer lane_read [0:7];
    integer lane_write [0:7];
    integer lane_count [0:7];
    integer overflow_checks;

    reg acc_clear;
    reg acc_en;
    reg relu_en;
    reg acc_src;
    reg acc_shift;
    reg [255:0] sfu_din;
    reg [255:0] sfu_ofifo_din;
    wire [255:0] acc_out;
    wire [255:0] relu_out;
    reg [255:0] expected_acc;
    reg [255:0] expected_relu;

    function [31:0] l0_word;
        input [7:0] value;
        begin
            l0_word = {value, ~value, value ^ 8'ha5, value ^ 8'h5a};
        end
    endfunction

    fifo_sync #(.WIDTH(8), .DEPTH(3)) dut_fifo (
        .clk(clk), .reset(reset), .push(fifo_push), .pop(fifo_pop),
        .din(fifo_din), .dout(fifo_dout), .full(fifo_full), .empty(fifo_empty)
    );
    fifo_sync #(.WIDTH(8), .DEPTH(1)) dut_single (
        .clk(clk), .reset(reset), .push(fifo_push), .pop(fifo_pop),
        .din(fifo_din), .dout(single_dout),
        .full(single_full), .empty(single_empty)
    );
    l0 #(.BW(4), .ROWS(8), .DEPTH(3)) dut_l0 (
        .clk(clk), .reset(reset), .push(fifo_push), .pop(fifo_pop),
        .din(l0_word(fifo_din)), .dout(l0_dout),
        .full(l0_full), .empty(l0_empty)
    );
    ofifo #(.PSUM_W(32), .COLS(8), .DEPTH(3)) dut_ofifo (
        .clk(clk), .reset(reset), .push(of_push), .pop(of_pop),
        .din(of_din), .dout(of_dout), .ready(of_ready),
        .full(of_full), .overflow(of_overflow)
    );
    sfu #(.PSUM_W(32), .COLS(8)) dut_sfu (
        .clk(clk), .reset(reset), .acc_clear(acc_clear),
        .acc_en(acc_en), .relu_en(relu_en),
        .acc_src(acc_src), .acc_shift(acc_shift),
        .din(sfu_din), .ofifo_din(sfu_ofifo_din),
        .acc_out(acc_out), .relu_out(relu_out)
    );

    always #5 clk = !clk;

    task check;
        input condition;
        input [8*100-1:0] description;
        begin
            checks = checks + 1;
            if (condition !== 1'b1) begin
                $display("FAIL buffers_sfu_tb at %0t: %0s", $time, description);
                $stop;
            end
        end
    endtask

    task check_fifo_state;
        begin
            check(fifo_full === (queue_count == 3), "FIFO full flag");
            check(fifo_empty === (queue_count == 0), "FIFO empty flag");
            check(l0_full === fifo_full && l0_empty === fifo_empty,
                  "L0 follows complete-vector occupancy");
            check(single_full === (single_count == 1), "depth-one full flag");
            check(single_empty === (single_count == 0), "depth-one empty flag");
            if (queue_count == 0) begin
                check(fifo_dout === 8'd0, "empty FIFO output is zero");
                check(l0_dout === 32'd0, "empty L0 output is zero");
            end else begin
                check(fifo_dout === queue[queue_read], "FIFO queue head");
                check(l0_dout === l0_word(queue[queue_read]),
                      "L0 preserves all eight nibble lanes");
            end
            if (single_count == 0)
                check(single_dout === 8'd0, "empty depth-one output");
            else
                check(single_dout === single_value, "depth-one queue head");
        end
    endtask

    task fifo_step;
        input do_push;
        input do_pop;
        input [7:0] value;
        reg take_pop;
        reg take_push;
        reg take_single_pop;
        reg take_single_push;
        begin
            @(negedge clk);
            fifo_push = do_push;
            fifo_pop = do_pop;
            fifo_din = value;
            #1;
            check_fifo_state;
            take_pop = do_pop && (queue_count != 0);
            take_push = do_push && ((queue_count < 3) || take_pop);
            take_single_pop = do_pop && (single_count != 0);
            take_single_push = do_push &&
                               ((single_count < 1) || take_single_pop);
            if (do_push && (queue_count == 3) && !take_pop)
                full_rejections = full_rejections + 1;
            if (do_push && (queue_count == 3) && take_pop)
                full_replacements = full_replacements + 1;
            if (do_push && do_pop && (queue_count == 0))
                empty_simultaneous = empty_simultaneous + 1;
            @(posedge clk);
            if (take_pop) begin
                queue_read = (queue_read + 1) % 3;
                queue_count = queue_count - 1;
            end
            if (take_push) begin
                queue[queue_write] = value;
                queue_write = (queue_write + 1) % 3;
                queue_count = queue_count + 1;
            end
            if (take_single_pop)
                single_count = single_count - 1;
            if (take_single_push) begin
                single_value = value;
                single_count = single_count + 1;
            end
            #1;
            check_fifo_state;
        end
    endtask

    task check_ofifo_state;
        integer col;
        reg expected_ready;
        reg expected_full;
        reg expected_overflow;
        begin
            expected_ready = 1'b1;
            expected_full = 1'b0;
            for (col = 0; col < 8; col = col + 1) begin
                if (lane_count[col] == 0)
                    expected_ready = 1'b0;
                if (lane_count[col] == 3)
                    expected_full = 1'b1;
            end
            expected_overflow = 1'b0;
            for (col = 0; col < 8; col = col + 1) begin
                if (of_push[col] && (lane_count[col] == 3) &&
                    !(of_pop && expected_ready))
                    expected_overflow = 1'b1;
                if (lane_count[col] == 0)
                    check(of_dout[col*32 +: 32] === 32'd0,
                          "OFIFO empty lane reads zero");
                else
                    check(of_dout[col*32 +: 32] ===
                          lane_queue[col*3 + lane_read[col]],
                          "OFIFO per-column order preserved");
            end
            check(of_ready === expected_ready, "OFIFO all-lane readiness");
            check(of_full === expected_full, "OFIFO any-lane full flag");
            check(of_overflow === expected_overflow,
                  "OFIFO rejected-write overflow indication");
        end
    endtask

    task ofifo_step;
        input [7:0] push_mask;
        input do_pop;
        input [255:0] value;
        integer col;
        reg take_pop;
        reg take_push;
        begin
            @(negedge clk);
            of_push = push_mask;
            of_pop = do_pop;
            of_din = value;
            #1;
            check_ofifo_state;
            take_pop = do_pop;
            for (col = 0; col < 8; col = col + 1)
                if (lane_count[col] == 0)
                    take_pop = 1'b0;
            if (of_overflow)
                overflow_checks = overflow_checks + 1;
            @(posedge clk);
            for (col = 0; col < 8; col = col + 1) begin
                take_push = push_mask[col] &&
                            ((lane_count[col] < 3) || take_pop);
                if (take_pop) begin
                    lane_read[col] = (lane_read[col] + 1) % 3;
                    lane_count[col] = lane_count[col] - 1;
                end
                if (take_push) begin
                    lane_queue[col*3 + lane_write[col]] = value[col*32 +: 32];
                    lane_write[col] = (lane_write[col] + 1) % 3;
                    lane_count[col] = lane_count[col] + 1;
                end
            end
            #1;
            check_ofifo_state;
        end
    endtask

    // The accumulated term comes from din or from the OFIFO input and may be
    // multiplied by 16; ReLU always uses din. Both data inputs are driven in
    // every step, so an unselected source that leaks into the sum is caught.
    task sfu_step_ext;
        input clear_acc;
        input enable_acc;
        input enable_relu;
        input from_ofifo;
        input times_16;
        input [255:0] value;
        input [255:0] ofifo_value;
        integer col;
        reg [31:0] term;
        begin
            @(negedge clk);
            acc_clear = clear_acc;
            acc_en = enable_acc;
            relu_en = enable_relu;
            acc_src = from_ofifo;
            acc_shift = times_16;
            sfu_din = value;
            sfu_ofifo_din = ofifo_value;
            @(posedge clk);
            if (clear_acc)
                expected_acc = 256'd0;
            else if (enable_acc)
                for (col = 0; col < 8; col = col + 1) begin
                    term = from_ofifo ? ofifo_value[col*32 +: 32]
                                      : value[col*32 +: 32];
                    if (times_16)
                        term = term * 16;
                    expected_acc[col*32 +: 32] =
                        expected_acc[col*32 +: 32] + term;
                end
            if (enable_relu)
                for (col = 0; col < 8; col = col + 1)
                    if ($signed(value[col*32 +: 32]) < 0)
                        expected_relu[col*32 +: 32] = 32'd0;
                    else
                        expected_relu[col*32 +: 32] = value[col*32 +: 32];
            #1;
            check(acc_out === expected_acc, "SFU signed lane accumulation/hold");
            check(relu_out === expected_relu, "SFU per-lane registered ReLU/hold");
        end
    endtask

    task sfu_step;
        input clear_acc;
        input enable_acc;
        input enable_relu;
        input [255:0] value;
        begin
            sfu_step_ext(clear_acc, enable_acc, enable_relu, 1'b0, 1'b0,
                         value, ~value);
        end
    endtask

    initial begin
        clk = 1'b0;
        reset = 1'b1;
        checks = 0;
        seed = 32'h28402026;
        fifo_push = 0;
        fifo_pop = 0;
        fifo_din = 0;
        of_push = 0;
        of_pop = 0;
        of_din = 0;
        acc_clear = 0;
        acc_en = 0;
        relu_en = 0;
        acc_src = 0;
        acc_shift = 0;
        sfu_din = 0;
        sfu_ofifo_din = 0;
        queue_read = 0;
        queue_write = 0;
        queue_count = 0;
        single_count = 0;
        single_value = 0;
        full_rejections = 0;
        full_replacements = 0;
        empty_simultaneous = 0;
        overflow_checks = 0;
        expected_acc = 0;
        expected_relu = 0;
        for (lane = 0; lane < 8; lane = lane + 1) begin
            lane_read[lane] = 0;
            lane_write[lane] = 0;
            lane_count[lane] = 0;
        end
        repeat (2) @(posedge clk);
        @(negedge clk);
        reset = 1'b0;
        #1;
        check_fifo_state;
        check_ofifo_state;
        check(acc_out === 256'd0 && relu_out === 256'd0, "SFU reset");

        // Empty simultaneous operations do not bypass. Full rejected pushes
        // cannot alter the queued items; drain verifies every retained value.
        fifo_step(0, 1, 8'h00);
        fifo_step(1, 1, 8'h11);
        fifo_step(1, 0, 8'h22);
        fifo_step(1, 0, 8'h33);
        fifo_step(1, 0, 8'hee);
        fifo_step(1, 0, 8'hff);
        fifo_step(1, 1, 8'h44);
        fifo_step(0, 1, 8'h00);
        fifo_step(0, 1, 8'h00);
        fifo_step(0, 1, 8'h00);
        fifo_step(0, 1, 8'h00);
        for (iteration = 0; iteration < 250; iteration = iteration + 1) begin
            random_push = $random(seed);
            fifo_step(random_push[0], random_push[1], random_push);
        end
        repeat (3) fifo_step(0, 1, 8'h00);
        fifo_step(0, 0, 8'h00);
        check(full_rejections > 0, "covered full write rejection");
        check(full_replacements > 0, "covered full simultaneous read/write");
        check(empty_simultaneous > 0, "covered empty simultaneous read/write");

        // Populate each lane on a different cycle while requesting pops.
        // Until the last lane arrives, no existing lane may be consumed.
        for (lane = 0; lane < 8; lane = lane + 1) begin
            stimulus = 256'd0;
            stimulus[lane*32 +: 32] = 32'h80000100 + lane;
            ofifo_step(8'b1 << lane, 1, stimulus);
        end
        check(of_ready === 1'b1, "staggered eight-column vector assembled");
        ofifo_step(8'h00, 1, 256'd0);
        // Fill only lane zero, reject a fourth write, then prove the other
        // lanes can still accept data and the three original lane items survive.
        ofifo_step(8'h01, 0, {8{32'h00000111}});
        ofifo_step(8'h01, 0, {8{32'h00000222}});
        ofifo_step(8'h01, 0, {8{32'h00000333}});
        ofifo_step(8'h01, 1, {8{32'hdeadbeef}});
        ofifo_step(8'hfe, 0, {8{32'h00000444}});
        ofifo_step(8'hff, 1, {8{32'h00000555}});
        ofifo_step(8'hfe, 1, {8{32'h00000666}});
        ofifo_step(8'hfe, 1, {8{32'h00000777}});
        ofifo_step(8'h00, 1, 256'd0);
        for (iteration = 0; iteration < 250; iteration = iteration + 1) begin
            random_push = $random(seed);
            random_pop = $random(seed);
            for (lane = 0; lane < 8; lane = lane + 1)
                stimulus[lane*32 +: 32] = $random(seed);
            ofifo_step(random_push, random_pop, stimulus);
        end
        ofifo_step(8'h00, 0, 256'd0);
        check(overflow_checks > 0, "covered OFIFO rejected write");

        // Alternating signs, zero, and both int32 limits catch lane packing
        // and accidental unsigned or whole-vector ReLU implementations.
        stimulus = {32'h80000000, 32'h7fffffff, 32'hffffffff, 32'h00000000,
                    32'hffffffec, 32'h00000014, 32'hfffffffd, 32'h00000003};
        sfu_step(0, 1, 1, stimulus);
        sfu_step(0, 0, 0, 256'd0);
        sfu_step(1, 1, 0, {8{32'hffffffff}});
        check(acc_out === 256'd0, "clear overrides accumulation");
        sfu_step(0, 1, 0, {8{32'h7fffffff}});
        sfu_step(0, 1, 0, {8{32'h00000001}});
        check(acc_out === {8{32'h80000000}}, "int32 positive overflow wraps");
        sfu_step(0, 1, 0, {8{32'hffffffff}});
        check(acc_out === {8{32'h7fffffff}}, "int32 negative overflow wraps");
        sfu_step(1, 0, 1, {8{32'h80000000}});
        check(relu_out === 256'd0, "ReLU of int32 minimum is zero");
        // Running kernel accumulation: stored sum from din, new partial sum
        // from the OFIFO input.
        sfu_step(1, 0, 0, 256'd0);
        sfu_step_ext(0, 1, 0, 1'b0, 1'b0, {8{32'd1000}}, {8{32'hdeadbeef}});
        sfu_step_ext(0, 1, 0, 1'b1, 1'b0, {8{32'hdeadbeef}}, {8{-32'sd1234}});
        check(acc_out === {8{-32'sd234}}, "stored sum plus OFIFO partial sum");
        // Nibble shift-and-add 16*H + L with the full-range sums of a 3x3x8
        // W4 window: H = -8640 (15 * -8 * 72), L = 7560 (15 * 7 * 72).
        sfu_step(1, 0, 0, 256'd0);
        sfu_step_ext(0, 1, 0, 1'b0, 1'b1, {8{-32'sd8640}}, 256'd0);
        check(acc_out === {8{-32'sd138240}}, "negative term times 16");
        sfu_step_ext(0, 1, 0, 1'b0, 1'b0, {8{32'sd7560}}, 256'd0);
        check(acc_out === {8{-32'sd130680}}, "16*H + L");
        // The shift applies to either source and wraps inside its lane.
        sfu_step(1, 0, 0, 256'd0);
        sfu_step_ext(0, 1, 0, 1'b1, 1'b1, 256'd0,
                     {32'h10000001, 32'hf0000000, 32'h0fffffff, 32'h00000001,
                      32'hffffffff, 32'h08000000, 32'h80000000, 32'h00000003});
        check(acc_out === {32'h00000010, 32'h00000000, 32'hfffffff0, 32'h00000010,
                           32'hfffffff0, 32'h80000000, 32'h00000000, 32'h00000030},
              "shifted OFIFO term wraps per lane without crossing lanes");
        for (iteration = 0; iteration < 200; iteration = iteration + 1) begin
            for (lane = 0; lane < 8; lane = lane + 1) begin
                stimulus[lane*32 +: 32] = $random(seed);
                stimulus_alt[lane*32 +: 32] = $random(seed);
            end
            random_push = $random(seed);
            sfu_step_ext(random_push[0] && random_push[1],
                         random_push[2], random_push[3],
                         random_push[4], random_push[5],
                         stimulus, stimulus_alt);
        end
        sfu_step(0, 0, 0, 256'd0);

        // Reset must flush every buffer and both SFU result banks even after
        // activity. Storage arrays themselves intentionally need no reset.
        @(negedge clk);
        reset = 1'b1;
        @(posedge clk);
        #1;
        check(fifo_empty && single_empty && l0_empty, "FIFO reset flush");
        check(!of_ready && !of_full && of_dout === 256'd0, "OFIFO reset flush");
        check(acc_out === 256'd0 && relu_out === 256'd0, "SFU reset after use");
        $display("PASS buffers_sfu_tb: %0d checks, 250 FIFO + 250 OFIFO + 200 SFU random cycles", checks);
        $finish;
    end

    initial begin
        #100000;
        $display("FAIL buffers_sfu_tb: timeout");
        $stop;
    end
endmodule

`default_nettype wire
