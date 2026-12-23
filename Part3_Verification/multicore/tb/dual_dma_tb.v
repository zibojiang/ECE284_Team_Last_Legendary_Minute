`timescale 1ns/1ps
`default_nettype none
`ifdef VERILATOR
`define STOP_WITH_ERROR $fatal(1)
`else
`define STOP_WITH_ERROR $finish_and_return(1)
`endif

// Stream-level test of eight cores behind one or two DMA channels.
//   PORTS=2  dual_dma_top, two clusters of four cores, driven over AXI4-Lite
//   PORTS=1  control: one cluster_stream that owns all eight cores
//
// Every run sends one packet per port, as the MM2S channel of a DMA would, and
// compares every returned value with the reference. There is no reset between
// runs. Even runs use vector set 0, odd runs set 1, both with the same weights.
//
//   +INPUTS=dir +TILES=n +RUNS=n   vectors, tiles of all ports, number of runs
//   +WARM=mask                     bit r set: run r reuses the resident weights
//   +STALL=percent +STALL_LEN=n +SEED=n
//                                  pauses of 1..n cycles, begun at random, on
//                                  every stream independently
//   +LATE_IN0= +LATE_IN1= +LATE_OUT0= +LATE_OUT1=
//                                  cycles by which one DMA channel is late
//   +FAULT=n +FAULT_RUN=r +FAULT_WORD=w
//                                  1 sign bit of one weight, 2 one reference
//                                  bit, 3 TLAST one beat early, 4 TLAST missing
//   +RECOVER=1                     reset DMA and clusters after a failed run
//   +REGISTERS=1                   directed register tests before the runs
module dual_dma_tb #(
    parameter PORTS = 2,
    parameter INPUT_BEATS = 512,
    parameter RESULT_ROWS = 512
);
    localparam CORES = 8/PORTS;
    localparam MAX_TILES = 64;
    localparam [2:0] OP_RELEASE = 4;
    localparam [11:0] ID=12'h00, CONFIG=12'h04, CONTROL=12'h08, RESIDENT=12'h0c, TILES=12'h10,
                      STATUS=12'h14, RELEASE_CYCLES=12'h18, OUTPUT_CYCLES=12'h1c,
                      CLUSTER_CYCLES=12'h20, WAIT_CYCLES=12'h30;
    reg clk = 0, reset = 1;
    always #5 clk = ~clk;
    integer cycle = 0;
    always @(posedge clk) cycle <= cycle + 1;

    reg [31:0] activation [0:35];
    reg [31:0] weights [0:MAX_TILES*72-1];
    reg [255:0] expected [0:MAX_TILES*16-1];
    reg [8*1024-1:0] inputs, filename;
    reg [31:0] warm_mask;
    integer total, mine, runs, run, in_beats, out_beats, failed, values, option;
    integer stall, stall_len, seed, fault, fault_run, fault_word, fault_now, recover, registers;
    integer late_in [0:1];
    integer late_out [0:1];
    reg warm = 0, launch = 0, abort = 0, run_ok;

    // Results of the present run, one entry per port.
    integer got [0:1];
    integer mismatches [0:1];
    integer last_errors [0:1];
    integer unstable [0:1];
    integer commands [0:1];
    integer stalls [0:1];
    integer most_rows [0:1];
    integer starved [0:1];
    integer blocked [0:1];
    // Set at the declaration. Verilator 5.020 takes a value assigned in the main
    // initial block for a constant there, although another process changes it.
    integer t_start = 0;
    integer t_release [0:1];
    integer t_output [0:1];

    wire [PORTS-1:0] in_valid, in_ready, in_last, out_valid, out_ready, out_last;
    wire [PORTS*64-1:0] in_data, out_data;
    wire mon_start;
    wire [PORTS-1:0] mon_valid, mon_ready;
    wire [PORTS*3-1:0] mon_op;
    wire [PORTS*16-1:0] mon_rows;
    wire [PORTS-1:0] mon_starved;

    // ------------------------------------------------------ device under test
    reg [11:0] awaddr = 0, araddr = 0;
    reg [31:0] wdata = 0;
    reg [3:0] wstrb = 0;
    reg awvalid = 0, wvalid = 0, bready = 0, arvalid = 0, rready = 0;
    wire awready, wready, bvalid, arready, rvalid;
    wire [1:0] bresp, rresp;
    wire [31:0] rdata;
    reg ctl_start = 0, ctl_reset = 0, ctl_resident = 0;
    reg [6:0] ctl_tiles = 0;
    wire [7:0] ctl_status;
    generate if (PORTS == 2) begin : g_two
        wire [7:0] keep0, keep1;
        dual_dma_top #(.CORES(CORES), .INPUT_BEATS(INPUT_BEATS), .RESULT_ROWS(RESULT_ROWS)) dut (
            .aclk(clk), .aresetn(!reset),
            .s_axi_awaddr(awaddr), .s_axi_awprot(3'd0), .s_axi_awvalid(awvalid), .s_axi_awready(awready),
            .s_axi_wdata(wdata), .s_axi_wstrb(wstrb), .s_axi_wvalid(wvalid), .s_axi_wready(wready),
            .s_axi_bresp(bresp), .s_axi_bvalid(bvalid), .s_axi_bready(bready),
            .s_axi_araddr(araddr), .s_axi_arprot(3'd0), .s_axi_arvalid(arvalid), .s_axi_arready(arready),
            .s_axi_rdata(rdata), .s_axi_rresp(rresp), .s_axi_rvalid(rvalid), .s_axi_rready(rready),
            .s0_axis_tdata(in_data[63:0]), .s0_axis_tvalid(in_valid[0]),
            .s0_axis_tready(in_ready[0]), .s0_axis_tlast(in_last[0]),
            .m0_axis_tdata(out_data[63:0]), .m0_axis_tkeep(keep0), .m0_axis_tvalid(out_valid[0]),
            .m0_axis_tready(out_ready[0]), .m0_axis_tlast(out_last[0]),
            .s1_axis_tdata(in_data[127:64]), .s1_axis_tvalid(in_valid[1]),
            .s1_axis_tready(in_ready[1]), .s1_axis_tlast(in_last[1]),
            .m1_axis_tdata(out_data[127:64]), .m1_axis_tkeep(keep1), .m1_axis_tvalid(out_valid[1]),
            .m1_axis_tready(out_ready[1]), .m1_axis_tlast(out_last[1]));
        assign ctl_status = 0;
        assign mon_start = dut.start;
        assign mon_valid = {dut.cluster1.host_valid, dut.cluster0.host_valid};
        assign mon_ready = {dut.cluster1.host_ready, dut.cluster0.host_ready};
        assign mon_op = {dut.cluster1.host_op, dut.cluster0.host_op};
        assign mon_rows[15:0] = dut.cluster0.reserved;
        assign mon_rows[31:16] = dut.cluster1.reserved;
        assign mon_starved = {dut.cluster1.starved, dut.cluster0.starved};
    end else begin : g_one
        wire busy, done;
        wire [3:0] error;
        cluster_stream #(.CORES(CORES), .INPUT_BEATS(INPUT_BEATS), .RESULT_ROWS(RESULT_ROWS)) dut (
            .clk(clk), .reset(reset || ctl_reset), .start(ctl_start), .resident(ctl_resident),
            .tiles(ctl_tiles), .busy(busy), .done(done), .error(error), .released(), .streamed(),
            .starved(), .blocked(),
            .s_axis_tdata(in_data), .s_axis_tvalid(in_valid[0]),
            .s_axis_tready(in_ready[0]), .s_axis_tlast(in_last[0]),
            .m_axis_tdata(out_data), .m_axis_tvalid(out_valid[0]),
            .m_axis_tready(out_ready[0]), .m_axis_tlast(out_last[0]));
        assign ctl_status = {error, 2'b00, done, busy};
        assign mon_start = ctl_start;
        assign mon_valid = dut.host_valid;
        assign mon_ready = dut.host_ready;
        assign mon_op = dut.host_op;
        assign mon_rows = dut.reserved;
        assign mon_starved = dut.starved;
        assign {awready, wready, bvalid, arready, rvalid, bresp, rresp, rdata} = 0;
    end endgenerate

    // ----------------------------------------------------------- DMA channels
    function [31:0] next_random;
        input [31:0] x;
        reg [31:0] y;
        begin
            y = x ^ (x << 13);
            y = y ^ (y >> 17);
            next_random = y ^ (y << 5);
        end
    endfunction

    function [63:0] packet_data;
        input integer port;
        input integer n;
        integer w;
        begin
            if (n < 18) packet_data = {activation[2*n+1], activation[2*n]};
            else begin
                w = port*mine*72 + 2*(n-18);
                packet_data = {weights[w+1], weights[w]};
                if (fault_now == 1 && w == (fault_word/2)*2)
                    packet_data = packet_data ^ (64'h8 << (32*(fault_word%2)));
            end
        end
    endfunction

    // TLAST faults concern the last port only. The other must stay clean.
    function packet_last;
        input integer port;
        input integer n;
        begin
            packet_last = (n == in_beats-1);
            if (port == PORTS-1 && fault_now == 3) packet_last = (n == in_beats-2);
            if (port == PORTS-1 && fault_now == 4) packet_last = 0;
        end
    endfunction

    genvar g;
    generate for (g=0; g<PORTS; g=g+1) begin : g_port
        reg valid = 0, last = 0, sending = 0;
        reg [63:0] data = 0;
        reg [31:0] random_in = 0, random_out = 0;
        integer beat = 0, wait_in = 0, wait_out = 0, pause_in = 0, pause_out = 0, wrong;
        assign in_valid[g] = valid;
        assign in_last[g] = last;
        assign in_data[g*64 +: 64] = data;
        always @(posedge clk) begin
            random_in <= next_random(random_in);
            if (reset || abort) begin
                valid <= 0; sending <= 0; pause_in <= 0; wait_in <= 0;
                if (reset) random_in <= 32'h5eed0001 + seed*65599 + g*7919;
            end else begin
                if (pause_in > 0) pause_in <= pause_in-1;
                else if (random_in[15:0] % 100 < stall) pause_in <= 1 + random_in[31:16] % stall_len;
                if (wait_in > 0) wait_in <= wait_in-1;
                if (valid && in_ready[g]) valid <= 0;
                if (launch) begin
                    sending <= 1; beat <= 0; wait_in <= late_in[g];
                end else if (sending && wait_in == 0 && pause_in == 0 && (!valid || in_ready[g])) begin
                    valid <= 1;
                    data <= packet_data(g, beat);
                    last <= packet_last(g, beat);
                    beat <= beat+1;
                    if (beat == in_beats-1) sending <= 0;
                end
            end
        end

        reg ready = 0, receiving = 0, held = 0, held_last = 0;
        reg [63:0] held_data = 0, golden;
        wire [63:0] value = out_data[g*64 +: 64];
        assign out_ready[g] = ready;
        always @(posedge clk) begin
            random_out <= next_random(random_out);
            held <= out_valid[g] && !ready && !reset && !abort;
            held_data <= value;
            held_last <= out_last[g];
            if (reset || abort) begin
                ready <= 0; receiving <= 0; pause_out <= 0; wait_out <= 0; held <= 0;
                if (reset) random_out <= 32'h0dd5eed1 + seed*104729 + g*15485863;
            end else begin
                if (pause_out > 0) pause_out <= pause_out-1;
                else if (random_out[15:0] % 100 < stall) pause_out <= 1 + random_out[31:16] % stall_len;
                if (wait_out > 0) wait_out <= wait_out-1;
                if (launch) begin
                    receiving <= 1; wait_out <= late_out[g];
                    got[g] <= 0; mismatches[g] <= 0; last_errors[g] <= 0; unstable[g] <= 0;
                    t_output[g] <= -1;
                end
                ready <= receiving && wait_out == 0 && pause_out == 0;
                if (held && !(out_valid[g] && value === held_data && out_last[g] === held_last))
                    unstable[g] <= unstable[g]+1;
                if (out_valid[g] && ready) begin
                    // Two signed 32-bit values per beat. Extra beats count as wrong.
                    golden = expected[(g*mine*16 + got[g]/4) % (MAX_TILES*16)] >> (64*(got[g]%4));
                    wrong = 0;
                    if (got[g] >= out_beats || value[31:0] !== golden[31:0]) wrong = wrong+1;
                    if (got[g] >= out_beats || value[63:32] !== golden[63:32]) wrong = wrong+1;
                    if (wrong != 0 && mismatches[g] < 2)
                        $display("MISMATCH run=%0d port=%0d tile=%0d pixel=%0d lanes=%0d,%0d read=%h reference=%h",
                                 run, g, g*mine+got[g]/64, (got[g]/4)%16, 2*(got[g]%4), 2*(got[g]%4)+1, value, golden);
                    mismatches[g] <= mismatches[g]+wrong;
                    if (out_last[g] !== (got[g] == out_beats-1)) last_errors[g] <= last_errors[g]+1;
                    got[g] <= got[g]+1;
                    t_output[g] <= cycle;
                end
            end
        end

        always @(posedge clk) begin
            if (launch) begin
                commands[g] <= 0; stalls[g] <= 0; most_rows[g] <= 0; t_release[g] <= -1;
                starved[g] <= 0; blocked[g] <= 0;
            end else begin
                if (mon_starved[g]) starved[g] <= starved[g]+1;
                if (out_valid[g] && !out_ready[g]) blocked[g] <= blocked[g]+1;
                if (mon_valid[g] && mon_ready[g]) begin
                    commands[g] <= commands[g]+1;
                    if (mon_op[g*3 +: 3] == OP_RELEASE) t_release[g] <= cycle;
                end else if (mon_valid[g]) stalls[g] <= stalls[g]+1;
                if (mon_rows[g*16 +: 16] > most_rows[g]) most_rows[g] <= mon_rows[g*16 +: 16];
            end
        end
    end endgenerate
    always @(posedge clk) if (mon_start) t_start <= cycle;

    // --------------------------------------------------------------- control
    // Everything below changes its signals at the falling edge.
    task stop;
        input [8*48-1:0] reason;
        begin
            $display("FAIL dual_dma_tb %0s", reason);
            `STOP_WITH_ERROR;
        end
    endtask

    // A positive gap delays AW behind W, and the response handshake.
    task bus_write;
        input [11:0] address;
        input [31:0] value;
        input [3:0] strobe;
        input integer gap;
        begin
            @(negedge clk);
            wdata = value; wstrb = strobe; wvalid = 1;
            repeat (gap) @(negedge clk);
            awaddr = address; awvalid = 1;
            while (!(awready && wready)) @(negedge clk);
            @(negedge clk);
            awvalid = 0; wvalid = 0;
            repeat (gap) @(negedge clk);
            bready = 1;
            while (!bvalid) @(negedge clk);
            if (bresp != 0) stop("write response");
            @(negedge clk);
            bready = 0;
        end
    endtask

    task bus_read;
        input [11:0] address;
        output [31:0] value;
        input integer gap;
        begin
            @(negedge clk);
            araddr = address; arvalid = 1;
            while (!arready) @(negedge clk);
            @(negedge clk);
            arvalid = 0;
            repeat (gap) @(negedge clk);
            rready = 1;
            while (!rvalid) @(negedge clk);
            value = rdata;
            if (rresp != 0) stop("read response");
            @(negedge clk);
            rready = 0;
        end
    endtask

    task expect_value;
        input [11:0] address;
        input [31:0] wanted;
        input integer gap;
        reg [31:0] value;
        begin
            bus_read(address, value, gap);
            if (value !== wanted) begin
                $display("REGISTER address=%h read=%h expected=%h", address, value, wanted);
                stop("register value");
            end
        end
    endtask

    task load;
        input integer set;
        begin
            $sformat(filename, "%0s/%0d/input.hex", inputs, set);
            $readmemh(filename, activation);
            $sformat(filename, "%0s/%0d/relu.hex", inputs, set);
            $readmemh(filename, expected, 0, total*16-1);
        end
    endtask

    // Configure, start the DMA channels, then the clusters.
    task begin_run;
        begin
            in_beats = warm ? 18 : 18+36*mine;
            out_beats = 64*mine;
            if (PORTS == 2) begin
                bus_write(TILES, mine, 4'hf, 0);
                bus_write(RESIDENT, {31'd0, warm}, 4'hf, 0);
            end else begin
                @(negedge clk);
                ctl_tiles = mine; ctl_resident = warm;
            end
            @(negedge clk); launch = 1;
            @(negedge clk); launch = 0;
            if (PORTS == 2) bus_write(CONTROL, 32'd1, 4'hf, 0);
            else begin
                @(negedge clk); ctl_start = 1;
                @(negedge clk); ctl_start = 0;
            end
        end
    endtask

    task soft_reset;
        begin
            @(negedge clk); abort = 1;
            @(negedge clk); abort = 0;
            if (PORTS == 2) bus_write(CONTROL, 32'd2, 4'hf, 0);
            else begin
                ctl_reset = 1;
                @(negedge clk); ctl_reset = 0;
            end
            repeat (4) @(negedge clk);
        end
    endtask

    task finish_run;
        output passed;
        reg [31:0] status;
        integer limit, k, release_last, output_last;
        begin
            status = 0;
            limit = cycle+100000;
            while ((status & {PORTS{8'h03}}) != {PORTS{8'h02}} && (status & 32'h4040) == 0 && cycle < limit) begin
                if (PORTS == 2) bus_read(STATUS, status, 0);
                else begin
                    @(negedge clk); status = ctl_status;
                end
            end
            repeat (4) @(negedge clk);
            passed = 1;
            release_last = 0;
            output_last = 0;
            for (k=0; k<PORTS; k=k+1) begin
                if (got[k] != out_beats || mismatches[k] != 0 || last_errors[k] != 0 || unstable[k] != 0 ||
                    commands[k] != 36+mine*(warm ? 19 : 55) || status[8*k +: 8] != 8'h02) passed = 0;
                if (t_release[k]-t_start > release_last) release_last = t_release[k]-t_start;
                if (t_output[k]-t_start > output_last) output_last = t_output[k]-t_start;
                $display("PORT run=%0d port=%0d release=%0d output=%0d commands=%0d stalls=%0d starved=%0d blocked=%0d rows=%0d beats=%0d mismatches=%0d tlast=%0d unstable=%0d status=%0d",
                         run, k, t_release[k]-t_start, t_output[k]-t_start, commands[k], stalls[k], starved[k], blocked[k],
                         most_rows[k], got[k], mismatches[k], last_errors[k], unstable[k], status[8*k +: 8]);
            end
            // The hardware counters must equal the counts of this testbench.
            if (PORTS == 2 && passed) begin
                expect_value(RELEASE_CYCLES, release_last, 0);
                expect_value(OUTPUT_CYCLES, output_last, 0);
                for (k=0; k<PORTS; k=k+1) begin
                    expect_value(CLUSTER_CYCLES+8*k, t_release[k]-t_start, 0);
                    expect_value(CLUSTER_CYCLES+8*k+4, t_output[k]-t_start, 0);
                    expect_value(WAIT_CYCLES+8*k, starved[k], 0);
                    expect_value(WAIT_CYCLES+8*k+4, blocked[k], 0);
                end
            end
            $display("RUN run=%0d warm=%0d passed=%0d release=%0d output=%0d", run, warm, passed, release_last, output_last);
        end
    endtask

    task register_tests;
        integer k;
        begin
            expect_value(ID, 32'h44444d41, 0);
            expect_value(CONFIG, (RESULT_ROWS<<16)+(2<<8)+CORES, 3);
            expect_value(TILES, 0, 0);
            expect_value(RESIDENT, 0, 0);
            expect_value(STATUS, 0, 0);
            bus_write(TILES, 32'd8, 4'h7, 0);           // partial write
            bus_write(12'h050, 32'd8, 4'hf, 0);         // 0x10 plus 0x40
            bus_write(12'h410, 32'd8, 4'hf, 0);
            expect_value(TILES, 0, 0);
            expect_value(12'h054, 0, 0);
            expect_value(CONTROL, 0, 0);
            bus_write(RESIDENT, 32'd1, 4'hf, 3);
            expect_value(RESIDENT, 1, 2);
            for (k=0; k<3; k=k+1) begin                 // unusable tile counts
                bus_write(TILES, k == 0 ? 32'd0 : k == 1 ? 32'd6 : 32'd68, 4'hf, k);
                bus_write(CONTROL, 32'd1, 4'hf, k);
                expect_value(STATUS, 32'h8080, 0);
            end
            // Reset while weights are loaded, while the arrays compute, and while
            // results are read. The runs that follow must be unaffected.
            run = -1;
            warm = 0;
            load(0);
            for (k=0; k<4; k=k+1) begin
                begin_run;
                repeat (60+110*k) @(negedge clk);
                expect_value(STATUS, 32'h0101, 0);
                soft_reset;
                expect_value(STATUS, 0, 0);
                expect_value(TILES, mine, 0);
            end
            $display("REGISTERS passed");
        end
    endtask

    initial begin
        stall = 0; stall_len = 1; seed = 1; fault = 0; fault_run = 0; fault_word = 0; fault_now = 0;
        recover = 0; registers = 0; failed = 0; values = 0; run = 0; mine = 1;
        in_beats = 18; out_beats = 64;
        late_in[0] = 0; late_in[1] = 0; late_out[0] = 0; late_out[1] = 0;
        if (!$value$plusargs("INPUTS=%s", inputs) || !$value$plusargs("TILES=%d", total) ||
            !$value$plusargs("RUNS=%d", runs) || !$value$plusargs("WARM=%d", warm_mask)) stop("missing arguments");
        if ($value$plusargs("STALL=%d", option)) stall = option;
        if ($value$plusargs("STALL_LEN=%d", option)) stall_len = option;
        if ($value$plusargs("SEED=%d", option)) seed = option;
        if ($value$plusargs("LATE_IN0=%d", option)) late_in[0] = option;
        if ($value$plusargs("LATE_IN1=%d", option)) late_in[1] = option;
        if ($value$plusargs("LATE_OUT0=%d", option)) late_out[0] = option;
        if ($value$plusargs("LATE_OUT1=%d", option)) late_out[1] = option;
        if ($value$plusargs("FAULT=%d", option)) fault = option;
        if ($value$plusargs("FAULT_RUN=%d", option)) fault_run = option;
        if ($value$plusargs("FAULT_WORD=%d", option)) fault_word = option;
        if ($value$plusargs("RECOVER=%d", option)) recover = option;
        if ($value$plusargs("REGISTERS=%d", option)) registers = option;
        if (total > MAX_TILES || total < 8 || total % 8 != 0 || stall_len < 1) stop("unsupported arguments");
        mine = total/PORTS;
        $sformat(filename, "%0s/weight.hex", inputs);
        $readmemh(filename, weights, 0, total*72-1);
        repeat (5) @(negedge clk);
        reset = 0;
        repeat (3) @(negedge clk);
        if (registers != 0) register_tests;
        for (run=0; run<runs; run=run+1) begin
            warm = warm_mask[run];
            fault_now = (run == fault_run) ? fault : 0;
            load(run % 2);
            if (fault_now == 2) expected[fault_word/8][(fault_word%8)*32] = !expected[fault_word/8][(fault_word%8)*32];
            begin_run;
            // A second start must be ignored while the clusters are busy.
            if (registers != 0) bus_write(CONTROL, 32'd1, 4'hf, 0);
            finish_run(run_ok);
            if (run_ok) values = values+2*out_beats*PORTS;
            else begin
                failed = failed+1;
                if (recover != 0) soft_reset;
            end
        end
        if (failed == 0) begin
            $display("PASS dual_dma_tb runs=%0d values=%0d", runs, values);
            $finish;
        end else begin
            $display("FAIL dual_dma_tb failed_runs=%0d of %0d", failed, runs);
            `STOP_WITH_ERROR;
        end
    end
    initial begin
        #20000000;
        stop("watchdog");
    end
endmodule
`default_nettype wire
