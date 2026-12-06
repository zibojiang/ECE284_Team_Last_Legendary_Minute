`timescale 1ns/1ps
`default_nettype none

// Direct-control, single-array WS/OS comparison. There is no extra instruction
// register: controls are stable before tick's rising edge. Initial reset is
// excluded; every subsequent edge, including drains and tile boundaries, is
// counted in exactly one phase. All output values come from real PMEM reads.
//
// -DDATAFLOW_OS selects the unchanged output_stationary core. +TAPWISE=1
// unloads each tap; otherwise OS accumulates all nine taps inside the PEs.
// Input/weight packing and golden files are supplied by the Python runner.
module dataflow_perf_tb;
    parameter TILES = 4;
    parameter FIFO_DEPTH = 16;
    localparam WEIGHT_BASE = 1024;
    localparam RESULT_BASE = 512;
    localparam P_INPUT = 0, P_WEIGHT = 1, P_WEIGHT_PREP = 2;
    localparam P_ACT_PREP = 3, P_EXEC = 4, P_DRAIN = 5;
    localparam P_PARTIAL = 6, P_SFU = 7, P_RELU = 8;
    localparam P_READBACK = 9, P_LIFECYCLE = 10;

    reg clk = 0;
    reg reset = 1;
    reg [33:0] inst;
    reg [31:0] D_xmem;
    reg acc_clear, sfu_relu;
    reg [1:0] pmem_write_sel;
    reg psum_shift;
    wire [255:0] sfp_out, pmem_out;
    wire ofifo_valid, array_busy, l0_ready, l0_full, core_error;
