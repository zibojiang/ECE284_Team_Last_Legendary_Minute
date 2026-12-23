// Second top for run_speedup.py. It only watches core_tb: it reports the clock edge that performs the first host
// write, so the runner can leave the initial reset out of the matched timing window, and the vectors launched.
module window_probe;
    reg seen = 0;
    integer launched = 0;
    always @(posedge core_tb.clk) begin
        if (core_tb.execute_q === 1'b1) launched = launched + 1;
        if (!seen && core_tb.CEN_xmem === 1'b0 && core_tb.WEN_xmem === 1'b0) begin
            seen = 1;
            $display("WINDOW_PROBE first_write=%0d", core_tb.cycles);
        end
    end
    // The testbench sets this once, after the last kernel position.
    always @(core_tb.c_kij_done) $display("WINDOW_PROBE vectors=%0d", launched);
endmodule
