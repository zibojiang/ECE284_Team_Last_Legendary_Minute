`timescale 1ns/1ps
`default_nettype none

// Directed checks of the differential-input controls through the public ports
// of core, complementing the legal-only schedule of differential_tb:
//   - act_signed belongs to the token it accompanies, so a signed and an
//     unsigned token with the same bit pattern give different sums;
//   - an accumulate cycle that takes its term from OFIFO must pop that vector
//     in the same cycle; without the pop, or on an empty OFIFO, the cycle is
//     refused, flagged, and changes neither the accumulator nor the FIFO;
//   - sfu_shift multiplies an OFIFO term by 16.
// Controls change on falling edges and are applied directly, without the
// course template's extra register stage. All weights are 1, so every output
// lane of a token is the sum of its eight activations.
module differential_control_tb;
    localparam COLS = 8;
    localparam PSUM_W = 32;
    localparam WEIGHT_ADDR = 11'd1024;
    localparam [31:0] WEIGHT_WORD = 32'h11111111;
    localparam [31:0] ALL_F = 32'hffffffff; // 15 unsigned, -1 signed.
    localparam [31:0] ALL_8 = 32'h88888888; // 8 unsigned, -8 signed.

    reg clk;
    reg reset;
    reg acc;
    reg cen_pmem, wen_pmem;
    reg [10:0] a_pmem;
    reg cen_xmem, wen_xmem;
    reg [10:0] a_xmem;
    reg ofifo_rd, l0_rd, l0_wr, execute, load;
    reg [31:0] d_xmem;
    reg acc_clear, sfu_relu, act_signed, sfu_ofifo, sfu_shift, pmem_bank;
    reg [1:0] pmem_write_sel;
    wire [33:0] inst;
    wire ofifo_valid;
    wire [COLS*PSUM_W-1:0] sfp_out;
    wire [COLS*PSUM_W-1:0] pmem_out;
    wire array_busy, l0_ready, l0_full, error;

    integer checks;
    integer rejected;

    assign inst = {acc, cen_pmem, wen_pmem, a_pmem, cen_xmem, wen_xmem, a_xmem,
                   ofifo_rd, 2'b00, l0_rd, l0_wr, execute, load};

    core dut (
        .clk(clk), .reset(reset), .inst(inst), .D_xmem(d_xmem),
        .acc_clear(acc_clear), .sfu_relu(sfu_relu),
        .pmem_write_sel(pmem_write_sel),
        .act_signed(act_signed), .sfu_ofifo(sfu_ofifo),
        .sfu_shift(sfu_shift), .pmem_bank(pmem_bank),
        .ofifo_valid(ofifo_valid), .sfp_out(sfp_out), .pmem_out(pmem_out),
        .array_busy(array_busy), .l0_ready(l0_ready), .l0_full(l0_full),
        .error(error)
    );

    always #5 clk = ~clk;

    task check;
        input condition;
        input [8*72-1:0] description;
        begin
            checks = checks + 1;
            if (condition !== 1'b1) begin
                $display("FAIL differential_control_tb at %0t: %0s", $time, description);
                $finish_and_return(1);
            end
        end
    endtask

    task idle_controls;
        begin
            acc = 0; cen_pmem = 1; wen_pmem = 1; a_pmem = 0;
            cen_xmem = 1; wen_xmem = 1; a_xmem = 0;
            ofifo_rd = 0; l0_rd = 0; l0_wr = 0; execute = 0; load = 0;
            acc_clear = 0; sfu_relu = 0; pmem_write_sel = 2'd1;
            act_signed = 0; sfu_ofifo = 0; sfu_shift = 0; pmem_bank = 0;
        end
    endtask

    // Controls set after a falling edge are applied by the next rising edge.
    task apply;
        begin
            @(posedge clk);
            #1;
        end
    endtask

    task finish_cycle;
        begin
            @(negedge clk);
            idle_controls;
        end
    endtask

    task write_xmem;
        input [10:0] address;
        input [31:0] data;
        begin
            cen_xmem = 0; wen_xmem = 0; a_xmem = address; d_xmem = data;
            apply;
            finish_cycle;
        end
    endtask

    task push_l0;
        input [10:0] address;
        begin
            cen_xmem = 0; wen_xmem = 1; a_xmem = address;
            apply;
            finish_cycle;
            l0_wr = 1;
            apply;
            finish_cycle;
        end
    endtask

    task wait_idle;
        integer waited;
        begin
            waited = 0;
            while (array_busy !== 1'b0) begin
                @(negedge clk);
                waited = waited + 1;
                check(waited < 64, "array becomes idle");
            end
        end
    endtask

    task launch;
        input signed_mode;
        begin
            execute = 1; l0_rd = 1; act_signed = signed_mode;
            apply;
            finish_cycle;
        end
    endtask

    // Reset, load weight 1 into every PE, and run three tokens whose results
    // wait in OFIFO: -8 (pattern F, signed), 120 (pattern F, unsigned), and
    // -64 (pattern 8, signed).
    task setup;
        integer column;
        begin
            @(negedge clk);
            idle_controls;
            reset = 1'b1;
            repeat (2) @(negedge clk);
            reset = 1'b0;
            @(negedge clk);
            for (column = 0; column < COLS; column = column + 1)
                push_l0(WEIGHT_ADDR);
            for (column = 0; column < COLS; column = column + 1) begin
                load = 1; l0_rd = 1; act_signed = 1; // Ignored by load tokens.
                apply;
                finish_cycle;
            end
            wait_idle;
            push_l0(11'd0);
            push_l0(11'd0);
            push_l0(11'd1);
            launch(1'b1);
            launch(1'b0);
            launch(1'b1);
            wait_idle;
            @(negedge clk);
            check(error === 1'b0 && ofifo_valid === 1'b1,
                  "legal setup raises no error and fills OFIFO");
        end
    endtask

    task expect_sum;
        input integer value;
        input [8*72-1:0] description;
        integer lane;
        integer actual;
        begin
            for (lane = 0; lane < COLS; lane = lane + 1) begin
                actual = $signed(sfp_out[lane*PSUM_W +: PSUM_W]);
                check(actual === value, description);
            end
        end
    endtask

    // One legal accumulate cycle taking the OFIFO head.
    task add_from_ofifo;
        input times_16;
        begin
            acc = 1; sfu_ofifo = 1; ofifo_rd = 1; sfu_shift = times_16;
            apply;
            finish_cycle;
        end
    endtask

    initial begin
        clk = 1'b0;
        reset = 1'b1;
        d_xmem = 32'd0;
        checks = 0;
        rejected = 0;
        idle_controls;
        repeat (2) @(negedge clk);
        reset = 1'b0;
        @(negedge clk);
        write_xmem(WEIGHT_ADDR, WEIGHT_WORD);
        write_xmem(11'd0, ALL_F);
        write_xmem(11'd1, ALL_8);

        // 1. The activation type follows each token; legal accumulation from
        // OFIFO adds every vector once.
        setup;
        add_from_ofifo(1'b0);
        expect_sum(-8, "pattern F as a signed token is -1 per row");
        add_from_ofifo(1'b0);
        expect_sum(112, "pattern F as an unsigned token is 15 per row");
        add_from_ofifo(1'b0);
        expect_sum(48, "pattern 8 as a signed token is -8 per row");
        check(error === 1'b0 && ofifo_valid === 1'b0,
              "three legal accumulate cycles empty OFIFO without error");

        // 2. Taking the OFIFO term without popping it would count it twice.
        setup;
        acc = 1; sfu_ofifo = 1;
        apply;
        check(error === 1'b1, "accumulate from OFIFO without a pop is refused");
        rejected = rejected + 1;
        expect_sum(0, "refused accumulate leaves the accumulator unchanged");
        check(ofifo_valid === 1'b1, "refused accumulate keeps the vector");
        finish_cycle;
        add_from_ofifo(1'b0);
        add_from_ofifo(1'b0);
        add_from_ofifo(1'b0);
        expect_sum(48, "each vector is still added exactly once");
        check(ofifo_valid === 1'b0, "exactly three vectors were queued");

        // 3. An empty OFIFO supplies no term.
        setup;
        repeat (3) begin
            ofifo_rd = 1;
            apply;
            finish_cycle;
        end
        check(error === 1'b0 && ofifo_valid === 1'b0, "three legal pops empty OFIFO");
        acc = 1; sfu_ofifo = 1; ofifo_rd = 1;
        apply;
        check(error === 1'b1, "accumulate from an empty OFIFO is refused");
        rejected = rejected + 1;
        expect_sum(0, "refused accumulate adds nothing");
        finish_cycle;

        // 4. The times-16 select applies to an OFIFO term as well.
        setup;
        add_from_ofifo(1'b1);
        expect_sum(-128, "OFIFO term times 16");
        add_from_ofifo(1'b0);
        expect_sum(-8, "unshifted term added to the shifted one");
        check(error === 1'b0, "shifted accumulation raises no error");

        $display("PASS differential_control_tb: %0d checks, %0d malformed cycles refused", checks, rejected);
        $finish;
    end

    initial begin
        #200000;
        $display("FAIL differential_control_tb: timeout");
        $finish_and_return(1);
    end
endmodule

`default_nettype wire
