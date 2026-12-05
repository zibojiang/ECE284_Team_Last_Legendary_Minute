`timescale 1ns/1ps
`default_nettype none

// Simulation of the board self-test (ax_selftest with the same ROM images as
// the bitstream; no MMCM/VIO). Run order:
//   run 1        : automatic start after reset (case 0)
//   run 2..N     : cases 1..N-1 in slot order (+NCASES=N, default 7)
//   run N+1      : case 0 again, after case N-1 (history independence)
// One AX_SIM_RESULT line is printed per run; the Python runner checks them.
// +TRACE=<file> writes one line per tick of runs 1..N:
//   reset inst_q D_xmem_q acc_clear_q sfu_relu_q pmem_write_sel_q
// in the format of ax_tb_trace.v, which records hardware/tb/core_tb.v.
// Plain Verilog-2001.
`ifndef AX_MEM_DIR
`define AX_MEM_DIR "mem/"
`endif
module tb_ax_selftest;
    reg clk = 1'b0;
    always #5 clk = ~clk;
    reg rst = 1'b1, start = 1'b0;
    reg [2:0] case_sel = 3'd0;
    wire busy, done, pass, fail, slot_ok;
    wire [2:0] cur_case;
    wire [15:0] mismatches, checks, err_ticks, timeouts, ofifo_miss, runs;
    wire [31:0] cycles, first_fail;
    integer c, guard, n_cases, trace_fd;
    reg trace_on;
    reg [8*1024-1:0] trace_path;

    ax_selftest #(.MEM_DIR(`AX_MEM_DIR), .AUTO_START(1)) dut (
        .clk(clk), .rst(rst), .start(start), .case_in(case_sel),
        .busy(busy), .done(done), .pass(pass), .fail(fail), .case_q(cur_case), .slot_ok(slot_ok),
        .mismatches(mismatches), .checks(checks), .err_ticks(err_ticks), .timeouts(timeouts),
        .ofifo_miss(ofifo_miss), .runs(runs), .cycles(cycles), .first_fail(first_fail)
    );

    // Trace: sample the pre-edge step/reset, then the registered stage after the edge.
    reg tr_en, tr_rst;
    always @(posedge clk) begin
        tr_en = trace_on && dut.step;
        tr_rst = dut.t_rst;
        if (tr_en) begin
            #1;
            $fwrite(trace_fd, "%b %h %h %b %b %h\n", tr_rst, dut.inst_q, dut.dx_q,
                    dut.aclr_q, dut.relu_q, dut.wsel_q);
        end
    end

    task wait_done;
        begin
            guard = 0;
            while (!done && guard < 20000) begin @(posedge clk); guard = guard + 1; end
            @(posedge clk);
            $display("AX_SIM_RESULT run=%0d case=%0d slot_ok=%0d done=%0d busy=%0d pass=%0d fail=%0d mismatches=%0d checks=%0d cycles=%0d err_ticks=%0d timeouts=%0d ofifo_miss=%0d first_fail=%h",
                     runs, cur_case, slot_ok, done, busy, pass, fail, mismatches, checks, cycles,
                     err_ticks, timeouts, ofifo_miss, first_fail);
        end
    endtask

    task run_case;
        input integer which;
        begin
            @(posedge clk); case_sel <= which; start <= 1'b1;
            @(posedge clk); start <= 1'b0;
            @(posedge clk);
            wait_done;
        end
    endtask

    initial begin
        if (!$value$plusargs("NCASES=%d", n_cases)) n_cases = 7;
        trace_on = 1'b0;
        trace_fd = 0;
        if ($value$plusargs("TRACE=%s", trace_path)) begin
            trace_fd = $fopen(trace_path, "w");
            trace_on = (trace_fd != 0);
        end
        repeat (4) @(posedge clk);
        rst <= 1'b0;
        wait_done;                              // automatic start: case 0
        for (c = 1; c < n_cases; c = c + 1)
            run_case(c);
        trace_on = 1'b0;
        if (trace_fd != 0) $fclose(trace_fd);
        run_case(0);                            // out of order: case 0 after the last case
        $display("AX_SIM_END runs=%0d", runs);
        $finish;
    end
endmodule

`default_nettype wire
