`timescale 1ns/1ps
`default_nettype none

// Simulation of the output-stationary board self-test (os_selftest with the
// same ROM images as the bitstream; no MMCM/VIO). Run order (N = +NCASES):
//   run 1          : automatic start after reset (case 0, in place)
//   runs 2..N      : cases 1..N-1, in place
//   runs N+1..2N   : cases 0..N-1, tap-wise
//   run 2N+1       : case 0 in place again (history independence)
// One AX_SIM_RESULT line is printed per run; the Python runner checks them.
// +TRACE_IP=<file> / +TRACE_TW=<file> write one line per tick of the in-place
// runs 1..N and the tap-wise runs N+1..2N:
//   reset inst_q D_xmem_q acc_clear_q sfu_relu_q pmem_write_sel_q psum_shift_q
// in the format of os_tb_trace.v, which records the branch's core_tb.v.
// Plain Verilog-2001.
`ifndef AX_MEM_DIR
`define AX_MEM_DIR "mem/"
`endif
module tb_os_selftest;
    reg clk = 1'b0;
    always #5 clk = ~clk;
    reg rst = 1'b1, start = 1'b0, tw_sel = 1'b0;
    reg [2:0] case_sel = 3'd0;
    wire busy, done, pass, fail, slot_ok, cur_tw;
    wire [2:0] cur_case;
    wire [15:0] mismatches, checks, err_ticks, timeouts, proto, runs;
    wire [31:0] cycles, first_fail;
    integer c, guard, n_cases, fd_ip, fd_tw, fd;
    reg [8*1024-1:0] path;

    os_selftest #(.MEM_DIR(`AX_MEM_DIR), .AUTO_START(1)) dut (
        .clk(clk), .rst(rst), .start(start), .case_in(case_sel), .tapwise_in(tw_sel),
        .busy(busy), .done(done), .pass(pass), .fail(fail), .case_q(cur_case), .tw_q(cur_tw),
        .slot_ok(slot_ok), .mismatches(mismatches), .checks(checks), .err_ticks(err_ticks),
        .timeouts(timeouts), .proto(proto), .runs(runs), .cycles(cycles), .first_fail(first_fail)
    );

    // Trace: sample the pre-edge step/reset, then the registered stage after the edge.
    reg tr_en, tr_rst;
    always @(posedge clk) begin
        tr_en = (fd != 0) && dut.step;
        tr_rst = dut.t_rst;
        if (tr_en) begin
            #1;
            $fwrite(fd, "%b %h %h %b %b %h %b\n", tr_rst, dut.inst_q, dut.dx_q,
                    dut.aclr_q, dut.relu_q, dut.wsel_q, dut.shift_q);
        end
    end

    task wait_done;
        begin
            guard = 0;
            while (!done && guard < 40000) begin @(posedge clk); guard = guard + 1; end
            @(posedge clk);
            $display("AX_SIM_RESULT run=%0d tw=%0d case=%0d slot_ok=%0d done=%0d busy=%0d pass=%0d fail=%0d mismatches=%0d checks=%0d cycles=%0d err_ticks=%0d timeouts=%0d proto=%0d first_fail=%h",
                     runs, cur_tw, cur_case, slot_ok, done, busy, pass, fail, mismatches, checks, cycles,
                     err_ticks, timeouts, proto, first_fail);
        end
    endtask

    task run_case;
        input integer sched;
        input integer which;
        begin
            @(posedge clk); case_sel <= which; tw_sel <= sched; start <= 1'b1;
            @(posedge clk); start <= 1'b0;
            @(posedge clk);
            wait_done;
        end
    endtask

    initial begin
        if (!$value$plusargs("NCASES=%d", n_cases)) n_cases = 7;
        fd_ip = 0; fd_tw = 0; fd = 0;
        if ($value$plusargs("TRACE_IP=%s", path)) fd_ip = $fopen(path, "w");
        if ($value$plusargs("TRACE_TW=%s", path)) fd_tw = $fopen(path, "w");
        fd = fd_ip;
        repeat (4) @(posedge clk);
        rst <= 1'b0;
        wait_done;                              // automatic start: case 0, in place
        for (c = 1; c < n_cases; c = c + 1)
            run_case(0, c);
        fd = fd_tw;
        for (c = 0; c < n_cases; c = c + 1)
            run_case(1, c);
        fd = 0;
        if (fd_ip != 0) $fclose(fd_ip);
        if (fd_tw != 0) $fclose(fd_tw);
        run_case(0, 0);                         // back to in place, case 0
        $display("AX_SIM_END runs=%0d", runs);
        $finish;
    end
endmodule

`default_nettype wire
