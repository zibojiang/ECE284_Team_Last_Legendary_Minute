// Created by prof. Mingu Kang @VVIP Lab in UCSD ECE department
// Please do not spread this code without permission
`timescale 1ns/1ps
`default_nettype none

// Differential video-frame processing on the weight-stationary core.
// Derived from the completed course testbench core_tb.v: same signal names,
// 34-bit instruction packing, registered *_q controls, and manual clock.
//
// Four 8-bit frames X0..X3 of shape [8,16,16] pass through the 3x3 layer W.
//   Differential (default): passes X0_high, X0_low, dX1, dX2, dX3.
//     Y0 = 16*(W x X0_high) + (W x X0_low), stored in the Y0 bank;
//     Yi = Y0 + (W x dXi) for i = 1..3.
//   Conventional (+CONVENTIONAL): passes Xi_high, Xi_low for every frame.
//     Yi = 16*(W x Xi_high) + (W x Xi_low).
//
// The kernel position is the OUTER loop: its weights are loaded into the PEs
// once and stay there while every pass of the method runs. Weights are never
// reloaded between passes. Because all passes of a kernel position finish
// before the next one starts, each pass keeps a running sum in psum SRAM and
// the SFU adds every new partial sum to it.
//
// XMEM  plane s (padded 18x18)       324*s + 18*py + px      s = 0..4
//       weights, kernel k            1976 + 8*k + column
// PMEM  working bank, region r       256*r + (16*y + x)
//         r=0 W x X_high   r=1 W x X_low   r=2..4 W x dX1..3   r=5..7 Y1..Y3
//       Y0 bank                      16*y + x
module differential_tb;
    parameter bw = 4;
    parameter psum_bw = 32;
    parameter len_kij = 9;
    parameter col = 8;
    parameter row = 8;
    parameter img = 16; // Feature-map height and width.
    localparam pad_img = img + 2;
    localparam len_nij = pad_img*pad_img; // 324 padded positions per plane.
    localparam len_onij = img*img;        // 256 output pixels.
    localparam CHUNK = 64;                // One L0/OFIFO burst: the FIFO depth.
    localparam len_chunk = len_onij/CHUNK;
    localparam len_frame = 4;
    localparam WEIGHT_BASE = 1976;
    localparam R_HIGH = 0;
    localparam R_LOW = 1;
    localparam R_DELTA = 2; // Regions 2..4.
    localparam R_Y = 5;     // Regions 5..7 hold Y1..Y3.
    localparam BANK_WORK = 1'b0;
    localparam BANK_Y0 = 1'b1;
    // Cycle buckets of the schedule; readback checks are counted separately.
    localparam B_LOAD = 0, B_ARRAY = 1, B_ACC = 2, B_COMBINE = 3, B_OTHER = 4;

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

    // Sidebands, registered with the instruction. The last four are the
    // differential-input extensions. IFIFO bits [5:4] stay reserved and zero.
    reg acc_clear = 0, acc_clear_q = 0;
    reg sfu_relu = 0, sfu_relu_q = 0;
    reg [1:0] pmem_write_sel = 0, pmem_write_sel_q = 0;
    reg act_signed = 0, act_signed_q = 0;
    reg sfu_ofifo = 0, sfu_ofifo_q = 0;
    reg sfu_shift = 0, sfu_shift_q = 0;
    reg pmem_bank = 0, pmem_bank_q = 0;

    reg conventional = 0;
    reg [psum_bw*col-1:0] answer;
    reg [psum_bw*col-1:0] readback;
    reg [psum_bw*col-1:0] actual_y [0:len_frame*len_onij-1];
    reg [8*40-1:0] file_name;
    reg [8*256-1:0] header_token;
    reg [8*1024-1:0] vector_dir, output_dir, file_path, vcd_path;
    reg [8*128-1:0] case_name;
    reg [8*128-1:0] only_case;
    reg run_all_cases = 1;
    reg [8*12-1:0] method_name;
    wire ofifo_valid;
    wire [col*psum_bw-1:0] sfp_out;
    wire [col*psum_bw-1:0] pmem_out;
    wire array_busy, l0_ready, l0_full, core_error;
    integer data_file, list_file, actual_file, scan_status;
    integer vcd_depth;
    integer t, i, k, kij, frame;
    integer error = 0;
    integer case_count = 0;
    integer checked_lanes = 0;
    integer case_checks;
    integer cycles = 0;
    integer check_cycles = 0;
    integer last_mark;
    integer stage_cycles [0:4];
    integer passes, kernel_loads;
    integer tokens = 0, load_tokens = 0;
    integer xmem_writes = 0, xmem_reads = 0, pmem_writes = 0, pmem_reads = 0;
    integer check_reads;
    integer total_cycles = 0, total_checks = 0;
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
        .pmem_write_sel(pmem_write_sel_q), .pmem_out(pmem_out),
        .act_signed(act_signed_q), .sfu_ofifo(sfu_ofifo_q),
        .sfu_shift(sfu_shift_q), .pmem_bank(pmem_bank_q),
        .array_busy(array_busy), .l0_ready(l0_ready), .l0_full(l0_full),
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
            acc_clear = 0; sfu_relu = 0; pmem_write_sel = 0;
            act_signed = 0; sfu_ofifo = 0; sfu_shift = 0; pmem_bank = BANK_WORK;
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

    // Charge the schedule cycles since the previous mark to one bucket.
    task mark;
        input integer bucket;
        begin
            stage_cycles[bucket] = stage_cycles[bucket] + (cycles - check_cycles) - last_mark;
            last_mark = cycles - check_cycles;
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

    // Open <vector_dir>/<case>/course/<file_name> and skip its three headers.
    task open_vector;
        integer line;
        begin
            $sformat(file_path, "%0s/%0s/course/%0s", vector_dir, case_name, file_name);
            data_file = $fopen(file_path, "r");
            if (data_file == 0) begin
                $display("FAIL: cannot open %0s", file_path);
                $finish_and_return(1);
            end
            for (line = 0; line < 3; line = line + 1) begin
                scan_status = $fscanf(data_file, "%s", header_token);
                require_scan(scan_status);
            end
        end
    endtask

    task compare_vector;
        input [psum_bw*col-1:0] observed;
        input [psum_bw*col-1:0] expected;
        input integer index;
        integer lane;
        reg signed [psum_bw-1:0] got, wanted;
        begin
            for (lane = 0; lane < col; lane = lane + 1) begin
                got = observed[lane*psum_bw +: psum_bw];
                wanted = expected[lane*psum_bw +: psum_bw];
                if (got !== wanted) begin
                    error = error + 1;
                    $display("FAIL: case=%0s method=%0s file=%0s pixel=%0d lane=%0d got=%0d expected=%0d",
                             case_name, method_name, file_name, index, lane, got, wanted);
                    $finish_and_return(1);
                end
                checked_lanes = checked_lanes + 1;
            end
        end
    endtask

    task read_pmem;
        input bank;
        input [10:0] address;
        begin
            idle_controls;
            pmem_bank = bank;
            A_pmem = address; CEN_pmem = 0; WEN_pmem = 1;
            tick; // Original *_q stage registers the request.
            CEN_pmem = 1;
            tick; // SRAM captures the registered address and Q settles.
            readback = pmem_out;
            tick;
            check_cycles = check_cycles + 3;
            check_reads = check_reads + 1;
        end
    endtask

    // Read `count` consecutive scratchpad words into XMEM from data_file.
    task write_xmem_words;
        input integer base;
        input integer count;
        integer word;
        begin
            A_xmem = base;
            for (word = 0; word < count; word = word + 1) begin
                scan_status = $fscanf(data_file, "%32b", D_xmem);
                require_scan(scan_status);
                WEN_xmem = 0; CEN_xmem = 0;
                if (word > 0) A_xmem = A_xmem + 1;
                tick;
            end
            WEN_xmem = 1; CEN_xmem = 1; A_xmem = 0;
            repeat (2) tick;
            $fclose(data_file);
        end
    endtask

    // file_name names the plane; plane selects its XMEM region.
    task write_plane;
        input integer plane;
        begin
            open_vector;
            write_xmem_words(plane*len_nij, len_nij);
        end
    endtask

    task write_weights;
        begin
            for (kij = 0; kij < len_kij; kij = kij + 1) begin
                $sformat(file_name, "weight_itile0_otile0_kij%0d.txt", kij);
                open_vector;
                write_xmem_words(WEIGHT_BASE + kij*col, col);
            end
        end
    endtask

    // One word/cycle after startup: L0 write trails SRAM read by one cycle.
    // The words are consecutive (weights) or follow one kernel position's
    // window over a chunk of output pixels (activations).
    task fill_l0;
        input integer base;
        input integer count;
        input windowed;
        input integer tap;
        input integer chunk;
        integer position;
        integer pixel;
        begin
            idle_controls;
            for (position = 0; position <= count; position = position + 1) begin
                CEN_xmem = (position == count);
                WEN_xmem = 1;
                if (position < count) begin
                    if (windowed) begin
                        // Output pixel (y,x) needs padded position
                        // (y+ky, x+kx) for kernel position 3*ky+kx.
                        pixel = chunk*CHUNK + position;
                        A_xmem = base + pad_img*(pixel/img + tap/3) + (pixel%img + tap%3);
                    end else begin
                        A_xmem = base + position;
                    end
                end
                l0_wr = (position > 0);
                tick;
            end
            l0_wr = 0;
            tick; // Capture the final SRAM word into L0.
            tick;
        end
    endtask

    task drain_array;
        integer wait_cycles;
        begin
            idle_controls;
            tick; // Retire the last registered load/execute request.
            wait_cycles = 0;
            while (array_busy !== 1'b0) begin
                tick;
                wait_cycles = wait_cycles + 1;
                if (wait_cycles > 128) begin
                    $display("FAIL: array drain timeout case=%0s", case_name);
                    $finish_and_return(1);
                end
            end
            tick;
        end
    endtask

    /////// Kernel loading to PEs: once per kernel position ///////
    task load_kernel;
        input integer tap;
        begin
            fill_l0(WEIGHT_BASE + tap*col, col, 1'b0, 0, 0);
            load = 1; l0_rd = 1;
            for (t = 0; t < col; t = t + 1) tick;
            load = 0; l0_rd = 0;
            drain_array;
            kernel_loads = kernel_loads + 1;
            mark(B_ARRAY);
        end
    endtask

    // First kernel position: the partial sums ARE the running sum.
    task store_chunk;
        input integer region;
        input integer chunk;
        integer n;
        begin
            pmem_write_sel = 0;
            for (n = 0; n < CHUNK; n = n + 1) begin
                if (ofifo_valid !== 1'b1) begin
                    $display("FAIL: missing OFIFO vector region=%0d n=%0d", region, n);
                    $finish_and_return(1);
                end
                CEN_pmem = 0; WEN_pmem = 0;
                A_pmem = region*len_onij + chunk*CHUNK + n;
                ofifo_rd = 1;
                tick;
            end
            CEN_pmem = 1; WEN_pmem = 1; ofifo_rd = 0;
            repeat (2) tick;
        end
    endtask

    // Later kernel positions: running sum <- running sum + new partial sum.
    // Four cycles per vector on the single-port psum SRAM:
    //   read the running sum and clear the accumulator;
    //   add the read data; add the OFIFO head and pop it; store the result.
    task accumulate_chunk;
        input integer region;
        input integer chunk;
        integer n;
        begin
            idle_controls;
            for (n = 0; n < CHUNK; n = n + 1) begin
                if (ofifo_valid !== 1'b1) begin
                    $display("FAIL: missing OFIFO vector region=%0d n=%0d", region, n);
                    $finish_and_return(1);
                end
                A_pmem = region*len_onij + chunk*CHUNK + n;
                CEN_pmem = 0; WEN_pmem = 1; acc_clear = 1;
                tick;
                CEN_pmem = 1; acc_clear = 0; acc = 1; sfu_ofifo = 0;
                tick;
                sfu_ofifo = 1; ofifo_rd = 1;
                tick;
                acc = 0; sfu_ofifo = 0; ofifo_rd = 0;
                pmem_write_sel = 1; CEN_pmem = 0; WEN_pmem = 0;
                tick;
                CEN_pmem = 1; WEN_pmem = 1;
            end
            repeat (2) tick; // The last registered store completes.
        end
    endtask

    // One pass of one kernel position: every output pixel of one 4-bit plane.
    // signed_mode is the activation type of the plane's tokens.
    task run_pass;
        input integer tap;
        input integer plane;
        input integer region;
        input signed_mode;
        integer chunk;
        begin
            for (chunk = 0; chunk < len_chunk; chunk = chunk + 1) begin
                /////// Activation data writing to L0 ///////
                fill_l0(plane*len_nij, CHUNK, 1'b1, tap, chunk);
                /////// Execution ///////
                execute = 1; l0_rd = 1; act_signed = signed_mode;
                for (t = 0; t < CHUNK; t = t + 1) tick;
                execute = 0; l0_rd = 0; act_signed = 0;
                drain_array;
                mark(B_ARRAY);
                //////// OFIFO READ and kernel accumulation ////////
                if (tap == 0)
                    store_chunk(region, chunk);
                else
                    accumulate_chunk(region, chunk);
                mark(B_ACC);
            end
        end
    endtask

    // SFU shift-and-add of the nibble passes: 16*(W x X_high) + (W x X_low).
    task shift_and_add;
        input bank;
        input integer base;
        integer pixel;
        begin
            idle_controls;
            for (pixel = 0; pixel < len_onij; pixel = pixel + 1) begin
                pmem_bank = BANK_WORK;
                A_pmem = R_HIGH*len_onij + pixel; CEN_pmem = 0; WEN_pmem = 1;
                acc_clear = 1;
                tick;
                A_pmem = R_LOW*len_onij + pixel;
                acc_clear = 0; acc = 1; sfu_shift = 1; // Add 16 * high.
                tick;
                CEN_pmem = 1; sfu_shift = 0;           // Add low.
                tick;
                acc = 0;
                pmem_write_sel = 1; pmem_bank = bank;
                A_pmem = base + pixel; CEN_pmem = 0; WEN_pmem = 0;
                tick;
                CEN_pmem = 1; WEN_pmem = 1;
            end
            repeat (2) tick;
            mark(B_COMBINE);
        end
    endtask

    // SFU reconstruction: Yi = Y0 + (W x dXi), Y0 read from its own bank.
    task reconstruct;
        input integer delta_region;
        input integer dest_region;
        integer pixel;
        begin
            idle_controls;
            for (pixel = 0; pixel < len_onij; pixel = pixel + 1) begin
                pmem_bank = BANK_Y0;
                A_pmem = pixel; CEN_pmem = 0; WEN_pmem = 1;
                acc_clear = 1;
                tick;
                pmem_bank = BANK_WORK;
                A_pmem = delta_region*len_onij + pixel;
                acc_clear = 0; acc = 1;                // Add Y0.
                tick;
                CEN_pmem = 1;                          // Add W x dXi.
                tick;
                acc = 0;
                pmem_write_sel = 1;
                A_pmem = dest_region*len_onij + pixel; CEN_pmem = 0; WEN_pmem = 0;
                tick;
                CEN_pmem = 1; WEN_pmem = 1;
            end
            repeat (2) tick;
            mark(B_COMBINE);
        end
    endtask

    // Read a 256-word region back through the public port and compare it
    // with the expected file named by file_name. capture >= 0 keeps it as
    // the actual output of that frame.
    task check_region;
        input bank;
        input integer base;
        input integer capture;
        integer pixel;
        begin
            open_vector;
            for (pixel = 0; pixel < len_onij; pixel = pixel + 1) begin
                scan_status = $fscanf(data_file, "%256b", answer);
                require_scan(scan_status);
                read_pmem(bank, base + pixel);
                compare_vector(readback, answer, pixel);
                if (capture >= 0)
                    actual_y[capture*len_onij + pixel] = readback;
            end
            $fclose(data_file);
        end
    endtask

    task run_differential;
        begin
            $display("STAGE A: case=%0s L1 loading of weights, X0 nibbles, and three deltas", case_name);
            write_weights;
            file_name = "x0_high.txt"; write_plane(0);
            file_name = "x0_low.txt";  write_plane(1);
            for (i = 1; i < len_frame; i = i + 1) begin
                $sformat(file_name, "delta%0d.txt", i);
                write_plane(1 + i);
            end
            mark(B_LOAD);

            $display("STAGE B: case=%0s five passes per kernel position, weights kept in the PEs", case_name);
            for (kij = 0; kij < len_kij; kij = kij + 1) begin
                load_kernel(kij);
                run_pass(kij, 0, R_HIGH, 1'b0);
                run_pass(kij, 1, R_LOW, 1'b0);
                for (i = 1; i < len_frame; i = i + 1)
                    run_pass(kij, 1 + i, R_DELTA + i - 1, 1'b1);
            end
            passes = 2 + (len_frame - 1);
            file_name = "h0.txt"; check_region(BANK_WORK, R_HIGH*len_onij, -1);
            file_name = "l0.txt"; check_region(BANK_WORK, R_LOW*len_onij, -1);
            for (i = 1; i < len_frame; i = i + 1) begin
                $sformat(file_name, "d%0d.txt", i);
                check_region(BANK_WORK, (R_DELTA + i - 1)*len_onij, -1);
            end

            $display("STAGE C: case=%0s SFU shift-and-add, Y0 stored in its bank", case_name);
            shift_and_add(BANK_Y0, 0);
            file_name = "y0.txt"; check_region(BANK_Y0, 0, 0);
            // Y0 shares its addresses with W x X0_high in the working bank;
            // a store to one bank must not reach the other.
            file_name = "h0.txt"; check_region(BANK_WORK, R_HIGH*len_onij, -1);

            $display("STAGE D: case=%0s SFU reconstruction Yi = Y0 + W x dXi", case_name);
            for (i = 1; i < len_frame; i = i + 1) begin
                reconstruct(R_DELTA + i - 1, R_Y + i - 1);
                $sformat(file_name, "y%0d_reconstructed.txt", i);
                check_region(BANK_WORK, (R_Y + i - 1)*len_onij, i);
            end
            // Y0 must survive the three reconstructions that read it.
            file_name = "y0.txt"; check_region(BANK_Y0, 0, -1);
        end
    endtask

    task run_conventional;
        begin
            $display("STAGE A: case=%0s L1 loading of weights", case_name);
            write_weights;
            mark(B_LOAD);
            for (frame = 0; frame < len_frame; frame = frame + 1) begin
                $display("FRAME %0d: case=%0s two nibble passes per kernel position", frame, case_name);
                $sformat(file_name, "x%0d_high.txt", frame); write_plane(0);
                $sformat(file_name, "x%0d_low.txt", frame);  write_plane(1);
                mark(B_LOAD);
                for (kij = 0; kij < len_kij; kij = kij + 1) begin
                    load_kernel(kij);
                    run_pass(kij, 0, R_HIGH, 1'b0);
                    run_pass(kij, 1, R_LOW, 1'b0);
                end
                $sformat(file_name, "h%0d.txt", frame);
                check_region(BANK_WORK, R_HIGH*len_onij, -1);
                $sformat(file_name, "l%0d.txt", frame);
                check_region(BANK_WORK, R_LOW*len_onij, -1);
                $sformat(file_name, "y%0d_reference.txt", frame);
                if (frame == 0) begin
                    shift_and_add(BANK_Y0, 0);
                    check_region(BANK_Y0, 0, 0);
                end else begin
                    shift_and_add(BANK_WORK, (R_Y + frame - 1)*len_onij);
                    check_region(BANK_WORK, (R_Y + frame - 1)*len_onij, frame);
                end
            end
            passes = 2*len_frame;
            // Frames 1..3 reused the working-bank addresses that Y0 occupies
            // in its own bank; Y0 must have survived them.
            file_name = "y0_reference.txt"; check_region(BANK_Y0, 0, -1);
        end
    endtask

    task run_case;
        begin
            case_checks = checked_lanes;
            total_cycles = total_cycles + cycles;
            total_checks = total_checks + check_cycles;
            cycles = 0; check_cycles = 0; last_mark = 0; check_reads = 0;
            for (k = 0; k <= B_OTHER; k = k + 1) stage_cycles[k] = 0;
            passes = 0; kernel_loads = 0; tokens = 0; load_tokens = 0;
            xmem_writes = 0; xmem_reads = 0; pmem_writes = 0; pmem_reads = 0;
            reset_datapath; // The only reset of a case; SRAM contents persist.
            mark(B_OTHER);
            if (conventional)
                run_conventional;
            else
                run_differential;

            // Capture actual SRAM readbacks as channel-first decimal text.
            // No output file is copied from expected data or DUT internals.
            for (frame = 0; frame < len_frame; frame = frame + 1) begin
                $sformat(file_path, "%0s/%0s_%0s_y%0d_actual.txt", output_dir, case_name, method_name, frame);
                actual_file = $fopen(file_path, "w");
                if (actual_file == 0) begin
                    $display("FAIL: cannot write %0s", file_path);
                    $finish_and_return(1);
                end
                for (k = 0; k < col; k = k + 1)
                    for (i = 0; i < len_onij; i = i + 1) begin
                        scalar_output = actual_y[frame*len_onij + i][k*psum_bw +: psum_bw];
                        $fwrite(actual_file, "%0d\n", scalar_output);
                    end
                $fclose(actual_file);
            end
            idle_controls;
            repeat (2) tick;
            mark(B_OTHER);
            $display("PASS: differential case=%0s method=%0s passes=%0d kernel_loads=%0d tokens=%0d load_tokens=%0d cycles=%0d check_cycles=%0d load_cycles=%0d array_cycles=%0d accumulate_cycles=%0d combine_cycles=%0d other_cycles=%0d xmem_writes=%0d xmem_reads=%0d pmem_writes=%0d pmem_reads=%0d checked_lanes=%0d mismatches=0",
                     case_name, method_name, passes, kernel_loads, tokens, load_tokens,
                     cycles, check_cycles, stage_cycles[B_LOAD], stage_cycles[B_ARRAY],
                     stage_cycles[B_ACC], stage_cycles[B_COMBINE], stage_cycles[B_OTHER],
                     xmem_writes, xmem_reads, pmem_writes, pmem_reads - check_reads,
                     checked_lanes - case_checks);
        end
    endtask

    initial begin
        if (bw != 4 || psum_bw != 32 || row != 8 || col != 8 || img != 16) begin
            $display("FAIL: fixtures require W4 8x8, 32-bit psums, and 16x16 frames");
            $finish_and_return(1);
        end
        if (!$value$plusargs("VECTOR_DIR=%s", vector_dir)) vector_dir = "artifacts/sim/differential/vectors";
        if (!$value$plusargs("OUTPUT_DIR=%s", output_dir)) output_dir = "artifacts/sim/differential";
        if ($test$plusargs("CONVENTIONAL")) begin
            conventional = 1'b1;
            method_name = "conventional";
        end else begin
            method_name = "differential";
        end
        // +CASE=<name> restricts the run to one case, e.g. for a waveform.
        if ($value$plusargs("CASE=%s", only_case)) run_all_cases = 1'b0;
        // A full-depth dump of one case exceeds 300 MB. +VCD_DEPTH=<n> keeps
        // n hierarchy levels: 2 ends at the core ports, 3 at the corelet's
        // internal signals; 0 (default) dumps everything.
        if ($value$plusargs("VCD=%s", vcd_path)) begin
            if (!$value$plusargs("VCD_DEPTH=%d", vcd_depth)) vcd_depth = 0;
            $dumpfile(vcd_path);
            $dumpvars(vcd_depth, differential_tb);
        end
        $sformat(file_path, "%0s/cases.txt", vector_dir);
        list_file = $fopen(file_path, "r");
        if (list_file == 0) begin
            $display("FAIL: cannot open %0s", file_path);
            $finish_and_return(1);
        end
        while (!$feof(list_file)) begin
            scan_status = $fscanf(list_file, "%s", case_name);
            if (scan_status == 1 && (run_all_cases || case_name == only_case)) begin
                run_case;
                case_count = case_count + 1;
            end
        end
        $fclose(list_file);
        if (case_count == 0 || error != 0) begin
            $display("FAIL: no cases or mismatches detected");
            $finish_and_return(1);
        end
        $display("PASS: differential_tb method=%0s cases=%0d checked_lanes=%0d mismatches=%0d cycles=%0d check_cycles=%0d",
                 method_name, case_count, checked_lanes, error,
                 total_cycles + cycles, total_checks + check_cycles);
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
        act_signed_q <= act_signed;
        sfu_ofifo_q <= sfu_ofifo;
        sfu_shift_q <= sfu_shift;
        pmem_bank_q <= pmem_bank;

        // Activity that reaches the core in this cycle. A malformed request
        // would raise core_error and end the run, so each one is accepted.
        if (!reset) begin
            if (execute_q) tokens = tokens + 1;
            if (load_q) load_tokens = load_tokens + 1;
            if (!CEN_xmem_q && !WEN_xmem_q) xmem_writes = xmem_writes + 1;
            if (!CEN_xmem_q && WEN_xmem_q) xmem_reads = xmem_reads + 1;
            if (!CEN_pmem_q && !WEN_pmem_q) pmem_writes = pmem_writes + 1;
            if (!CEN_pmem_q && WEN_pmem_q) pmem_reads = pmem_reads + 1;
        end
    end

    initial begin
        #4000000;
        $display("FAIL: differential_tb global watchdog timeout");
        $finish_and_return(1);
    end
endmodule
`default_nettype wire
