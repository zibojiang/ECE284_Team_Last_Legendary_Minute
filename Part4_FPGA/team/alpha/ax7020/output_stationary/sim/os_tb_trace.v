`timescale 1ns/1ps
`default_nettype none

// Simulation-only second top level that records the output-stationary
// hardware/tb/core_tb.v (branch output_stationary @ 246b858). Compile it
// together with that core_tb.v (iverilog -s core_tb -s os_tb_trace); core_tb.v
// is not modified. One line per tick (posedge of core_tb.clk):
//   reset inst_q D_xmem_q acc_clear_q sfu_relu_q pmem_write_sel_q psum_shift_q
// reset is the level the core sees at the edge; the *_q values are the
// registered stage right after the edge, i.e. the testbench-level values that
// core_tb.v set for that tick. tb_os_selftest.v writes the same format for the
// board self-test, so the two files must be identical.
module os_tb_trace;
    integer fd;
    reg [8*1024-1:0] path;
    reg tr_rst;
    initial begin
        if (!$value$plusargs("TRACE=%s", path)) path = "tb_trace.txt";
        fd = $fopen(path, "w");
        if (fd == 0) begin
            $display("FAIL: cannot write trace file");
            $finish;
        end
    end
    always @(posedge core_tb.clk) begin
        tr_rst = core_tb.reset;
        #0.002;
        $fwrite(fd, "%b %h %h %b %b %h %b\n", tr_rst, core_tb.inst_q, core_tb.D_xmem_q,
                core_tb.acc_clear_q, core_tb.sfu_relu_q, core_tb.pmem_write_sel_q,
                core_tb.psum_shift_q);
    end
endmodule

`default_nettype wire
