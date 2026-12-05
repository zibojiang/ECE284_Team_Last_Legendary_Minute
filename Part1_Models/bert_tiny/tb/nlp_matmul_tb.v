`timescale 1ns/1ps
`default_nettype none

// Program player for the NLP +alpha.
//
// The unmodified core (hardware/rtl/core.v) has no controller, so this
// testbench is the controller: it reads one control word per clock from a text
// file produced by alpha/nlp/nlpmap/schedule.py and applies it to the core. It
// contains no schedule knowledge and no arithmetic: every data word reaches the
// core through D_xmem, and every result is read back from the PMEM output.
//
// Program word, 84 bits, one hexadecimal word per line (hwio.py):
//   [33:0]  inst           [36] acc_clear     [37] sfu_relu
//   [39:38] pmem_write_sel [71:40] D_xmem     [72] capture pmem_out in this clock
//   [83:76] accounting flags, ignored here
//
// Plusargs: +PROGRAM=<file> +CAPTURE=<file> [+TRACE=<file>]
// Signals are applied on the falling edge and sampled 1 ns before the rising
// edge, so captures and the trace never race the registers of the core.
module nlp_matmul_tb;
    localparam [33:0] IDLE_INST = 34'h1_800C_0000;   // both SRAMs deselected

    reg clk;
    reg reset;
    reg [33:0] inst;
    reg [31:0] D_xmem;
    reg acc_clear;
    reg sfu_relu;
    reg [1:0] pmem_write_sel;
    wire ofifo_valid;
    wire [255:0] sfp_out;
    wire [255:0] pmem_out;
    wire array_busy;
    wire l0_ready;
    wire l0_full;
    wire error;

    core #(.bw(4), .psum_bw(32), .row(8), .col(8), .FIFO_DEPTH(64)) dut (
        .clk(clk), .reset(reset), .inst(inst), .D_xmem(D_xmem),
        .acc_clear(acc_clear), .sfu_relu(sfu_relu),
        .pmem_write_sel(pmem_write_sel), .ofifo_valid(ofifo_valid),
        .sfp_out(sfp_out), .pmem_out(pmem_out), .array_busy(array_busy),
        .l0_ready(l0_ready), .l0_full(l0_full), .error(error)
    );

    always #5 clk = ~clk;

    reg [8*1024-1:0] program_path;
    reg [8*1024-1:0] capture_path;
    reg [8*1024-1:0] trace_path;
    reg [83:0] word;
    integer program_file;
    integer capture_file;
    integer trace_file;
    integer trace_on;
    integer code;
    integer cycles;
    integer captures;
    integer first_error_cycle;

    task apply_idle;
        begin
            inst = IDLE_INST;
            D_xmem = 32'd0;
            acc_clear = 1'b0;
            sfu_relu = 1'b0;
            pmem_write_sel = 2'd0;
        end
    endtask

    initial begin
        clk = 1'b0;
        reset = 1'b1;
        apply_idle;
        cycles = 0;
        captures = 0;
        first_error_cycle = -1;
        trace_on = 0;
        if (!$value$plusargs("PROGRAM=%s", program_path) ||
            !$value$plusargs("CAPTURE=%s", capture_path)) begin
            $display("NLP_TB_FATAL missing +PROGRAM or +CAPTURE");
            $finish;
        end
        program_file = $fopen(program_path, "r");
        capture_file = $fopen(capture_path, "w");
        if (program_file == 0 || capture_file == 0) begin
            $display("NLP_TB_FATAL cannot open the program or the capture file");
            $finish;
        end
        if ($value$plusargs("TRACE=%s", trace_path)) begin
            trace_file = $fopen(trace_path, "w");
            trace_on = (trace_file != 0);
        end

        repeat (4) @(negedge clk);
        reset = 1'b0;

        code = $fscanf(program_file, "%h", word);
        while (code == 1) begin
            @(negedge clk);
            inst = word[33:0];
            acc_clear = word[36];
            sfu_relu = word[37];
            pmem_write_sel = word[39:38];
            D_xmem = word[71:40];
            #4;
            if (word[72]) begin
                $fdisplay(capture_file, "%h", pmem_out);
                captures = captures + 1;
            end
            if (trace_on)
                $fdisplay(trace_file, "%b%b%b%b%b", error, ofifo_valid,
                          array_busy, l0_ready, l0_full);
            // error is registered: a bad control word shows one clock later.
            if (error !== 1'b0 && first_error_cycle < 0)
                first_error_cycle = cycles - 1;
            cycles = cycles + 1;
            code = $fscanf(program_file, "%h", word);
        end

        @(negedge clk);
        apply_idle;
        repeat (2) @(negedge clk);
        if (error !== 1'b0 && first_error_cycle < 0)
            first_error_cycle = cycles - 1;
        $display("NLP_TB_RESULT cycles=%0d captures=%0d error=%0d first_error_cycle=%0d ofifo_valid=%0d array_busy=%0d l0_ready=%0d l0_full=%0d",
                 cycles, captures, error, first_error_cycle, ofifo_valid,
                 array_busy, l0_ready, l0_full);
        $fclose(program_file);
        $fclose(capture_file);
        if (trace_on) $fclose(trace_file);
        $finish;
    end
endmodule

`default_nettype wire
