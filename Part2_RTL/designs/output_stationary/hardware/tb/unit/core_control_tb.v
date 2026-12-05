`timescale 1ns/1ps
`default_nettype none

// Directed checks of the output-stationary control rules through the public
// ports of core. The course testbench issues only legal cycles, so it cannot
// show that a malformed cycle is refused. Each test here applies one, then
// requires the sticky error flag AND proves nothing was consumed or launched:
// buffer status is unchanged and a following legal run unloads exactly the
// sums of the legal tokens. Controls change on falling edges and are applied
// directly, without the course template's extra register stage.
module core_control_tb;
    localparam ROWS = 8;
    localparam COLS = 8;
    localparam PSUM_W = 32;
    localparam DEPTH = 16;
    localparam ACT_ADDR = 11'd0;
    localparam WEIGHT_ADDR = 11'd1024;
    // Activation lane r is r+1; weight lane c is c-4 (two's complement).
    localparam [31:0] ACT_WORD = 32'h87654321;
    localparam [31:0] WEIGHT_WORD = 32'h3210fedc;

    reg clk;
    reg reset;
    reg acc;
    reg cen_pmem, wen_pmem;
    reg [10:0] a_pmem;
    reg cen_xmem, wen_xmem;
    reg [10:0] a_xmem;
    reg ofifo_rd, ififo_wr, ififo_rd, l0_rd, l0_wr, execute, load;
    reg [31:0] d_xmem;
    reg acc_clear, sfu_relu, psum_shift;
    reg [1:0] pmem_write_sel;
    wire [33:0] inst;
    wire ofifo_valid;
    wire [COLS*PSUM_W-1:0] sfp_out;
    wire [COLS*PSUM_W-1:0] pmem_out;
    wire array_busy, l0_ready, l0_full, ififo_ready, ififo_full, error;

    integer checks;
    integer rejected;
    integer i;

    assign inst = {acc, cen_pmem, wen_pmem, a_pmem, cen_xmem, wen_xmem, a_xmem,
                   ofifo_rd, ififo_wr, ififo_rd, l0_rd, l0_wr, execute, load};

    core #(.FIFO_DEPTH(DEPTH)) dut (
        .clk(clk), .reset(reset), .inst(inst), .D_xmem(d_xmem),
        .acc_clear(acc_clear), .sfu_relu(sfu_relu),
        .pmem_write_sel(pmem_write_sel), .psum_shift(psum_shift),
        .ofifo_valid(ofifo_valid), .sfp_out(sfp_out), .pmem_out(pmem_out),
        .array_busy(array_busy), .l0_ready(l0_ready), .l0_full(l0_full),
        .ififo_ready(ififo_ready), .ififo_full(ififo_full), .error(error)
    );

    always #5 clk = ~clk;

    task check;
        input condition;
        input [8*72-1:0] description;
        begin
            checks = checks + 1;
            if (condition !== 1'b1) begin
                $display("FAIL core_control_tb at %0t: %0s", $time, description);
                $finish_and_return(1);
            end
        end
    endtask

    task idle_controls;
        begin
            acc = 0; cen_pmem = 1; wen_pmem = 1; a_pmem = 0;
            cen_xmem = 1; wen_xmem = 1; a_xmem = 0;
            ofifo_rd = 0; ififo_wr = 0; ififo_rd = 0; l0_rd = 0; l0_wr = 0;
            execute = 0; load = 0;
            acc_clear = 0; sfu_relu = 0; psum_shift = 0; pmem_write_sel = 0;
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

    task reset_core;
        begin
            @(negedge clk);
            idle_controls;
            reset = 1'b1;
            repeat (2) @(negedge clk);
            reset = 1'b0;
            @(negedge clk);
            check(error === 1'b0, "reset clears the sticky error");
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

    // Read one scratchpad word and push it into L0 or IFIFO one cycle later.
    task load_buffer;
        input [10:0] address;
        input to_ififo;
        begin
            cen_xmem = 0; wen_xmem = 1; a_xmem = address;
            apply;
            finish_cycle;
            l0_wr = !to_ififo; ififo_wr = to_ififo;
            apply;
            finish_cycle;
        end
    endtask

    task load_token;
        begin
            load_buffer(WEIGHT_ADDR, 1'b1);
            load_buffer(ACT_ADDR, 1'b0);
        end
    endtask

    task launch;
        begin
            execute = 1; l0_rd = 1; ififo_rd = 1;
            apply;
            finish_cycle;
        end
    endtask

    task shift_rows;
        input integer count;
        integer n;
        begin
            for (n = 0; n < count; n = n + 1) begin
                psum_shift = 1;
                apply;
                finish_cycle;
            end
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

    // Complete an unload that already performed `done` shifts, store the
    // vectors, and compare them with `count` identical legal tokens.
    task finish_unload;
        input integer done;
        input integer count;
        input [10:0] base;
        integer step;
        integer lane;
        integer actual;
        begin
            wait_idle;
            shift_rows(ROWS - done);
            for (step = 0; step < ROWS; step = step + 1) begin
                check(ofifo_valid === 1'b1, "unload supplies one vector per row");
                ofifo_rd = 1; cen_pmem = 0; wen_pmem = 0;
                a_pmem = base + ROWS - 1 - step; pmem_write_sel = 0;
                apply;
                finish_cycle;
            end
            check(ofifo_valid === 1'b0, "unload supplies no extra vector");
            for (step = 0; step < ROWS; step = step + 1) begin
                cen_pmem = 0; wen_pmem = 1; a_pmem = base + step;
                apply;
                finish_cycle;
                #1;
                for (lane = 0; lane < COLS; lane = lane + 1) begin
                    actual = $signed(pmem_out[lane*PSUM_W +: PSUM_W]);
                    check(actual === count*(step+1)*(lane-4),
                          "unloaded sums equal the legal tokens only");
                end
            end
        end
    endtask

    task expect_rejected;
        input [8*72-1:0] description;
        begin
            check(error === 1'b1, description);
            rejected = rejected + 1;
        end
    endtask

    initial begin
        clk = 1'b0;
        reset = 1'b1;
        d_xmem = 32'd0;
        checks = 0;
        rejected = 0;
        idle_controls;
        reset_core;
        write_xmem(ACT_ADDR, ACT_WORD);
        write_xmem(WEIGHT_ADDR, WEIGHT_WORD);

        // 1. The weight-stationary load bit is reserved.
        reset_core;
        load = 1;
        apply;
        expect_rejected("reserved load bit flags an error");
        finish_cycle;

        // 2. A token needs both operand vectors: popping only L0 is refused.
        reset_core;
        load_token;
        check(error === 1'b0, "legal buffer loading raises no error");
        execute = 1; l0_rd = 1;
        apply;
        expect_rejected("execute without the IFIFO pop is refused");
        check(l0_ready === 1'b1 && ififo_ready === 1'b1 && array_busy === 1'b0,
              "refused execute consumes nothing");
        finish_cycle;
        launch;
        check(l0_ready === 1'b0 && ififo_ready === 1'b0,
              "legal execute pops both buffers");
        finish_unload(0, 1, 11'd100);

        // 3. An empty weight buffer blocks execution and keeps the activation.
        reset_core;
        load_buffer(ACT_ADDR, 1'b0);
        execute = 1; l0_rd = 1; ififo_rd = 1;
        apply;
        expect_rejected("execute with an empty IFIFO is refused");
        check(l0_ready === 1'b1 && array_busy === 1'b0,
              "blocked execute keeps the activation vector");
        finish_cycle;

        // 4. Partial sums may not move while a token is in flight.
        reset_core;
        load_token;
        launch;
        check(error === 1'b0 && array_busy === 1'b1, "token is in flight");
        psum_shift = 1;
        apply;
        expect_rejected("shift while the array is busy is refused");
        finish_cycle;
        finish_unload(0, 1, 11'd110);

        // 5. A token may not land in a partly unloaded array.
        reset_core;
        load_token;
        load_token;
        launch;
        wait_idle;
        shift_rows(3);
        check(error === 1'b0, "three legal shifts raise no error");
        execute = 1; l0_rd = 1; ififo_rd = 1;
        apply;
        expect_rejected("execute inside an unload is refused");
        check(l0_ready === 1'b1 && ififo_ready === 1'b1 && array_busy === 1'b0,
              "refused execute keeps both vectors");
        finish_cycle;
        finish_unload(3, 1, 11'd120);

        // 6. Execute and shift in the same cycle: neither happens.
        reset_core;
        load_token;
        execute = 1; l0_rd = 1; ififo_rd = 1; psum_shift = 1;
        apply;
        expect_rejected("simultaneous execute and shift are refused");
        check(l0_ready === 1'b1 && ififo_ready === 1'b1 &&
              array_busy === 1'b0 && ofifo_valid === 1'b0,
              "neither the token nor the shift took effect");
        finish_cycle;
        launch;
        finish_unload(0, 1, 11'd130);

        // 7. One scratchpad word cannot enter both buffers.
        reset_core;
        cen_xmem = 0; wen_xmem = 1; a_xmem = ACT_ADDR;
        apply;
        finish_cycle;
        l0_wr = 1; ififo_wr = 1;
        apply;
        expect_rejected("one word pushed into both buffers is refused");
        finish_cycle;
        check(l0_ready === 1'b0 && ififo_ready === 1'b0,
              "refused double push stores nothing");

        // 8. A buffer push needs a scratchpad read in the preceding cycle.
        reset_core;
        l0_wr = 1;
        apply;
        expect_rejected("L0 push without a read is refused");
        finish_cycle;
        check(l0_ready === 1'b0, "refused L0 push stores nothing");
        reset_core;
        ififo_wr = 1;
        apply;
        expect_rejected("IFIFO push without a read is refused");
        finish_cycle;
        check(ififo_ready === 1'b0, "refused IFIFO push stores nothing");

        // 9. A shift needs a free OFIFO vector. Unloading the empty array
        // fills OFIFO with zero vectors; a tile computed behind them must
        // survive a refused shift without losing its bottom row.
        reset_core;
        shift_rows(DEPTH);
        check(error === 1'b0, "shifts up to the OFIFO depth are legal");
        load_token;
        launch;
        wait_idle;
        check(error === 1'b0, "a token behind a full OFIFO is legal");
        psum_shift = 1;
        apply;
        expect_rejected("shift into a full OFIFO is refused");
        finish_cycle;
        for (i = 0; i < DEPTH; i = i + 1) begin
            check(ofifo_valid === 1'b1, "full OFIFO holds exactly its depth");
            ofifo_rd = 1;
            apply;
            finish_cycle;
        end
        check(ofifo_valid === 1'b0, "refused shift added no vector");
        finish_unload(0, 1, 11'd140);

        // 10. Reading an empty OFIFO is refused.
        reset_core;
        ofifo_rd = 1;
        apply;
        expect_rejected("OFIFO pop while empty is refused");
        finish_cycle;

        $display("PASS core_control_tb: %0d checks, %0d malformed cycles refused", checks, rejected);
        $finish;
    end

    initial begin
        #200000;
        $display("FAIL core_control_tb: timeout");
        $finish_and_return(1);
    end
endmodule

`default_nettype wire
