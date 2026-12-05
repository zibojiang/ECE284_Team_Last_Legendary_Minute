// Created by prof. Mingu Kang @VVIP Lab in UCSD ECE department
// Please do not spread this code without permission
`timescale 1ns/1ps
`default_nettype none

// Completed from references/ece284fa25/project/core_tb.v for the
// output-stationary core.
// Retained: course signal names, exact 34-bit instruction packing, registered
// *_q controls, manual clock, the per-kernel load/execute loop, binary file
// names and three header tokens, and the address-file-driven accumulation
// loop. Original reference stays unchanged.
// Adapted to the dataflow: weights go to IFIFO (template bits [5:4]) instead
// of PE registers, an activation word holds one input channel for the eight
// output pixels of a pixel tile, and psum_shift unloads the array into OFIFO.
// Extensions complete required SRAM accumulation/ReLU writebacks, expose
// public readback/status, and add strict checks, case iteration, and captures.
// psum_bw is 32 to match the project's existing export format.
//
// Two schedules drive the same hardware:
//   in-place (default): the PEs accumulate all nine kernel positions and are
//     unloaded once per pixel tile, so no SFU accumulation is needed;
//   tap-wise (+TAPWISE): the PEs are unloaded after every kernel position and
//     the SFU accumulates the nine results, exercising all seven stages.
module core_tb;
    parameter bw = 4;
    parameter psum_bw = 32;
    parameter len_kij = 9;
    parameter len_onij = 16;
    parameter col = 8;
    parameter row = 8;
    parameter len_ic = 8; // Tokens per kernel position: one per input channel.
    localparam len_tile = len_onij / row; // Pixel tiles of `row` output pixels.
    localparam TILE_WORDS = len_kij * len_ic;
    localparam WEIGHT_BASE = 1024;
    localparam RESULT_BASE = 512;

    reg clk = 0;
    reg reset = 1;
    wire [33:0] inst_q;
    reg [bw*row-1:0] D_xmem = 0;
    reg [bw*row-1:0] D_xmem_q = 0;
    reg CEN_xmem = 1, WEN_xmem = 1;
    reg [10:0] A_xmem = 0;
    reg CEN_xmem_q = 1, WEN_xmem_q = 1;
    reg [10:0] A_xmem_q = 0;
    reg CEN_pmem = 1, WEN_pmem = 1;
    reg [10:0] A_pmem = 0;
    reg CEN_pmem_q = 1, WEN_pmem_q = 1;
    reg [10:0] A_pmem_q = 0;
    reg ofifo_rd = 0, ofifo_rd_q = 0;
    reg ififo_wr = 0, ififo_rd = 0;
    reg ififo_wr_q = 0, ififo_rd_q = 0;
    reg l0_rd = 0, l0_wr = 0;
    reg l0_rd_q = 0, l0_wr_q = 0;
    reg execute = 0, load = 0;
    reg execute_q = 0, load_q = 0;
    reg acc = 0, acc_q = 0;

    // Explicit sidebands complete the template's unfinished SFU/writeback
    // sections and unload the array. The weight-stationary load bit [0] is
    // reserved by this core and always zero.
    reg acc_clear = 0, acc_clear_q = 0;
    reg sfu_relu = 0, sfu_relu_q = 0;
    reg [1:0] pmem_write_sel = 0, pmem_write_sel_q = 0;
    reg psum_shift = 0, psum_shift_q = 0;
    reg tapwise = 0;
    reg [psum_bw*col-1:0] answer;
    reg [psum_bw*col-1:0] readback;
    reg [psum_bw*col-1:0] expected_tap [0:len_kij*len_onij-1];
    reg [psum_bw*col-1:0] actual_raw [0:len_onij-1];
    reg [psum_bw*col-1:0] actual_relu [0:len_onij-1];
    reg [8*30:1] w_file_name;
    reg [8*256-1:0] header_token;
    reg [8*1024-1:0] vector_dir, output_dir, file_path, vcd_path;
    reg [8*128-1:0] case_name;
    reg [8*8-1:0] schedule_name;
    wire ofifo_valid;
    wire [col*psum_bw-1:0] sfp_out;
    wire [col*psum_bw-1:0] pmem_out;
    wire array_busy, l0_ready, l0_full, ififo_ready, ififo_full, core_error;
    integer x_file, x_scan_file, w_file, w_scan_file;
    integer acc_file, acc_scan_file, out_file, out_scan_file;
    integer kernel_file, relu_file, list_file, actual_file, scan_status;
    integer t, i, j, k, kij, tile;
    integer error = 0;
    integer case_count = 0;
    integer checked_lanes = 0;
    integer case_checks;
    integer cycles = 0;
    integer case_cycles;
    // Readback cycles are spent by this testbench on checking, not by the
    // schedule. The remaining counters observe the registered controls that
    // reach the core; verification never adds to them.
    integer check_cycles = 0;
    integer case_check_cycles;
    integer tokens = 0, shifts = 0;
    integer xmem_writes = 0, xmem_reads = 0, pmem_writes = 0;
    reg signed [psum_bw-1:0] scalar_output;

    // Exact bit assignments from the supplied course template.
    assign inst_q[33] = acc_q;
    assign inst_q[32] = CEN_pmem_q;
    assign inst_q[31] = WEN_pmem_q;
    assign inst_q[30:20] = A_pmem_q;
    assign inst_q[19] = CEN_xmem_q;
    assign inst_q[18] = WEN_xmem_q;
    assign inst_q[17:7] = A_xmem_q;
    assign inst_q[6] = ofifo_rd_q;
    assign inst_q[5] = ififo_wr_q;
    assign inst_q[4] = ififo_rd_q;
    assign inst_q[3] = l0_rd_q;
    assign inst_q[2] = l0_wr_q;
    assign inst_q[1] = execute_q;
    assign inst_q[0] = load_q;

    core #(.bw(bw), .psum_bw(psum_bw), .col(col), .row(row)) core_instance (
        .clk(clk), .inst(inst_q), .ofifo_valid(ofifo_valid),
        .D_xmem(D_xmem_q), .sfp_out(sfp_out), .reset(reset),
        .acc_clear(acc_clear_q), .sfu_relu(sfu_relu_q),
        .pmem_write_sel(pmem_write_sel_q), .psum_shift(psum_shift_q),
        .pmem_out(pmem_out),
        .array_busy(array_busy), .l0_ready(l0_ready), .l0_full(l0_full),
        .ififo_ready(ififo_ready), .ififo_full(ififo_full),
        .error(core_error)
    );

    // The course template manually advances both clock edges. A 10 ps settle
    // interval permits nonblocking updates before observing public outputs.
    task tick;
        begin
            #0.5 clk = 1'b0;
            #0.5 clk = 1'b1;
            #0.01;
            cycles = cycles + 1;
            if (!reset && core_error !== 1'b0) begin
                $display("FAIL: core control error case=%0s cycle=%0d inst=%h", case_name, cycles, inst_q);
                $finish_and_return(1);
            end
        end
    endtask

    task idle_controls;
        begin
            CEN_xmem = 1; WEN_xmem = 1;
            CEN_pmem = 1; WEN_pmem = 1;
            ofifo_rd = 0; ififo_wr = 0; ififo_rd = 0;
            l0_rd = 0; l0_wr = 0; execute = 0; load = 0; acc = 0;
            acc_clear = 0; sfu_relu = 0; pmem_write_sel = 0; psum_shift = 0;
        end
    endtask

    task reset_datapath;
        begin
            idle_controls;
            reset = 1;
            repeat (10) tick;
            reset = 0;
            repeat (2) tick;
        end
    endtask

    task require_scan;
        input integer result;
        begin
            if (result != 1) begin
                $display("FAIL: short or invalid vector file %0s case=%0s", file_path, case_name);
                $finish_and_return(1);
            end
        end
    endtask

    // Preserve the three %s header reads, using a string-sized register.
    task skip_headers;
        input integer handle;
        integer line;
        begin
            if (handle == 0) begin
                $display("FAIL: cannot open %0s", file_path);
                $finish_and_return(1);
            end
            for (line = 0; line < 3; line = line + 1) begin
                scan_status = $fscanf(handle, "%s", header_token);
                require_scan(scan_status);
            end
        end
    endtask

    task compare_vector;
        input [psum_bw*col-1:0] observed;
        input [psum_bw*col-1:0] expected;
        input [8*40-1:0] stage;
        input integer index;
        integer lane;
        reg signed [psum_bw-1:0] got, wanted;
        begin
            for (lane = 0; lane < col; lane = lane + 1) begin
                got = observed[lane*psum_bw +: psum_bw];
                wanted = expected[lane*psum_bw +: psum_bw];
                if (got !== wanted) begin
                    error = error + 1;
                    $display("FAIL: case=%0s stage=%0s index=%0d lane=%0d got=%0d expected=%0d", case_name, stage, index, lane, got, wanted);
                    $finish_and_return(1);
                end
                checked_lanes = checked_lanes + 1;
            end
        end
    endtask

    task read_pmem;
        input [10:0] address;
        begin
            idle_controls;
            A_pmem = address; CEN_pmem = 0; WEN_pmem = 1;
            tick; // Original *_q stage registers the request.
            CEN_pmem = 1;
            tick; // SRAM captures the registered address and Q settles.
            readback = pmem_out;
            tick;
            check_cycles = check_cycles + 3;
        end
    endtask

    // One word/cycle after startup: the buffer write trails the SRAM read by
    // one cycle. to_ififo selects the weight buffer, otherwise L0.
    task fill_buffer;
        input integer base;
        input integer count;
        input to_ififo;
        integer position;
        begin
            idle_controls;
            for (position = 0; position <= count; position = position + 1) begin
                CEN_xmem = (position == count);
                WEN_xmem = 1;
                if (position < count) A_xmem = base + position;
                l0_wr = (position > 0) && !to_ififo;
                ififo_wr = (position > 0) && to_ififo;
                tick;
            end
            l0_wr = 0; ififo_wr = 0;
            tick; // Capture the final SRAM word into the buffer.
            tick;
        end
    endtask

    task wait_array_idle;
        integer wait_cycles;
        begin
            idle_controls;
            tick; // Retire the last registered execute request.
            wait_cycles = 0;
            while (array_busy !== 1'b0) begin
                tick;
                wait_cycles = wait_cycles + 1;
                if (wait_cycles > 128) begin
                    $display("FAIL: array idle timeout case=%0s", case_name);
                    $finish_and_return(1);
                end
            end
            tick;
        end
    endtask

    // Stage 5. `row` shifts move the tile's partial sums into OFIFO, bottom
    // row first, so the first vector read belongs to the tile's last pixel.
    task unload_tile;
        input integer base;
        integer step;
        begin
            wait_array_idle;
            /////// Psum shifting to OFIFO ///////
            psum_shift = 1;
            for (step = 0; step < row; step = step + 1) tick;
            psum_shift = 0;
            tick; // The last registered shift stores the last vector.

            //////// OFIFO READ ////////
            // Reading after the unload is permitted: `row` vectors fit OFIFO.
            pmem_write_sel = 0;
            for (step = 0; step < row; step = step + 1) begin
                if (ofifo_valid !== 1'b1) begin
                    $display("FAIL: missing OFIFO vector base=%0d step=%0d", base, step);
                    $finish_and_return(1);
                end
                CEN_pmem = 0; WEN_pmem = 0;
                A_pmem = base + row - 1 - step;
                ofifo_rd = 1;
                tick;
            end
            CEN_pmem = 1; WEN_pmem = 1; ofifo_rd = 0;
            repeat (2) tick;
            if (ofifo_valid !== 1'b0) begin
                $display("FAIL: OFIFO not empty after unload base=%0d", base);
                $finish_and_return(1);
            end
        end
    endtask

    task run_case;
        begin
            case_checks = checked_lanes;
            case_cycles = cycles;
            case_check_cycles = check_cycles;
            tokens = 0; shifts = 0;
            xmem_writes = 0; xmem_reads = 0; pmem_writes = 0;
            reset_datapath; // The only reset of a case; SRAM contents persist.
            $display("STAGE 1: case=%0s activation/weight L1 loading", case_name);

            /////// Activation data writing to memory ///////
            for (tile = 0; tile < len_tile; tile = tile + 1) begin
                $sformat(file_path, "%0s/%0s/course/activation_tile%0d.txt", vector_dir, case_name, tile);
                x_file = $fopen(file_path, "r");
                skip_headers(x_file);
                A_xmem = tile*TILE_WORDS;
                for (t = 0; t < TILE_WORDS; t = t + 1) begin
                    x_scan_file = $fscanf(x_file, "%32b", D_xmem);
                    require_scan(x_scan_file);
                    WEN_xmem = 0; CEN_xmem = 0;
                    if (t > 0) A_xmem = A_xmem + 1;
                    tick;
                end
                WEN_xmem = 1; CEN_xmem = 1; A_xmem = 0;
                repeat (2) tick;
                $fclose(x_file);
            end

            /////// Kernel data writing to memory ///////
            // Weights move through the array instead of resting in it, so
            // every pixel tile reads them again. All nine kernel positions
            // therefore stay in the scratchpad.
            for (kij = 0; kij < len_kij; kij = kij + 1) begin
                case (kij)
                    0: w_file_name = "weight_itile0_otile0_kij0.txt";
                    1: w_file_name = "weight_itile0_otile0_kij1.txt";
                    2: w_file_name = "weight_itile0_otile0_kij2.txt";
                    3: w_file_name = "weight_itile0_otile0_kij3.txt";
                    4: w_file_name = "weight_itile0_otile0_kij4.txt";
                    5: w_file_name = "weight_itile0_otile0_kij5.txt";
                    6: w_file_name = "weight_itile0_otile0_kij6.txt";
                    7: w_file_name = "weight_itile0_otile0_kij7.txt";
                    8: w_file_name = "weight_itile0_otile0_kij8.txt";
                endcase
                $sformat(file_path, "%0s/%0s/course/%0s", vector_dir, case_name, w_file_name);
                w_file = $fopen(file_path, "r");
                skip_headers(w_file);
                A_xmem = WEIGHT_BASE + kij*len_ic;
                for (t = 0; t < len_ic; t = t + 1) begin
                    w_scan_file = $fscanf(w_file, "%32b", D_xmem);
                    require_scan(w_scan_file);
                    WEN_xmem = 0; CEN_xmem = 0;
                    if (t > 0) A_xmem = A_xmem + 1;
                    tick;
                end
                WEN_xmem = 1; CEN_xmem = 1; A_xmem = 0;
                repeat (2) tick;
                $fclose(w_file);
            end

            // The tap file follows PMEM address order (tap, then pixel) while
            // the hardware loop runs pixel tile first, so it is indexed.
            $sformat(file_path, "%0s/%0s/course/kernel_psum.txt", vector_dir, case_name);
            kernel_file = $fopen(file_path, "r");
            skip_headers(kernel_file);
            for (i = 0; i < len_kij*len_onij; i = i + 1) begin
                scan_status = $fscanf(kernel_file, "%256b", expected_tap[i]);
                require_scan(scan_status);
            end
            $fclose(kernel_file);
            $sformat(file_path, "%0s/%0s/course/out.txt", vector_dir, case_name);
            out_file = $fopen(file_path, "r");
            skip_headers(out_file);

            for (tile = 0; tile < len_tile; tile = tile + 1) begin
                for (kij = 0; kij < len_kij; kij = kij + 1) begin
                    /////// Kernel data writing to IFIFO ///////
                    fill_buffer(WEIGHT_BASE + kij*len_ic, len_ic, 1'b1);
                    /////// Activation data writing to L0 ///////
                    fill_buffer(tile*TILE_WORDS + kij*len_ic, len_ic, 1'b0);
                    if (l0_ready !== 1'b1 || ififo_ready !== 1'b1) begin
                        $display("FAIL: buffers not ready tile=%0d kij=%0d", tile, kij);
                        $finish_and_return(1);
                    end
                    /////// Execution ///////
                    execute = 1; l0_rd = 1; ififo_rd = 1;
                    for (t = 0; t < len_ic; t = t + 1) tick;
                    execute = 0; l0_rd = 0; ififo_rd = 0;

                    if (tapwise) begin
                        unload_tile(kij*len_onij + tile*row);
                        for (t = 0; t < row; t = t + 1) begin
                            read_pmem(kij*len_onij + tile*row + t);
                            compare_vector(readback, expected_tap[kij*len_onij + tile*row + t],
                                           "OFIFO -> PMEM", kij*len_onij + tile*row + t);
                        end
                        $display("STAGES 2-5: case=%0s tile=%0d kernel=%0d IFIFO/L0/execute/OFIFO verified", case_name, tile, kij);
                    end
                end // end of kij loop

                if (!tapwise) begin
                    // Nine kernel positions were accumulated by the PEs.
                    unload_tile(RESULT_BASE + tile*row);
                    for (t = 0; t < row; t = t + 1) begin
                        out_scan_file = $fscanf(out_file, "%256b", answer);
                        require_scan(out_scan_file);
                        read_pmem(RESULT_BASE + tile*row + t);
                        compare_vector(readback, answer, "OFIFO -> PMEM", tile*row + t);
                        actual_raw[tile*row + t] = readback;
                    end
                    $display("STAGES 2-5: case=%0s tile=%0d IFIFO/L0/execute for %0d kernels, OFIFO verified", case_name, tile, len_kij);
                end
            end // end of tile loop

            ////////// Accumulation /////////
            if (tapwise) begin
                // The source declared acc_file but omitted its fopen.
                $sformat(file_path, "%0s/%0s/course/acc_addr.txt", vector_dir, case_name);
                acc_file = $fopen(file_path, "r");
                skip_headers(acc_file);
                $display("STAGE 6: case=%0s SFU accumulation and PMEM writeback", case_name);
                for (i = 0; i < len_onij; i = i + 1) begin
                    // A datapath reset would also be legal here, but the
                    // sideband clears only what this stage needs cleared.
                    idle_controls;
                    acc_clear = 1;
                    tick;
                    acc_clear = 0;
                    for (j = 0; j < len_kij+1; j = j + 1) begin
                        if (j < len_kij) begin
                            CEN_pmem = 0; WEN_pmem = 1;
                            acc_scan_file = $fscanf(acc_file, "%11b", A_pmem);
                            require_scan(acc_scan_file);
                        end else begin
                            CEN_pmem = 1; WEN_pmem = 1;
                        end
                        acc = (j > 0);
                        tick;
                    end
                    acc = 0;
                    repeat (2) tick;
                    out_scan_file = $fscanf(out_file, "%256b", answer);
                    require_scan(out_scan_file);
                    compare_vector(sfp_out, answer, "SFU accumulation", i);
                    // Stage 6 explicitly requires accumulated-result writeback.
                    pmem_write_sel = 1;
                    A_pmem = RESULT_BASE+i; CEN_pmem = 0; WEN_pmem = 0;
                    tick;
                    CEN_pmem = 1; WEN_pmem = 1;
                    repeat (2) tick;
                    read_pmem(RESULT_BASE+i);
                    compare_vector(readback, answer, "accumulator -> PMEM", i);
                    actual_raw[i] = readback;
                end
                $fclose(acc_file);
            end else begin
                $display("STAGE 6: case=%0s accumulation completed inside the PEs; SFU accumulator not used", case_name);
            end
            $fclose(out_file);

            ////////// ReLU and writeback: complete required stage 7 /////////
            $sformat(file_path, "%0s/%0s/course/relu.txt", vector_dir, case_name);
            relu_file = $fopen(file_path, "r");
            skip_headers(relu_file);
            $display("STAGE 7: case=%0s SFU ReLU and PMEM writeback", case_name);
            for (i = 0; i < len_onij; i = i + 1) begin
                idle_controls;
                pmem_write_sel = 2;
                A_pmem = RESULT_BASE+i; CEN_pmem = 0; WEN_pmem = 1;
                tick;
                CEN_pmem = 1; sfu_relu = 1;
                tick; // SRAM read edge.
                sfu_relu = 0;
                tick; // SFU captures ReLU of that read data.
                CEN_pmem = 0; WEN_pmem = 0;
                tick;
                CEN_pmem = 1; WEN_pmem = 1;
                repeat (2) tick;
                scan_status = $fscanf(relu_file, "%256b", answer);
                require_scan(scan_status);
                read_pmem(RESULT_BASE+i);
                compare_vector(readback, answer, "ReLU -> PMEM", i);
                actual_relu[i] = readback;
            end
            $fclose(relu_file);

            // Capture actual SRAM readbacks in Part 1 NCHW scalar order.
            // Neither output file is copied from expected data or DUT internals.
            $sformat(file_path, "%0s/%0s_%0s_actual_raw.txt", output_dir, case_name, schedule_name);
            actual_file = $fopen(file_path, "w");
            if (actual_file == 0) begin
                $display("FAIL: cannot write %0s", file_path);
                $finish_and_return(1);
            end
            for (k = 0; k < col; k = k + 1)
                for (i = 0; i < len_onij; i = i + 1) begin
                    scalar_output = actual_raw[i][k*psum_bw +: psum_bw];
                    $fwrite(actual_file, "%0d\n", scalar_output);
                end
            $fclose(actual_file);
            $sformat(file_path, "%0s/%0s_%0s_actual_psum.txt", output_dir, case_name, schedule_name);
            actual_file = $fopen(file_path, "w");
            if (actual_file == 0) begin
                $display("FAIL: cannot write %0s", file_path);
                $finish_and_return(1);
            end
            for (k = 0; k < col; k = k + 1)
                for (i = 0; i < len_onij; i = i + 1) begin
                    scalar_output = actual_relu[i][k*psum_bw +: psum_bw];
                    $fwrite(actual_file, "%0d\n", scalar_output);
                end
            $fclose(actual_file);
            idle_controls;
            repeat (2) tick;
            $display("PASS: course case=%0s schedule=%0s checked_lanes=%0d mismatches=0 final_outputs=128 cycles=%0d check_cycles=%0d tokens=%0d shifts=%0d xmem_writes=%0d xmem_reads=%0d pmem_writes=%0d",
                     case_name, schedule_name, checked_lanes-case_checks,
                     cycles-case_cycles, check_cycles-case_check_cycles,
                     tokens, shifts, xmem_writes, xmem_reads, pmem_writes);
        end
    endtask

    initial begin
        if (bw != 4 || psum_bw != 32 || row != 8 || col != 8 || len_ic != 8) begin
            $display("FAIL: stored fixtures require W4A4 8x8 and 32-bit psums");
            $finish_and_return(1);
        end
        if (!$value$plusargs("VECTOR_DIR=%s", vector_dir)) vector_dir = "hardware/tb/vectors";
        if (!$value$plusargs("OUTPUT_DIR=%s", output_dir)) output_dir = "artifacts/sim/part2";
        if ($test$plusargs("TAPWISE")) begin
            tapwise = 1'b1;
            schedule_name = "tap_wise";
        end else begin
            schedule_name = "in_place";
        end
        if ($value$plusargs("VCD=%s", vcd_path)) begin
            $dumpfile(vcd_path);
            $dumpvars(0, core_tb);
        end
        $sformat(file_path, "%0s/cases.txt", vector_dir);
        list_file = $fopen(file_path, "r");
        if (list_file == 0) begin
            $display("FAIL: cannot open %0s", file_path);
            $finish_and_return(1);
        end
        while (!$feof(list_file)) begin
            scan_status = $fscanf(list_file, "%s", case_name);
            if (scan_status == 1) begin
                run_case;
                case_count = case_count + 1;
            end
        end
        $fclose(list_file);
        if (case_count == 0 || error != 0) begin
            $display("FAIL: no cases or mismatches detected");
            $finish_and_return(1);
        end
        $display("PASS: course core_tb schedule=%0s cases=%0d checked_lanes=%0d mismatches=%0d cycles=%0d check_cycles=%0d",
                 schedule_name, case_count, checked_lanes, error, cycles, check_cycles);
        $finish_and_return(0);
    end

    // Preserve the template's external instruction/data register stage.
    always @(posedge clk) begin
        D_xmem_q <= D_xmem;
        CEN_xmem_q <= CEN_xmem;
        WEN_xmem_q <= WEN_xmem;
        A_pmem_q <= A_pmem;
        CEN_pmem_q <= CEN_pmem;
        WEN_pmem_q <= WEN_pmem;
        A_xmem_q <= A_xmem;
        ofifo_rd_q <= ofifo_rd;
        acc_q <= acc;
        ififo_wr_q <= ififo_wr;
        ififo_rd_q <= ififo_rd;
        l0_rd_q <= l0_rd;
        l0_wr_q <= l0_wr;
        execute_q <= execute;
        load_q <= load;
        acc_clear_q <= acc_clear;
        sfu_relu_q <= sfu_relu;
        pmem_write_sel_q <= pmem_write_sel;
        psum_shift_q <= psum_shift;

        // Activity that reaches the core in this cycle. A malformed request
        // would raise core_error and end the run, so each one is accepted.
        if (!reset) begin
            if (execute_q) tokens = tokens + 1;
            if (psum_shift_q) shifts = shifts + 1;
            if (!CEN_xmem_q && !WEN_xmem_q) xmem_writes = xmem_writes + 1;
            if (!CEN_xmem_q && WEN_xmem_q) xmem_reads = xmem_reads + 1;
            if (!CEN_pmem_q && !WEN_pmem_q) pmem_writes = pmem_writes + 1;
        end
    end

    initial begin
        #2000000;
        $display("FAIL: course-template global watchdog timeout");
        $finish_and_return(1);
    end
endmodule
`default_nettype wire
