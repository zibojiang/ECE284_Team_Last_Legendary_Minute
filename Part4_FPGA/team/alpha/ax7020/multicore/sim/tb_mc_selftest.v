`timescale 1ns/1ps
`default_nettype none

// Simulation of the multicore board self-test (mc_selftest with the same ROM
// images as the bitstream; no MMCM/VIO). Run order (N = +NCASES):
//   run 1        : automatic start after reset (case 0)
//   runs 2..N    : cases 1..N-1
//   run N+1      : case 0 again (history independence)
// One AX_SIM_RESULT line is printed per run; the Python runner checks them.
// +TRACE=<prefix> writes <prefix><case>.txt for runs 1..N, one line per edge:
//   reset alloc_valid alloc_id release_valid release_id cmd_valid cmd_id
//   cmd_inst cmd_d_xmem cmd_acc_clear cmd_sfu_relu cmd_pmem_write_sel
// in the format of mc_tb_trace.v, which records the multicore testbench.
// Plain Verilog-2001.
`ifndef AX_MEM_DIR
`define AX_MEM_DIR "mem/"
`endif
module tb_mc_selftest;
    reg clk = 1'b0;
    always #5 clk = ~clk;
    reg rst = 1'b1, start = 1'b0;
    reg [2:0] case_sel = 3'd0;
    wire busy, done, pass, fail, slot_ok;
    wire [2:0] cur_case;
    wire [15:0] mismatches, checks, err_ticks, responses, proto, commands, runs, first_cycle;
    wire [31:0] cycles, first_fail;
    integer c, guard, n_cases, fd;
    reg [8*1024-1:0] prefix, path;
    reg tracing;

    mc_selftest #(.MEM_DIR(`AX_MEM_DIR), .AUTO_START(1)) dut (
        .clk(clk), .rst(rst), .start(start), .case_in(case_sel),
        .busy(busy), .done(done), .pass(pass), .fail(fail), .case_q(cur_case), .slot_ok(slot_ok),
        .mismatches(mismatches), .checks(checks), .err_ticks(err_ticks), .responses(responses),
        .proto(proto), .commands(commands), .runs(runs), .cycles(cycles),
        .first_fail(first_fail), .first_cycle(first_cycle)
    );

    // At the edge, the input registers still hold the values the wrapper samples.
    always @(posedge clk)
        if (tracing && fd != 0 && dut.c_edge)
            $fwrite(fd, "%b %b %h %b %h %b %h %h %h %b %b %h\n",
                    dut.in_rst, dut.in_alloc_v, dut.in_alloc_id, dut.in_rel_v, dut.in_rel_id,
                    dut.in_cmd_v, dut.in_cmd_id, dut.in_inst, dut.in_dx,
                    dut.in_aclr, dut.in_relu, dut.in_wsel);

    task open_trace;
        input integer which;
        begin
            if (fd != 0) $fclose(fd);
            fd = 0;
            if (tracing) begin
                $sformat(path, "%0s%0d.txt", prefix, which);
                fd = $fopen(path, "w");
            end
        end
    endtask

    task wait_done;
        begin
            guard = 0;
            while (!done && guard < 20000) begin @(posedge clk); guard = guard + 1; end
            @(posedge clk);
            $display("AX_SIM_RESULT run=%0d case=%0d slot_ok=%0d done=%0d busy=%0d pass=%0d fail=%0d mismatches=%0d checks=%0d cycles=%0d err_ticks=%0d responses=%0d proto=%0d commands=%0d first_fail=%h first_cycle=%0d",
                     runs, cur_case, slot_ok, done, busy, pass, fail, mismatches, checks, cycles,
                     err_ticks, responses, proto, commands, first_fail, first_cycle);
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
        if (!$value$plusargs("NCASES=%d", n_cases)) n_cases = 4;
        fd = 0;
        tracing = $value$plusargs("TRACE=%s", prefix);
        open_trace(0);
        repeat (4) @(posedge clk);
        rst <= 1'b0;
        wait_done;                              // automatic start: case 0
        for (c = 1; c < n_cases; c = c + 1) begin
            open_trace(c);
            run_case(c);
        end
        tracing = 1'b0;
        open_trace(0);
        run_case(0);                            // case 0 again, after the others
        $display("AX_SIM_END runs=%0d", runs);
        $finish;
    end
endmodule

`default_nettype wire
