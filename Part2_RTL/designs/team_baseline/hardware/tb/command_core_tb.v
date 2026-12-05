`timescale 1ns/1ps
`include "core_commands.vh"

// Supplemental command-interface regression; the primary core_tb follows the course template.
//
// Adapted from the seven-stage controller flow of the course project/core_tb.v:
// (1) SRAM loading, (2) PE weight loading via L0, (3) activation loading via L0,
// (4) execution, (5) OFIFO -> psum SRAM, (6) SFU accumulation and writeback,
// (7) SFU ReLU and writeback. The command interface replaces the incomplete
// template's raw control bus; packed hexadecimal fixtures replace binary files.
//
// There is deliberately no hierarchical memory/register access. Every stimulus
// and every observed numerical result travels through the public core ports.
module command_core_tb;
    localparam integer PIXELS = 16;
    localparam integer TAPS = 9;
    localparam integer CHANNELS = 8;
    localparam integer TIMEOUT_CYCLES = 4000;
    localparam integer WEIGHT_BASE = 256;
    localparam integer RESULT_BASE = 256;

    reg clk;
    reg reset;
    reg cmd_valid;
    wire cmd_ready;
    reg [3:0] cmd_opcode;
    reg [10:0] cmd_addr;
    reg [31:0] cmd_data;
    reg [2:0] cmd_col;
    wire rsp_valid;
    wire [255:0] rsp_data;
    wire [3:0] rsp_error;

    reg [31:0] input_words [0:TAPS*PIXELS-1];
    reg [31:0] weight_words [0:TAPS*CHANNELS-1];
    reg [255:0] expected_tap [0:TAPS*PIXELS-1];
    reg [255:0] expected_raw [0:PIXELS-1];
    reg [255:0] expected_relu [0:PIXELS-1];
    reg [8*1024-1:0] vector_dir;
    reg [8*1024-1:0] file_path;
    reg [8*1024-1:0] vcd_path;
    reg [8*128-1:0] case_name;
    reg [255:0] response;
    integer list_file;
    integer scan_status;
    integer case_count;
    integer command_count;
    integer error_check_count;
    integer checked_lanes;
    integer i;
    integer tap;
    integer pixel;
    integer channel;

    command_core dut (
        .clk(clk), .reset(reset),
        .cmd_valid(cmd_valid), .cmd_ready(cmd_ready),
        .cmd_opcode(cmd_opcode), .cmd_addr(cmd_addr),
        .cmd_data(cmd_data), .cmd_col(cmd_col),
        .rsp_valid(rsp_valid), .rsp_data(rsp_data), .rsp_error(rsp_error)
    );

    always #5 clk = ~clk;

    // A watchdog also catches deadlocks before a task reaches its own timeout.
    initial begin
        #20000000;
        $display("FAIL: global simulation timeout");
        $finish_and_return(1);
    end

    task reset_core;
        begin
            @(negedge clk);
            cmd_valid = 1'b0;
            reset = 1'b1;
            repeat (4) @(negedge clk);
            reset = 1'b0;
            repeat (2) @(negedge clk);
        end
    endtask

    // Launch on a falling edge, accept at a rising edge, and sample responses
    // after nonblocking updates. Both immediate and delayed responses work.
    task command;
        input [3:0] opcode;
        input [10:0] address;
        input [31:0] data;
        input [2:0] column;
        input [3:0] expected_error;
        output [255:0] result;
        integer cycles;
        reg captured;
        reg [3:0] actual_error;
        begin
            @(negedge clk);
            cmd_opcode = opcode;
            cmd_addr = address;
            cmd_data = data;
            cmd_col = column;
            cmd_valid = 1'b1;
            cycles = 0;
            @(posedge clk);
            while (cmd_ready !== 1'b1) begin
                cycles = cycles + 1;
                if (cycles >= TIMEOUT_CYCLES) begin
                    $display("FAIL: command ready timeout opcode=%0d addr=%0d", opcode, address);
                    $finish_and_return(1);
                end
                @(posedge clk);
            end
            #1;
            captured = (rsp_valid === 1'b1);
            if (captured) begin
                result = rsp_data;
                actual_error = rsp_error;
            end
            @(negedge clk);
            cmd_valid = 1'b0;
            cycles = 0;
            while (!captured) begin
                @(posedge clk);
                #1;
                captured = (rsp_valid === 1'b1);
                if (captured) begin
                    result = rsp_data;
                    actual_error = rsp_error;
                end
                cycles = cycles + 1;
                if (cycles >= TIMEOUT_CYCLES) begin
                    $display("FAIL: command response timeout opcode=%0d addr=%0d", opcode, address);
                    $finish_and_return(1);
                end
            end
            if (actual_error !== expected_error) begin
                $display("FAIL: opcode=%0d addr=%0d error=%0d expected=%0d", opcode, address, actual_error, expected_error);
                $finish_and_return(1);
            end
            command_count = command_count + 1;
            if (expected_error != `ERR_OK)
                error_check_count = error_check_count + 1;
        end
    endtask

    task compare_vector;
        input [255:0] actual;
        input [255:0] expected;
        input [8*32-1:0] stage;
        input integer index;
        integer lane;
        reg signed [31:0] got;
        reg signed [31:0] wanted;
        begin
            for (lane = 0; lane < CHANNELS; lane = lane + 1) begin
                got = actual[32*lane +: 32];
                wanted = expected[32*lane +: 32];
                // Case inequality deliberately treats unknown data as failure.
                if (got !== wanted) begin
                    $display("FAIL: case=%0s stage=%0s index=%0d channel=%0d got=%0d expected=%0d", case_name, stage, index, lane, got, wanted);
                    $finish_and_return(1);
                end
                checked_lanes = checked_lanes + 1;
            end
        end
    endtask

    task require_file;
        input [8*1024-1:0] filename;
        integer handle;
        begin
            handle = $fopen(filename, "r");
            if (handle == 0) begin
                $display("FAIL: cannot read vector file %0s", filename);
                $finish_and_return(1);
            end
            $fclose(handle);
        end
    endtask

    task load_case;
        begin
            $sformat(file_path, "%0s/%0s/input.hex", vector_dir, case_name);
            require_file(file_path);
            $readmemh(file_path, input_words);
            $sformat(file_path, "%0s/%0s/weight.hex", vector_dir, case_name);
            require_file(file_path);
            $readmemh(file_path, weight_words);
            $sformat(file_path, "%0s/%0s/tap.hex", vector_dir, case_name);
            require_file(file_path);
            $readmemh(file_path, expected_tap);
            $sformat(file_path, "%0s/%0s/raw.hex", vector_dir, case_name);
            require_file(file_path);
            $readmemh(file_path, expected_raw);
            $sformat(file_path, "%0s/%0s/relu.hex", vector_dir, case_name);
            require_file(file_path);
            $readmemh(file_path, expected_relu);
        end
    endtask

    task run_convolution;
        begin
            reset_core;
            load_case;
            // Stage 1: testbench emulates DRAM by writing only public commands.
            for (i = 0; i < TAPS*PIXELS; i = i + 1)
                command(`CMD_XWRITE, i, input_words[i], 0, `ERR_OK, response);
            for (i = 0; i < TAPS*CHANNELS; i = i + 1)
                command(`CMD_XWRITE, WEIGHT_BASE+i, weight_words[i], 0, `ERR_OK, response);

            for (tap = 0; tap < TAPS; tap = tap + 1) begin
                // Stage 2: fill L0, then load all eight output-channel weights.
                for (channel = 0; channel < CHANNELS; channel = channel + 1)
                    command(`CMD_L0_PUSH, WEIGHT_BASE+tap*CHANNELS+channel, 0, 0, `ERR_OK, response);
                for (channel = 0; channel < CHANNELS; channel = channel + 1)
                    command(`CMD_LOAD_WEIGHT, 0, 0, channel, `ERR_OK, response);
                // Stage 3: preselected window inputs, channel packed, pad=1.
                for (pixel = 0; pixel < PIXELS; pixel = pixel + 1)
                    command(`CMD_L0_PUSH, tap*PIXELS+pixel, 0, 0, `ERR_OK, response);
                // Stage 4: issue an entire tile before draining output FIFOs.
                for (pixel = 0; pixel < PIXELS; pixel = pixel + 1)
                    command(`CMD_EXECUTE, 0, 0, 0, `ERR_OK, response);
                command(`CMD_FENCE, 0, 0, 0, `ERR_OK, response);
                // Stage 5: ordered aligned vectors move OFIFO -> psum SRAM.
                for (pixel = 0; pixel < PIXELS; pixel = pixel + 1) begin
                    command(`CMD_STORE_PSUM, tap*PIXELS+pixel, 0, 0, `ERR_OK, response);
                    command(`CMD_PREAD, tap*PIXELS+pixel, 0, 0, `ERR_OK, response);
                    compare_vector(response, expected_tap[tap*PIXELS+pixel], "tap", tap*PIXELS+pixel);
                end
            end
            // Stage 6: each output pixel sums all nine distinct kernel taps.
            for (pixel = 0; pixel < PIXELS; pixel = pixel + 1) begin
                command(`CMD_ACC_CLEAR, 0, 0, 0, `ERR_OK, response);
                for (tap = 0; tap < TAPS; tap = tap + 1)
                    command(`CMD_ACCUMULATE, tap*PIXELS+pixel, 0, 0, `ERR_OK, response);
                command(`CMD_STORE_ACC, RESULT_BASE+pixel, 0, 0, `ERR_OK, response);
                command(`CMD_PREAD, RESULT_BASE+pixel, 0, 0, `ERR_OK, response);
                compare_vector(response, expected_raw[pixel], "raw accumulation", pixel);
            end
            // Stage 7: ReLU reads/writes the same SRAM address; compare again.
            for (pixel = 0; pixel < PIXELS; pixel = pixel + 1) begin
                command(`CMD_RELU, RESULT_BASE+pixel, 0, 0, `ERR_OK, response);
                command(`CMD_PREAD, RESULT_BASE+pixel, 0, 0, `ERR_OK, response);
                compare_vector(response, expected_relu[pixel], "ReLU", pixel);
            end
            $display("PASS: convolution case=%0s, 1152 tap + 128 raw + 128 ReLU lanes", case_name);
        end
    endtask

    // These tests check that rejected commands preserve buffered data, both
    // FIFOs wrap/reuse correctly, and reset clears state without erasing SRAM.
    task run_protocol_checks;
        integer index;
        integer column;
        reg [31:0] activation;
        reg [255:0] wanted;
        begin
            case_name = "protocol";
            reset_core;
            command(4'hf, 0, 0, 0, `ERR_BAD_CMD, response);
            command(`CMD_EXECUTE, 0, 0, 0, `ERR_L0_EMPTY, response);
            command(`CMD_LOAD_WEIGHT, 0, 0, 0, `ERR_L0_EMPTY, response);
            command(`CMD_STORE_PSUM, 0, 0, 0, `ERR_OUTPUT_EMPTY, response);
            command(`CMD_FENCE, 0, 0, 0, `ERR_OK, response);

            // Every column uses eight weights of +1. Distinct activation
            // vectors make any FIFO loss/reordering observable at SRAM readback.
            command(`CMD_XWRITE, 0, 32'h11111111, 0, `ERR_OK, response);
            for (column = 0; column < CHANNELS; column = column + 1) begin
                command(`CMD_L0_PUSH, 0, 0, 0, `ERR_OK, response);
                command(`CMD_LOAD_WEIGHT, 0, 0, column, `ERR_OK, response);
            end
            for (index = 0; index < 64; index = index + 1) begin
                activation = (index % 16) | ((index / 16) << 4);
                command(`CMD_XWRITE, 100+index, activation, 0, `ERR_OK, response);
                command(`CMD_L0_PUSH, 100+index, 0, 0, `ERR_OK, response);
            end
            command(`CMD_L0_PUSH, 100, 0, 0, `ERR_L0_FULL, response);
            for (index = 0; index < 64; index = index + 1)
                command(`CMD_EXECUTE, 0, 0, 0, `ERR_OK, response);

            // At 64 outstanding outputs, another execute must be rejected even
            // though L0 contains a valid input. It must not consume that input.
            command(`CMD_XWRITE, 200, 32'hffffffff, 0, `ERR_OK, response);
            command(`CMD_L0_PUSH, 200, 0, 0, `ERR_OK, response);
            command(`CMD_EXECUTE, 0, 0, 0, `ERR_OUTPUT_FULL, response);
            command(`CMD_STORE_PSUM, 512, 0, 0, `ERR_OK, response);
            command(`CMD_PREAD, 512, 0, 0, `ERR_OK, response);
            compare_vector(response, 256'b0, "output capacity first", 0);
            command(`CMD_EXECUTE, 0, 0, 0, `ERR_OK, response);
            for (index = 1; index < 65; index = index + 1) begin
                command(`CMD_STORE_PSUM, 512+index, 0, 0, `ERR_OK, response);
                command(`CMD_PREAD, 512+index, 0, 0, `ERR_OK, response);
                for (column = 0; column < CHANNELS; column = column + 1)
                    wanted[32*column +: 32] = index == 64 ? 120 : (index % 16) + (index / 16);
                compare_vector(response, wanted, "FIFO order/reuse", index);
            end
            command(`CMD_STORE_PSUM, 0, 0, 0, `ERR_OUTPUT_EMPTY, response);
            command(`CMD_EXECUTE, 0, 0, 0, `ERR_L0_EMPTY, response);

            // Reset while one execution is outstanding and one input buffered.
            command(`CMD_L0_PUSH, 200, 0, 0, `ERR_OK, response);
            command(`CMD_EXECUTE, 0, 0, 0, `ERR_OK, response);
            command(`CMD_L0_PUSH, 200, 0, 0, `ERR_OK, response);
            reset_core;
            command(`CMD_EXECUTE, 0, 0, 0, `ERR_L0_EMPTY, response);
            command(`CMD_STORE_PSUM, 0, 0, 0, `ERR_OUTPUT_EMPTY, response);
            command(`CMD_PREAD, 576, 0, 0, `ERR_OK, response);
            for (column = 0; column < CHANNELS; column = column + 1)
                wanted[32*column +: 32] = 120;
            compare_vector(response, wanted, "SRAM survives reset", 576);
            command(`CMD_STORE_ACC, 600, 0, 0, `ERR_OK, response);
            command(`CMD_PREAD, 600, 0, 0, `ERR_OK, response);
            compare_vector(response, 256'b0, "accumulator reset", 600);
            // XMEM also survives reset; use it to reload +1 weights and inputs.
            for (column = 0; column < CHANNELS; column = column + 1) begin
                command(`CMD_L0_PUSH, 0, 0, 0, `ERR_OK, response);
                command(`CMD_LOAD_WEIGHT, 0, 0, column, `ERR_OK, response);
            end
            command(`CMD_L0_PUSH, 200, 0, 0, `ERR_OK, response);
            command(`CMD_EXECUTE, 0, 0, 0, `ERR_OK, response);
            command(`CMD_STORE_PSUM, 601, 0, 0, `ERR_OK, response);
            command(`CMD_PREAD, 601, 0, 0, `ERR_OK, response);
            compare_vector(response, wanted, "XMEM survives reset", 601);
            $display("PASS: protocol, FIFO capacity/order/reuse, reset and SRAM preservation");
        end
    endtask

    initial begin
        clk = 1'b0;
        reset = 1'b1;
        cmd_valid = 1'b0;
        cmd_opcode = 0;
        cmd_addr = 0;
        cmd_data = 0;
        cmd_col = 0;
        command_count = 0;
        error_check_count = 0;
        checked_lanes = 0;
        case_count = 0;
        if (!$value$plusargs("VECTOR_DIR=%s", vector_dir))
            vector_dir = "hardware/tb/vectors";
        if ($value$plusargs("VCD=%s", vcd_path)) begin
            $dumpfile(vcd_path);
            $dumpvars(0, command_core_tb);
        end
        run_protocol_checks;
        $sformat(file_path, "%0s/cases.txt", vector_dir);
        require_file(file_path);
        list_file = $fopen(file_path, "r");
        while (!$feof(list_file)) begin
            scan_status = $fscanf(list_file, "%s", case_name);
            if (scan_status == 1) begin
                run_convolution;
                case_count = case_count + 1;
            end
        end
        $fclose(list_file);
        if (case_count == 0) begin
            $display("FAIL: no convolution cases loaded");
            $finish_and_return(1);
        end
        $display("PASS: command_core_tb cases=%0d checked_lanes=%0d commands=%0d expected_errors=%0d", case_count, checked_lanes, command_count, error_check_count);
        $finish_and_return(0);
    end
endmodule
