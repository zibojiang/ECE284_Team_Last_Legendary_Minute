// Created by prof. Mingu Kang @VVIP Lab in UCSD ECE department
// Please do not spread this code without permission
`timescale 1ns/1ps
`default_nettype none

// Earlier task-based implementation retained as the "original" runnable variant.
// Its executable tokens match the previous user-facing core_tb_fa.v.
// The template-style alternative is core_tb_template.v; compile only one TB.
// Source provenance is documented in SOURCES.md.
// Retained: course signal names, exact 34-bit instruction packing, registered
// *_q controls, manual clock, 36-position padded tile, per-kernel reset/load/
// execute/OFIFO stages, binary file names and three header tokens, and the
// address-file-driven accumulation loop. Original reference stays unchanged.
// Extensions complete required SRAM accumulation/ReLU writebacks, expose
// public readback/status, and add strict checks, case iteration, and captures.
// psum_bw is 32 to match the project's existing export format.
module core_tb;
    parameter bw = 4; // 4-bit activation/weight elements.
    parameter psum_bw = 32; // Signed partial-sum width per output channel.
    parameter len_kij = 9; // Nine positions of the 3x3 kernel.
    parameter len_onij = 16; // Sixteen spatial output positions.
    parameter col = 8; // Output channels / array columns.
    parameter row = 8; // Input channels / array rows.
    parameter len_nij = 36; // Padded 6x6 input positions.
    localparam RESULT_BASE = 512; // Base PMEM word address for accumulated/final outputs.

    reg clk = 0; // Manually advanced simulation clock.
    reg reset = 1; // Active high; resets datapath state, not SRAM contents.
    wire [33:0] inst_q; // Packed registered controls sent to the DUT.
    reg [bw*row-1:0] D_xmem = 0; // Prepared write data: eight packed 4-bit lanes.
    reg [bw*row-1:0] D_xmem_q = 0; // Write data after the external register stage.
    reg CEN_xmem = 1, WEN_xmem = 1; // CEN=0 enables; WEN=0 writes, WEN=1 reads.
    reg [10:0] A_xmem = 0; // Word address 0..2047; input at 0..35, weights at 1024..1031.
    reg CEN_xmem_q = 1, WEN_xmem_q = 1; // Registered XMEM access controls.
    reg [10:0] A_xmem_q = 0; // Registered XMEM word address.
    reg CEN_pmem = 1, WEN_pmem = 1; // Active-low PMEM access/write controls.
    reg [10:0] A_pmem = 0; // Partial-sum address; final outputs at 512..527.
    reg CEN_pmem_q = 1, WEN_pmem_q = 1; // Registered PMEM access controls.
    reg [10:0] A_pmem_q = 0; // Registered PMEM word address.
    reg ofifo_rd = 0, ofifo_rd_q = 0; // Prepared/registered complete-vector pop.
    reg ififo_wr = 0, ififo_rd = 0; // Unused IFIFO controls, held at zero.
    reg ififo_wr_q = 0, ififo_rd_q = 0; // Reserved registered IFIFO controls, held at zero.
    reg l0_rd = 0, l0_wr = 0; // Prepared L0 pop/push requests.
    reg l0_rd_q = 0, l0_wr_q = 0; // Registered L0 pop/push requests.
    reg execute = 0, load = 0; // Compute or load weights; never both.
    reg execute_q = 0, load_q = 0; // Registered compute/load requests.
    reg acc = 0, acc_q = 0; // Prepared/registered SFU accumulation enable.

    // Explicit sidebands complete the template's unfinished SFU/writeback
    // sections. Original IFIFO bits [5:4] remain reserved and always zero.
    reg acc_clear = 0, acc_clear_q = 0; // Clear SFU accumulators; PMEM remains intact.
    reg sfu_relu = 0, sfu_relu_q = 0; // Capture ReLU of preceding PMEM read data.
    reg [1:0] pmem_write_sel = 0, pmem_write_sel_q = 0; // 0=OFIFO, 1=accumulator, 2=ReLU.
    reg [psum_bw*col-1:0] answer;
    reg [psum_bw*col-1:0] readback;
    reg [psum_bw*col-1:0] actual_raw [0:len_onij-1];
    reg [psum_bw*col-1:0] actual_relu [0:len_onij-1];
    reg [8*30:1] w_file_name;
    reg [8*256-1:0] header_token;
    reg [8*1024-1:0] vector_dir, output_dir, file_path, vcd_path;
    reg [8*128-1:0] case_name;
    wire ofifo_valid;
    wire [col*psum_bw-1:0] sfp_out;
    wire [col*psum_bw-1:0] pmem_out;
    wire array_busy, l0_ready, l0_full, core_error;
    integer x_file, x_scan_file, w_file, w_scan_file;
    integer acc_file, acc_scan_file, out_file, out_scan_file;
    integer kernel_file, relu_file, list_file, actual_file, scan_status;
    integer t, i, j, k, kij;
    integer error = 0;
    integer case_count = 0;
    integer checked_lanes = 0;
    integer case_checks;
    integer cycles = 0;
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
        end
    endtask

    // One word/cycle after startup: L0 write trails SRAM read by one cycle.
    task fill_l0;
        input integer base;
        input integer count;
        integer position;
        begin
            idle_controls;
            for (position = 0; position <= count; position = position + 1) begin
                CEN_xmem = (position == count);
                WEN_xmem = 1;
                if (position < count) A_xmem = base + position;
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

    task run_case;
        begin
            case_checks = checked_lanes;
            reset_datapath;
            $display("STAGE 1: case=%0s activation/weight L1 loading", case_name);
            $sformat(file_path, "%0s/%0s/course/activation_tile0.txt", vector_dir, case_name);
            x_file = $fopen(file_path, "r");
            skip_headers(x_file);

            /////// Activation data writing to memory ///////
            A_xmem = 0;
            for (t = 0; t < len_nij; t = t + 1) begin
                x_scan_file = $fscanf(x_file, "%32b", D_xmem);
                require_scan(x_scan_file);
                WEN_xmem = 0; CEN_xmem = 0;
                if (t > 0) A_xmem = A_xmem + 1;
                tick;
            end
            WEN_xmem = 1; CEN_xmem = 1; A_xmem = 0;
            repeat (2) tick;
            $fclose(x_file);
            $sformat(file_path, "%0s/%0s/course/kernel_psum.txt", vector_dir, case_name);
            kernel_file = $fopen(file_path, "r");
            skip_headers(kernel_file);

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
                reset_datapath; // Activation and prior psum SRAM contents persist.

                /////// Kernel data writing to memory ///////
                A_xmem = 11'b10000000000;
                for (t = 0; t < col; t = t + 1) begin
                    w_scan_file = $fscanf(w_file, "%32b", D_xmem);
                    require_scan(w_scan_file);
                    WEN_xmem = 0; CEN_xmem = 0;
                    if (t > 0) A_xmem = A_xmem + 1;
                    tick;
                end
                WEN_xmem = 1; CEN_xmem = 1; A_xmem = 0;
                repeat (2) tick;
                $fclose(w_file);

                /////// Kernel data writing to L0 ///////
                fill_l0(1024, col);
                /////// Kernel loading to PEs ///////
                load = 1; l0_rd = 1;
                for (t = 0; t < col; t = t + 1) tick;
                load = 0; l0_rd = 0;
                drain_array;
                ////// provide some intermission to clear up the kernel loading ///
                repeat (10) tick;
                /////// Activation data writing to L0 ///////
                fill_l0(0, len_nij);
                /////// Execution ///////
                execute = 1; l0_rd = 1;
                for (t = 0; t < len_nij; t = t + 1) tick;
                execute = 0; l0_rd = 0;
                drain_array;

                //////// OFIFO READ ////////
                // Course template permits draining after execution: 36 vectors
                // fit the depth-64 OFIFO without overlapping read and execute.
                pmem_write_sel = 0;
                for (t = 0; t < len_nij; t = t + 1) begin
                    if (ofifo_valid !== 1'b1) begin
                        $display("FAIL: missing OFIFO vector kij=%0d t=%0d", kij, t);
                        $finish_and_return(1);
                    end
                    CEN_pmem = 0; WEN_pmem = 0;
                    A_pmem = kij*len_nij + t;
                    ofifo_rd = 1;
                    tick;
                end
                CEN_pmem = 1; WEN_pmem = 1; ofifo_rd = 0;
                repeat (2) tick;
                for (t = 0; t < len_nij; t = t + 1) begin
                    scan_status = $fscanf(kernel_file, "%256b", answer);
                    require_scan(scan_status);
                    read_pmem(kij*len_nij + t);
                    compare_vector(readback, answer, "OFIFO -> PMEM", kij*len_nij+t);
                end
                $display("STAGES 2-5: case=%0s kernel=%0d weights/L0/execute/OFIFO verified", case_name, kij);
            end // end of kij loop
            $fclose(kernel_file);

            ////////// Accumulation /////////
            $sformat(file_path, "%0s/%0s/course/out.txt", vector_dir, case_name);
            out_file = $fopen(file_path, "r");
            skip_headers(out_file);
            // The source declared acc_file but omitted its fopen.
            $sformat(file_path, "%0s/%0s/course/acc_addr.txt", vector_dir, case_name);
            acc_file = $fopen(file_path, "r");
            skip_headers(acc_file);
            $display("STAGE 6: case=%0s SFU accumulation and PMEM writeback", case_name);
            for (i = 0; i < len_onij; i = i + 1) begin
                reset_datapath; // Original per-output reset clears SFU, not SRAM.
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
            $sformat(file_path, "%0s/%0s_actual_raw.txt", output_dir, case_name);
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
            $sformat(file_path, "%0s/%0s_actual_psum.txt", output_dir, case_name);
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
            $display("PASS: course case=%0s checked_lanes=%0d mismatches=0 final_outputs=128", case_name, checked_lanes-case_checks);
        end
    endtask

    initial begin
        if (bw != 4 || psum_bw != 32 || row != 8 || col != 8) begin
            $display("FAIL: stored fixtures require W4A4 8x8 and 32-bit psums");
            $finish_and_return(1);
        end
        if (!$value$plusargs("VECTOR_DIR=%s", vector_dir)) vector_dir = "hardware/tb/vectors";
        if (!$value$plusargs("OUTPUT_DIR=%s", output_dir)) output_dir = "artifacts/sim/part2";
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
        $display("PASS: course core_tb cases=%0d checked_lanes=%0d mismatches=%0d cycles=%0d", case_count, checked_lanes, error, cycles);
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
    end

    initial begin
        #2000000;
        $display("FAIL: course-template global watchdog timeout");
        $finish_and_return(1);
    end
endmodule
`default_nettype wire
