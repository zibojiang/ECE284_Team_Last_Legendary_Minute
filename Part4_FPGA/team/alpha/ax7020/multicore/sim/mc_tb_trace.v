`timescale 1ns/1ps
`default_nettype none

// Simulation-only second top level that records the multicore testbench
// hardware/tb/scalable_core_tb.v (branch multicore-testbench @ 0dd7d0a) driving
// scalable_core (branch alpha-scalable-multicore @ 3df6c1d). Compile it with
// that testbench (iverilog -s scalable_core_tb -s mc_tb_trace); the testbench is
// not modified. One line per clock edge, the inputs scalable_core samples there:
//   reset alloc_valid alloc_id release_valid release_id cmd_valid cmd_id
//   cmd_inst cmd_d_xmem cmd_acc_clear cmd_sfu_relu cmd_pmem_write_sel
// tb_mc_selftest.v writes the same format for the board self-test.
module mc_tb_trace;
    integer fd;
    reg [8*1024-1:0] path;
    initial begin
        if (!$value$plusargs("TRACE=%s", path)) path = "tb_trace.txt";
        fd = $fopen(path, "w");
        if (fd == 0) begin
            $display("FAIL: cannot write trace file");
            $finish;
        end
    end
    always @(posedge scalable_core_tb.clk)
        $fwrite(fd, "%b %b %h %b %h %b %h %h %h %b %b %h\n",
                scalable_core_tb.reset,
                scalable_core_tb.tile_alloc_valid, scalable_core_tb.tile_alloc_id,
                scalable_core_tb.tile_release_valid, scalable_core_tb.tile_release_id,
                scalable_core_tb.tile_cmd_valid, scalable_core_tb.tile_cmd_id,
                scalable_core_tb.tile_cmd_inst, scalable_core_tb.tile_cmd_d_xmem,
                scalable_core_tb.tile_cmd_acc_clear, scalable_core_tb.tile_cmd_sfu_relu,
                scalable_core_tb.tile_cmd_pmem_write_sel);
endmodule

`default_nettype wire
