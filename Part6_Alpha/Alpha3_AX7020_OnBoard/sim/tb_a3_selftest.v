`timescale 1ns/1ps
// Simulation of the Alpha3 board self-test (a3_selftest, same ROM images as the
// bitstream; no MMCM/VIO). Runs the auto-start run, then every sample with and
// without check_intermediate, and prints one A3_SIM_RESULT line per run.
// The Python runner checks the lines (expected cycles/checks/pass per variant).
// Plain Verilog-2001.
`ifndef A3_MEM_DIR
`define A3_MEM_DIR "mem/"
`endif
module tb_a3_selftest;
    reg clk = 1'b0;
    always #5 clk = ~clk;
    reg rst = 1'b1, start = 1'b0, inter = 1'b1;
    reg [1:0] sample_sel = 2'd0;
    wire busy, done, pass, fail, cur_inter;
    wire [1:0] cur_sample;
    wire [15:0] mismatches, checks, wd_count, runs;
    wire [31:0] cycles, first_fail;
    integer s, m, guard;

    a3_selftest #(.MEM_DIR(`A3_MEM_DIR), .AUTO_START(1)) dut (
        .clk(clk), .rst(rst), .start(start), .sample_in(sample_sel), .inter_in(inter),
        .busy(busy), .done(done), .pass(pass), .fail(fail), .sample(cur_sample), .inter(cur_inter),
        .mismatches(mismatches), .checks(checks), .wd_count(wd_count), .runs(runs),
        .cycles(cycles), .first_fail(first_fail)
    );

    task wait_done;
        begin
            guard = 0;
            while (!done && guard < 20000) begin @(posedge clk); guard = guard + 1; end
            @(posedge clk);
            $display("A3_SIM_RESULT run=%0d sample=%0d inter=%0d done=%0d pass=%0d fail=%0d mismatches=%0d checks=%0d cycles=%0d watchdog=%0d first_fail=%h",
                     runs, cur_sample, cur_inter, done, pass, fail, mismatches, checks, cycles, wd_count, first_fail);
        end
    endtask

    initial begin
        repeat (4) @(posedge clk);
        rst <= 1'b0;
        wait_done;                       // auto-start: sample 0, inter 1
        for (m = 1; m >= 0; m = m - 1)
            for (s = 0; s < 3; s = s + 1) begin
                @(posedge clk); sample_sel <= s; inter <= m; start <= 1'b1;
                @(posedge clk); start <= 1'b0;
                @(posedge clk);
                wait_done;
            end
        $display("A3_SIM_END runs=%0d", runs);
        $finish;
    end
endmodule