`ifdef DATAFLOW_OS
    wire ififo_ready, ififo_full;
`endif

    core #(.bw(4), .psum_bw(32), .row(8), .col(8),
           .FIFO_DEPTH(FIFO_DEPTH)) dut (
        .clk(clk), .reset(reset), .inst(inst), .D_xmem(D_xmem),
        .acc_clear(acc_clear), .sfu_relu(sfu_relu),
        .pmem_write_sel(pmem_write_sel), .ofifo_valid(ofifo_valid),
        .sfp_out(sfp_out), .pmem_out(pmem_out),
        .array_busy(array_busy), .l0_ready(l0_ready), .l0_full(l0_full),
`ifdef DATAFLOW_OS
        .psum_shift(psum_shift),
        .ififo_ready(ififo_ready), .ififo_full(ififo_full),
`endif
        .error(core_error)
    );

    reg [31:0] inputs [0:143];
    reg [31:0] weights [0:TILES*72-1];
    reg [255:0] golden_raw [0:TILES*16-1];
    reg [255:0] golden_relu [0:TILES*16-1];
    reg [8*1024-1:0] vector_dir, output_dir, file_path;
    reg [8*24-1:0] variant;
    integer tapwise = 0;
    integer tile = -1, tap = -1, pixel = -1;
    integer pixel_tile, i, j, fd, scan_status;
    integer raw_file, relu_file;
    integer phase_cycles [0:10];
    integer phase_sum;
    integer cycles = 0;
    integer xmem_writes = 0, xmem_reads = 0;
    integer input_writes = 0, weight_writes = 0;
    integer pmem_reads = 0, pmem_writes = 0;
    integer l0_pushes = 0, ififo_pushes = 0, weight_loads = 0;
    integer executes = 0, shifts = 0, ofifo_pops = 0;
    integer acc_commands = 0, relu_commands = 0;
    integer raw_lanes = 0, relu_lanes = 0;
    integer array_busy_cycles = 0, idle_cycles = 0;

    task fail;
        input [8*160-1:0] reason;
        begin
            $display("FAIL dataflow_perf_tb variant=%0s tile=%0d tap=%0d pixel=%0d lane=-1 cycle=%0d reason=%0s inst=%h",
                     variant, tile, tap, pixel, cycles, reason, inst);
            $finish_and_return(1);
        end
    endtask

    task idle_controls;
        begin
            inst = 34'b0;
            inst[32:31] = 2'b11;
            inst[19:18] = 2'b11;
            D_xmem = 0;
            acc_clear = 0;
            sfu_relu = 0;
            pmem_write_sel = 0;
            psum_shift = 0;
        end
    endtask

    // Activity counters observe the very controls presented at this edge.
    // array_busy_cycles includes offered tokens (the RTL busy port does too).
    // idle_cycles means no memory/datapath command AND no in-flight array work.
    // It is an activity metric, independent of the exclusive phase accounting.
    task tick;
        input integer phase;
        begin
            #0.5 clk = 0;
            #0.49;
            if (!reset) begin
                if (phase < 0 || phase > 10) fail("invalid phase");
                if (inst[2] && l0_full !== 1'b0) fail("L0 push when full or unknown");
                if (inst[3] && l0_ready !== 1'b1) fail("L0 pop without ready");
                if (inst[6] && ofifo_valid !== 1'b1) fail("OFIFO pop without valid");
`ifdef DATAFLOW_OS
                if (inst[5] && ififo_full !== 1'b0) fail("IFIFO push when full or unknown");
                if (inst[4] && ififo_ready !== 1'b1) fail("IFIFO pop without ready");
                if (psum_shift && array_busy !== 1'b0) fail("shift while array busy");
                if (psum_shift && dut.datapath.ofifo_full !== 1'b0)
                    fail("shift without OFIFO capacity");
`endif
                cycles = cycles + 1;
                phase_cycles[phase] = phase_cycles[phase] + 1;
                if (!inst[19]) begin
                    if (inst[18]) xmem_reads = xmem_reads + 1;
                    else begin
                        xmem_writes = xmem_writes + 1;
                        if (phase == P_INPUT) input_writes = input_writes + 1;
                        else if (phase == P_WEIGHT) weight_writes = weight_writes + 1;
                        else fail("XMEM write outside loading phases");
                    end
                end
                if (!inst[32]) begin
                    if (inst[31]) pmem_reads = pmem_reads + 1;
                    else pmem_writes = pmem_writes + 1;
                end
                if (inst[2]) l0_pushes = l0_pushes + 1;
                if (inst[5]) ififo_pushes = ififo_pushes + 1;
                if (inst[0]) weight_loads = weight_loads + 1;
                if (inst[1]) executes = executes + 1;
                if (psum_shift) shifts = shifts + 1;
                if (inst[6]) ofifo_pops = ofifo_pops + 1;
                if (inst[33]) acc_commands = acc_commands + 1;
                if (sfu_relu) relu_commands = relu_commands + 1;
                if (array_busy === 1'b1) array_busy_cycles = array_busy_cycles + 1;
                if (array_busy !== 1'b0 && array_busy !== 1'b1)
                    fail("unknown array_busy");
                if (inst[19] && inst[32] && !inst[33] && !(|inst[6:0]) &&
                    !acc_clear && !sfu_relu && !psum_shift && !array_busy)
                    idle_cycles = idle_cycles + 1;
            end
            #0.01 clk = 1;
            #0.01;
            if (!reset && core_error !== 1'b0) fail("core.error asserted");
            if (cycles > 100000) fail("cycle watchdog");
        end
    endtask

    task check_scan;
        begin
            if (scan_status != 1) begin
                $display("FAIL dataflow_perf_tb tile=%0d pixel=%0d lane=-1 file=%0s reason=missing_or_invalid_vector",
                         tile, pixel, file_path);
                $finish_and_return(1);
            end
        end
    endtask

    // Reading through fscanf provides an explicit failure for short fixtures,
    // rather than letting an uninitialized expected word silently pass.
    task load_vectors;
        integer n, input_count;
        reg [31:0] word32;
        reg [255:0] word256;
        begin
`ifdef DATAFLOW_OS
            input_count = 144;
            $sformat(file_path, "%0s/os_input.hex", vector_dir);
`else
            input_count = 36;
            $sformat(file_path, "%0s/input.hex", vector_dir);
`endif
            fd = $fopen(file_path, "r");
            if (!fd) fail("cannot open input fixture");
            for (n = 0; n < input_count; n = n + 1) begin
                scan_status = $fscanf(fd, "%h", word32);
                check_scan;
                if ((^word32) === 1'bx) fail("unknown input fixture bits");
                inputs[n] = word32;
            end
            $fclose(fd);
`ifdef DATAFLOW_OS
            $sformat(file_path, "%0s/os_weight.hex", vector_dir);
`else
            $sformat(file_path, "%0s/weight.hex", vector_dir);
`endif
            fd = $fopen(file_path, "r");
            if (!fd) fail("cannot open weight fixture");
            for (n = 0; n < TILES*72; n = n + 1) begin
                scan_status = $fscanf(fd, "%h", word32);
                check_scan;
                if ((^word32) === 1'bx) fail("unknown weight fixture bits");
                weights[n] = word32;
            end
            $fclose(fd);
            $sformat(file_path, "%0s/raw.hex", vector_dir);
            fd = $fopen(file_path, "r");
            if (!fd) fail("cannot open raw golden fixture");
            for (n = 0; n < TILES*16; n = n + 1) begin
                scan_status = $fscanf(fd, "%h", word256);
                check_scan;
                if ((^word256) === 1'bx) fail("unknown raw golden bits");
                golden_raw[n] = word256;
            end
            $fclose(fd);
            $sformat(file_path, "%0s/relu.hex", vector_dir);
            fd = $fopen(file_path, "r");
            if (!fd) fail("cannot open ReLU golden fixture");
            for (n = 0; n < TILES*16; n = n + 1) begin
                scan_status = $fscanf(fd, "%h", word256);
                check_scan;
                if ((^word256) === 1'bx) fail("unknown ReLU golden bits");
                golden_relu[n] = word256;
            end
            $fclose(fd);
        end
    endtask

    task compare_vector;
        input [255:0] actual;
        input [255:0] expected;
        input is_relu;
        integer lane;
        reg signed [31:0] got, wanted;
        begin
            for (lane = 0; lane < 8; lane = lane + 1) begin
                got = actual[lane*32 +: 32];
                wanted = expected[lane*32 +: 32];
                if (got !== wanted) begin
                    $display("FAIL dataflow_perf_tb: relu=%0d tile=%0d pixel=%0d lane=%0d got=%0d expected=%0d variant=%0s tag=%0d cycle=%0d",
                             is_relu, tile, pixel, lane, got, wanted, variant, tile+1, cycles);
                    $finish_and_return(1);
                end
                if (is_relu) relu_lanes = relu_lanes + 1;
                else raw_lanes = raw_lanes + 1;
            end
        end
    endtask

    task load_scratchpad;
        integer n, input_count;
        begin
`ifdef DATAFLOW_OS
            input_count = 144;
`else
            input_count = 36;
`endif
            // Each output-channel tile pays for all input and weight writes.
            idle_controls;
            inst[19:18] = 2'b00;
            for (n = 0; n < input_count; n = n + 1) begin
                inst[17:7] = n;
                D_xmem = inputs[n];
                tick(P_INPUT);
            end
            for (n = 0; n < 72; n = n + 1) begin
                inst[17:7] = WEIGHT_BASE + n;
                D_xmem = weights[tile*72+n];
                tick(P_WEIGHT);
            end
            idle_controls;
        end
    endtask

    // Exactly N+1 clocks for N SRAM reads and N FIFO pushes. Consumers use
    // the preceding read, while this edge may register the next read address.
    // gather=1 addresses only the 16 valid pixels in the 6x6 padded WS input.
    task fill_buffer;
        input integer base, count, phase;
        input to_ififo, gather;
        integer n, address;
        begin
            idle_controls;
            for (n = 0; n <= count; n = n + 1) begin
                inst[19:18] = (n < count) ? 2'b01 : 2'b11;
                if (n < count) begin
                    if (gather) address = (n/4 + tap/3)*6 + n%4 + tap%3;
                    else address = base + n;
                    inst[17:7] = address;
                end
                inst[2] = (n > 0) && !to_ififo;
                inst[5] = (n > 0) && to_ififo;
                tick(phase);
            end
            idle_controls;
        end
    endtask

    task drain_array;
        integer waits;
        begin
            idle_controls;
            waits = 0;
            // Permit combinational busy to reflect the removed input token.
            #0.01;
            while (array_busy !== 1'b0) begin
                tick(P_DRAIN);
                waits = waits + 1;
                if (waits > 128) fail("array drain timeout");
            end
        end
    endtask

    task write_ofifo;
        input integer base, count;
        input reverse_order;
        integer n;
        begin
            idle_controls;
            inst[32:31] = 2'b00;
            inst[6] = 1;
            for (n = 0; n < count; n = n + 1) begin
                if (reverse_order) inst[30:20] = base + count - 1 - n;
                else inst[30:20] = base + n;
                tick(P_PARTIAL);
            end
            idle_controls;
            if (dut.datapath.output_buffer.lane_empty !== 8'hff)
                fail("OFIFO lanes not empty after writeback");
        end
    endtask

`ifdef DATAFLOW_OS
    task unload_os;
        input integer base;
        integer n;
        begin
            drain_array;
            psum_shift = 1;
            for (n = 0; n < 8; n = n + 1) tick(P_DRAIN);
            idle_controls;
            // South-most row leaves first; restore ascending pixel addresses.
            write_ofifo(base, 8, 1'b1);
        end
    endtask
`endif

    task run_array;
        integer n;
        begin
`ifdef DATAFLOW_OS
            for (pixel_tile = 0; pixel_tile < 2; pixel_tile = pixel_tile + 1) begin
                for (tap = 0; tap < 9; tap = tap + 1) begin
                    fill_buffer(WEIGHT_BASE+tap*8, 8, P_WEIGHT_PREP, 1'b1, 1'b0);
                    fill_buffer(pixel_tile*72+tap*8, 8, P_ACT_PREP, 1'b0, 1'b0);
                    idle_controls;
                    inst[4] = 1;
                    inst[3] = 1;
                    inst[1] = 1;
                    for (n = 0; n < 8; n = n + 1) tick(P_EXEC);
                    idle_controls;
                    if (tapwise) unload_os(tap*16+pixel_tile*8);
                end
                if (!tapwise) unload_os(RESULT_BASE+pixel_tile*8);
            end
`else
            for (tap = 0; tap < 9; tap = tap + 1) begin
                fill_buffer(WEIGHT_BASE+tap*8, 8, P_WEIGHT_PREP, 1'b0, 1'b0);
                if (array_busy !== 1'b0) fail("weight-load fence violated");
                inst[3] = 1;
                inst[0] = 1;
                for (n = 0; n < 8; n = n + 1) tick(P_WEIGHT_PREP);
                drain_array;
                fill_buffer(0, 16, P_ACT_PREP, 1'b0, 1'b1);
                if (array_busy !== 1'b0) fail("execute fence violated");
                inst[3] = 1;
                inst[1] = 1;
                for (n = 0; n < 16; n = n + 1) tick(P_EXEC);
                drain_array;
                write_ofifo(tap*16, 16, 1'b0);
            end
`endif
            tap = -1;
        end
    endtask

    task accumulate_taps;
        integer n;
        begin
            for (pixel = 0; pixel < 16; pixel = pixel + 1) begin
                idle_controls;
                acc_clear = 1;
                tick(P_SFU);
                acc_clear = 0;
                // Nine true PMEM reads followed one clock later by nine
                // accumulation commands; no legacy acc_addr fixture is used.
                for (n = 0; n <= 9; n = n + 1) begin
                    inst[32:31] = (n < 9) ? 2'b01 : 2'b11;
                    if (n < 9) inst[30:20] = n*16 + pixel;
                    inst[33] = (n > 0);
                    tick(P_SFU);
                end
                idle_controls;
                pmem_write_sel = 1;
                inst[32:31] = 2'b00;
                inst[30:20] = RESULT_BASE + pixel;
                tick(P_SFU);
            end
            idle_controls;
        end
    endtask

    task relu_and_readback;
        begin
            for (pixel = 0; pixel < 16; pixel = pixel + 1) begin
                idle_controls;
                inst[32:31] = 2'b01;
                inst[30:20] = RESULT_BASE + pixel;
                tick(P_RELU);
                // This necessary raw->ReLU read also verifies the raw result.
                compare_vector(pmem_out, golden_raw[tile*16+pixel], 1'b0);
                $fwrite(raw_file, "%0d %0d %064h\n", tile+1, pixel, pmem_out);
                inst[32:31] = 2'b11;
                sfu_relu = 1;
                tick(P_RELU);
                sfu_relu = 0;
                pmem_write_sel = 2;
                inst[32:31] = 2'b00;
                tick(P_RELU);
            end
            idle_controls;
            inst[32:31] = 2'b01;
            for (pixel = 0; pixel < 16; pixel = pixel + 1) begin
                inst[30:20] = RESULT_BASE + pixel;
                tick(P_READBACK);
                compare_vector(pmem_out, golden_relu[tile*16+pixel], 1'b1);
                $fwrite(relu_file, "%0d %0d %064h\n", tile+1, pixel, pmem_out);
            end
            idle_controls;
            pixel = -1;
        end
    endtask

    task require_count;
        input [8*32-1:0] name;
        input integer actual, expected;
        begin
            if (actual != expected) begin
                $display("FAIL dataflow_perf_tb variant=%0s tile=%0d pixel=%0d lane=-1 counter=%0s got=%0d expected=%0d",
                         variant, tile, pixel, name, actual, expected);
                $finish_and_return(1);
            end
        end
    endtask

    task verify_totals;
        integer count, partials;
        begin
            count = tile + 1;
`ifdef DATAFLOW_OS
            partials = tapwise ? 144 : 16;
            require_count("xmem_writes", xmem_writes, count*216);
            require_count("input_writes", input_writes, count*144);
            require_count("xmem_reads", xmem_reads, count*288);
            require_count("l0_pushes", l0_pushes, count*144);
            require_count("ififo_pushes", ififo_pushes, count*144);
            require_count("weight_loads", weight_loads, 0);
            require_count("shifts", shifts, count*partials);
            require_count("ofifo_pops", ofifo_pops, count*partials);
            require_count("pmem_reads", pmem_reads, count*(tapwise ? 176 : 32));
            require_count("pmem_writes", pmem_writes, count*(tapwise ? 176 : 32));
            require_count("acc_commands", acc_commands, count*(tapwise ? 144 : 0));
`else
            require_count("xmem_writes", xmem_writes, count*108);
            require_count("input_writes", input_writes, count*36);
            require_count("xmem_reads", xmem_reads, count*216);
            require_count("l0_pushes", l0_pushes, count*216);
            require_count("ififo_pushes", ififo_pushes, 0);
            require_count("weight_loads", weight_loads, count*72);
            require_count("shifts", shifts, 0);
            require_count("ofifo_pops", ofifo_pops, count*144);
            require_count("pmem_reads", pmem_reads, count*176);
            require_count("pmem_writes", pmem_writes, count*176);
            require_count("acc_commands", acc_commands, count*144);
`endif
            require_count("weight_writes", weight_writes, count*72);
            require_count("executes", executes, count*144);
            require_count("relu_commands", relu_commands, count*16);
            require_count("raw_lanes", raw_lanes, count*128);
            require_count("relu_lanes", relu_lanes, count*128);
            phase_sum = 0;
            for (j = 0; j < 11; j = j + 1) phase_sum = phase_sum + phase_cycles[j];
            require_count("phase_sum", phase_sum, cycles);
        end
    endtask

    initial begin
        idle_controls;
        for (i = 0; i < 11; i = i + 1) phase_cycles[i] = 0;
        if ((TILES != 1 && TILES != 4 && TILES != 8) || FIFO_DEPTH != 16)
            fail("requires TILES=1/4/8 and FIFO_DEPTH=16");
        if (!$value$plusargs("VECTOR_DIR=%s", vector_dir)) vector_dir = ".";
        if (!$value$plusargs("OUTPUT_DIR=%s", output_dir)) output_dir = ".";
`ifdef DATAFLOW_OS
        if (!$value$plusargs("TAPWISE=%d", tapwise)) tapwise = 0;
        if (tapwise != 0 && tapwise != 1) fail("TAPWISE must be 0 or 1");
        variant = tapwise ? "os_tapwise" : "os_inplace";
`else
        variant = "ws";
`endif
        load_vectors;
        $sformat(file_path, "%0s/raw_readback.txt", output_dir);
        raw_file = $fopen(file_path, "w");
        if (!raw_file) fail("cannot create raw readback file");
        $sformat(file_path, "%0s/relu_readback.txt", output_dir);
        relu_file = $fopen(file_path, "w");
        if (!relu_file) fail("cannot create ReLU readback file");

        repeat (3) tick(P_LIFECYCLE); // Initial reset is the sole excluded work.
        reset = 0;
        for (tile = 0; tile < TILES; tile = tile + 1) begin
            load_scratchpad;
            run_array;
`ifdef DATAFLOW_OS
            if (tapwise) accumulate_taps;
`else
            accumulate_taps;
`endif
            relu_and_readback;
            // A real terminal/boundary idle edge retires read-valid state and
            // is charged for every tile, including the last tile.
            tick(P_LIFECYCLE);
            if (array_busy !== 1'b0) fail("array not idle at tile boundary");
            if (l0_ready !== 1'b0 || l0_full !== 1'b0)
                fail("L0 not empty at tile boundary");
`ifdef DATAFLOW_OS
            if (ififo_ready !== 1'b0 || ififo_full !== 1'b0)
                fail("IFIFO not empty at tile boundary");
`endif
            if (ofifo_valid !== 1'b0 || dut.datapath.output_buffer.lane_empty !== 8'hff)
                fail("OFIFO not empty at tile boundary");
            verify_totals;
        end
        $fclose(raw_file);
        $fclose(relu_file);
        $display("DATAFLOW_RESULT variant=%0s tiles=%0d cycles=%0d xmem_writes=%0d xmem_reads=%0d input_writes=%0d weight_writes=%0d pmem_reads=%0d pmem_writes=%0d l0_pushes=%0d ififo_pushes=%0d weight_loads=%0d executes=%0d shifts=%0d ofifo_pops=%0d acc_commands=%0d relu_commands=%0d raw_lanes=%0d relu_lanes=%0d array_busy_cycles=%0d idle_cycles=%0d",
                 variant, TILES, cycles, xmem_writes, xmem_reads, input_writes,
                 weight_writes, pmem_reads, pmem_writes, l0_pushes,
                 ififo_pushes, weight_loads, executes, shifts, ofifo_pops,
                 acc_commands, relu_commands, raw_lanes, relu_lanes,
                 array_busy_cycles, idle_cycles);
        $display("DATAFLOW_PHASE name=input_load cycles=%0d", phase_cycles[P_INPUT]);
        $display("DATAFLOW_PHASE name=weight_load cycles=%0d", phase_cycles[P_WEIGHT]);
        $display("DATAFLOW_PHASE name=weight_prepare cycles=%0d", phase_cycles[P_WEIGHT_PREP]);
        $display("DATAFLOW_PHASE name=activation_prepare cycles=%0d", phase_cycles[P_ACT_PREP]);
        $display("DATAFLOW_PHASE name=execute cycles=%0d", phase_cycles[P_EXEC]);
        $display("DATAFLOW_PHASE name=drain cycles=%0d", phase_cycles[P_DRAIN]);
        $display("DATAFLOW_PHASE name=partial_writeback cycles=%0d", phase_cycles[P_PARTIAL]);
        $display("DATAFLOW_PHASE name=sfu cycles=%0d", phase_cycles[P_SFU]);
        $display("DATAFLOW_PHASE name=relu cycles=%0d", phase_cycles[P_RELU]);
        $display("DATAFLOW_PHASE name=output_readback cycles=%0d", phase_cycles[P_READBACK]);
        $display("DATAFLOW_PHASE name=lifecycle cycles=%0d", phase_cycles[P_LIFECYCLE]);
        $display("PASS dataflow_perf_tb");
        $finish_and_return(0);
    end

    initial begin
        #2000000;
        fail("global watchdog timeout");
    end
endmodule

`default_nettype wire
