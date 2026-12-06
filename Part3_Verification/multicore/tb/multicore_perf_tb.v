`timescale 1ns/1ps
`default_nettype none

// Fixed-workload, single-command-port benchmark for the existing scalable_core.
// Each logical tile computes all eight output channels using eight input lanes.
// The host repeats exactly the same per-tile work at every core count. Arrays
// may overlap, but no command is broadcast or issued through a private port.
//
// Timing includes allocation, input/weight loading, computation, necessary
// scratchpad traffic, final output readback, release and registered-reset drain.
// Initial reset, file I/O and golden comparison add no measured clock edges.
// array_busy counts include weight loading and pipeline drain: they are NOT
// useful-MAC/PE utilization. All busy samples are taken immediately before an
// active clock edge; execute/load/pop counts decode accepted public commands.
//
// Required plusargs: +VECTOR_DIR=<shared fixtures> +OUTPUT_DIR=<unique run dir>
// Inputs: input.hex, weight.hex, acc_addr.hex, raw.hex, relu.hex. Packing is the
// course-template format. Outputs: raw_readback.txt, relu_readback.txt and the
// MC_PERF_* integer records on stdout. No intermediate tap readback is issued.
module multicore_perf_tb #(
    parameter NUM_CORES = 1,
    parameter TILES = 4
);
    localparam TILE_ID_W = 8;
    localparam CORE_ID_W = (NUM_CORES < 2) ? 1 : $clog2(NUM_CORES);
    localparam BW = 4;
    localparam ROWS = 8;
    localparam COLS = 8;
    localparam PSUM_W = 32;
    localparam PMEM_WIDTH = PSUM_W * COLS;
    localparam WAVES = (TILES + NUM_CORES - 1) / NUM_CORES;
    localparam TAPS = 9;
    localparam PADDED_PIXELS = 36;
    localparam PIXELS = 16;
    localparam WEIGHT_BASE = 1024;
    localparam RESULT_BASE = 512;
    localparam PHASES = 9;
    localparam P_LIFECYCLE = 0;
    localparam P_INPUT = 1;
    localparam P_WEIGHT = 2;
    localparam P_WEIGHT_PREPARE = 3;
    localparam P_ACTIVATION_PREPARE = 4;
    localparam P_EXECUTE = 5;
    localparam P_PARTIAL_WRITEBACK = 6;
    localparam P_SFU = 7;
    localparam P_OUTPUT = 8;
    localparam [33:0] IDLE_INST =
        (34'd1 << 32) | (34'd1 << 31) |
        (34'd1 << 19) | (34'd1 << 18);
    localparam [33:0] LOAD_INST = IDLE_INST | (34'd1 << 3) | 34'd1;
    localparam [33:0] EXECUTE_INST =
        IDLE_INST | (34'd1 << 3) | (34'd1 << 1);

    reg clk = 1'b0;
    reg reset = 1'b1;
    always #5 clk = ~clk;

    reg tile_alloc_valid = 1'b0;
    wire tile_alloc_ready;
    reg [TILE_ID_W-1:0] tile_alloc_id = 0;
    wire [CORE_ID_W-1:0] tile_alloc_core;
    reg tile_release_valid = 1'b0;
    wire tile_release_ready;
    reg [TILE_ID_W-1:0] tile_release_id = 0;
    reg tile_cmd_valid = 1'b0;
    wire tile_cmd_ready;
    reg [TILE_ID_W-1:0] tile_cmd_id = 0;
    reg [33:0] tile_cmd_inst = IDLE_INST;
    reg [BW*ROWS-1:0] tile_cmd_d_xmem = 0;
    reg tile_cmd_acc_clear = 1'b0;
    reg tile_cmd_sfu_relu = 1'b0;
    reg [1:0] tile_cmd_pmem_write_sel = 0;
    wire [CORE_ID_W-1:0] tile_cmd_core;
    wire tile_status_valid;
    wire tile_status_ofifo_valid;
    wire [PMEM_WIDTH-1:0] tile_status_sfp_out;
    wire tile_status_array_busy;
    wire tile_status_l0_ready;
    wire tile_status_l0_full;
    wire tile_status_error;
    wire pmem_rsp_valid;
    wire [TILE_ID_W-1:0] pmem_rsp_tile_id;
    wire [PMEM_WIDTH-1:0] pmem_rsp_data;
    wire [NUM_CORES-1:0] allocated_mask;
    wire [NUM_CORES-1:0] array_busy_mask;
    wire [NUM_CORES-1:0] ofifo_valid_mask;
    wire [NUM_CORES-1:0] error_mask;

    reg measuring = 1'b0;
    integer phase = P_LIFECYCLE;
    integer cycles = 0;
    integer commands = 0;
    integer alloc_commands = 0;
    integer release_commands = 0;
    integer idle_cycles = 0;
    integer responses = 0;
    integer raw_lanes = 0;
    integer relu_lanes = 0;
    integer array_busy_core_cycles = 0;
    integer any_array_busy_cycles = 0;
    integer multi_array_busy_cycles = 0;
    integer all_array_busy_cycles = 0;
    integer allocated_core_cycles = 0;
    integer busy_idle_cycles = 0;
    integer execute_commands = 0;
    integer l0_push_commands = 0;
    integer weight_load_commands = 0;
    integer ofifo_pop_commands = 0;
    integer phase_cycles [0:PHASES-1];
    integer phase_commands [0:PHASES-1];
    integer phase_busy [0:PHASES-1];
    integer core_busy [0:NUM_CORES-1];
    integer core_allocated [0:NUM_CORES-1];
    integer core_execute [0:NUM_CORES-1];
    integer raw_file, relu_file;
    integer initial_index, wave;
    integer sum_cycles, sum_commands, sum_busy;
    reg [8*4096-1:0] vector_dir, output_dir, file_path;
    reg [BW*ROWS-1:0] activation [0:PADDED_PIXELS-1];
    reg [BW*ROWS-1:0] weights [0:TILES*TAPS*COLS-1];
    reg [10:0] acc_addresses [0:PIXELS*TAPS-1];
    reg [PMEM_WIDTH-1:0] raw_expected [0:TILES*PIXELS-1];
    reg [PMEM_WIDTH-1:0] relu_expected [0:TILES*PIXELS-1];

    scalable_core #(
        .bw(BW), .psum_bw(PSUM_W), .row(ROWS), .col(COLS),
        .FIFO_DEPTH(64), .NUM_CORES(NUM_CORES),
        .TILE_ID_W(TILE_ID_W), .CORE_ID_W(CORE_ID_W)
    ) dut (
        .clk(clk), .reset(reset),
        .tile_alloc_valid(tile_alloc_valid),
        .tile_alloc_ready(tile_alloc_ready),
        .tile_alloc_id(tile_alloc_id), .tile_alloc_core(tile_alloc_core),
        .tile_release_valid(tile_release_valid),
        .tile_release_ready(tile_release_ready),
        .tile_release_id(tile_release_id),
        .tile_cmd_valid(tile_cmd_valid), .tile_cmd_ready(tile_cmd_ready),
        .tile_cmd_id(tile_cmd_id), .tile_cmd_inst(tile_cmd_inst),
        .tile_cmd_d_xmem(tile_cmd_d_xmem),
        .tile_cmd_acc_clear(tile_cmd_acc_clear),
        .tile_cmd_sfu_relu(tile_cmd_sfu_relu),
        .tile_cmd_pmem_write_sel(tile_cmd_pmem_write_sel),
        .tile_cmd_core(tile_cmd_core),
        .tile_status_valid(tile_status_valid),
        .tile_status_ofifo_valid(tile_status_ofifo_valid),
        .tile_status_sfp_out(tile_status_sfp_out),
        .tile_status_array_busy(tile_status_array_busy),
        .tile_status_l0_ready(tile_status_l0_ready),
        .tile_status_l0_full(tile_status_l0_full),
        .tile_status_error(tile_status_error),
        .pmem_rsp_valid(pmem_rsp_valid),
        .pmem_rsp_tile_id(pmem_rsp_tile_id), .pmem_rsp_data(pmem_rsp_data),
        .allocated_mask(allocated_mask), .array_busy_mask(array_busy_mask),
        .ofifo_valid_mask(ofifo_valid_mask), .error_mask(error_mask)
    );

    function [33:0] xmem_write_inst;
        input [10:0] address;
        begin
            xmem_write_inst = IDLE_INST;
            xmem_write_inst[19:18] = 2'b00;
            xmem_write_inst[17:7] = address;
        end
    endfunction

    function [33:0] xmem_read_inst;
        input [10:0] address;
        begin
            xmem_read_inst = IDLE_INST;
            xmem_read_inst[19:18] = 2'b01;
            xmem_read_inst[17:7] = address;
        end
    endfunction

    function [33:0] pmem_inst;
        input [10:0] address;
        input read_access;
        input pop_ofifo;
        begin
            pmem_inst = IDLE_INST;
            pmem_inst[32:31] = {1'b0, read_access};
            pmem_inst[30:20] = address;
            pmem_inst[6] = pop_ofifo;
        end
    endfunction

    function [TILE_ID_W-1:0] tile_tag;
        input integer tile;
        begin
            tile_tag = tile + 1;
        end
    endfunction

    task check;
        input condition;
        input [8*120-1:0] message;
        begin
            if (condition !== 1'b1) begin
                $display("FAIL multicore_perf_tb: %0s cycle=%0d phase=%0d",
                         message, cycles, phase);
                $finish_and_return(1);
            end
        end
    endtask

    // All active edges are reached through this task. Sampling before the DUT's
    // nonblocking updates counts actual public-interface handshakes, even when
    // an allocation/release changes ready immediately after the edge.
    task wait_edge;
        reg cmd_fire, alloc_fire, release_fire, expected_read;
        reg [TILE_ID_W-1:0] expected_tag;
        integer core_index, busy_count;
        begin
            @(posedge clk);
            cmd_fire = tile_cmd_valid && tile_cmd_ready;
            alloc_fire = tile_alloc_valid && tile_alloc_ready;
            release_fire = tile_release_valid && tile_release_ready;
            expected_read = cmd_fire && tile_cmd_inst[32:31] == 2'b01;
            expected_tag = tile_cmd_id;
            if (measuring) begin
                check((cmd_fire + alloc_fire + release_fire) <= 1,
                      "benchmark must issue at most one host operation per edge");
                check((^array_busy_mask) !== 1'bx &&
                      (^allocated_mask) !== 1'bx, "unknown public status mask");
                cycles = cycles + 1;
                phase_cycles[phase] = phase_cycles[phase] + 1;
                if (cmd_fire) begin
                    commands = commands + 1;
                    phase_commands[phase] = phase_commands[phase] + 1;
                    if (tile_cmd_inst[3] && tile_cmd_inst[1] && !tile_cmd_inst[0]) begin
                        execute_commands = execute_commands + 1;
                        core_execute[tile_cmd_core] = core_execute[tile_cmd_core] + 1;
                    end
                    if (tile_cmd_inst[2])
                        l0_push_commands = l0_push_commands + 1;
                    if (tile_cmd_inst[3] && tile_cmd_inst[0] && !tile_cmd_inst[1])
                        weight_load_commands = weight_load_commands + 1;
                    if (tile_cmd_inst[6])
                        ofifo_pop_commands = ofifo_pop_commands + 1;
                end else if (alloc_fire)
                    alloc_commands = alloc_commands + 1;
                else if (release_fire)
                    release_commands = release_commands + 1;
                else
                    idle_cycles = idle_cycles + 1;
                busy_count = 0;
                for (core_index = 0; core_index < NUM_CORES; core_index = core_index + 1) begin
                    if (array_busy_mask[core_index]) begin
                        busy_count = busy_count + 1;
                        core_busy[core_index] = core_busy[core_index] + 1;
                    end
                    if (allocated_mask[core_index]) begin
                        allocated_core_cycles = allocated_core_cycles + 1;
                        core_allocated[core_index] = core_allocated[core_index] + 1;
                    end
                end
                array_busy_core_cycles = array_busy_core_cycles + busy_count;
                phase_busy[phase] = phase_busy[phase] + busy_count;
                if (busy_count > 0) begin
                    any_array_busy_cycles = any_array_busy_cycles + 1;
                    if (!cmd_fire && !alloc_fire && !release_fire)
                        busy_idle_cycles = busy_idle_cycles + 1;
                end
                if (busy_count > 1)
                    multi_array_busy_cycles = multi_array_busy_cycles + 1;
                if (busy_count == NUM_CORES)
                    all_array_busy_cycles = all_array_busy_cycles + 1;
            end
            #1;
            check(error_mask === {NUM_CORES{1'b0}}, "core raised a control error");
            check(pmem_rsp_valid === expected_read,
                  "PMEM response must occur exactly on an accepted read edge");
            if (expected_read) begin
                check(pmem_rsp_tile_id === expected_tag, "PMEM response tag mismatch");
                if (measuring)
                    responses = responses + 1;
            end
        end
    endtask

    task allocate_tile;
        input integer tile;
        input integer expected_core;
        begin
            @(negedge clk);
            tile_alloc_id = tile_tag(tile);
            tile_alloc_valid = 1'b1;
            #1;
            check(tile_alloc_ready === 1'b1, "allocation was not ready");
            check(tile_alloc_core == expected_core, "unexpected round-robin allocation");
            wait_edge;
            tile_alloc_valid = 1'b0;
        end
    endtask

    task release_tile;
        input integer tile;
        begin
            @(negedge clk);
            tile_release_id = tile_tag(tile);
            tile_release_valid = 1'b1;
            #1;
            check(tile_release_ready === 1'b1, "drained tile was not releasable");
            wait_edge;
            tile_release_valid = 1'b0;
        end
    endtask

    task send_command;
        input integer tile;
        input [33:0] instruction;
        input [BW*ROWS-1:0] data;
        input [1:0] write_select;
        input clear_accumulator;
        input apply_relu;
        begin
            @(negedge clk);
            tile_cmd_id = tile_tag(tile);
            tile_cmd_inst = instruction;
            tile_cmd_d_xmem = data;
            tile_cmd_pmem_write_sel = write_select;
            tile_cmd_acc_clear = clear_accumulator;
            tile_cmd_sfu_relu = apply_relu;
            tile_cmd_valid = 1'b1;
            #1;
            check(tile_cmd_ready === 1'b1 && tile_status_valid === 1'b1,
                  "resident tile command was not accepted");
            wait_edge;
            tile_cmd_valid = 1'b0;
            tile_cmd_inst = IDLE_INST;
            tile_cmd_d_xmem = 0;
            tile_cmd_pmem_write_sel = 0;
            tile_cmd_acc_clear = 0;
            tile_cmd_sfu_relu = 0;
        end
    endtask

    task enqueue_xmem;
        input integer tile;
        input [10:0] address;
        begin
            // A different core command or an idle edge between these two
            // operations clears this core's one-cycle SRAM read-valid flag.
            send_command(tile, xmem_read_inst(address), 0, 0, 0, 0);
            send_command(tile, IDLE_INST | (34'd1 << 2), 0, 0, 0, 0);
        end
    endtask

    task wait_for_arrays;
        integer timeout;
        begin
            timeout = 0;
            while (array_busy_mask !== 0 && timeout < 100) begin
                wait_edge;
                timeout = timeout + 1;
            end
            check(array_busy_mask === 0, "systolic arrays did not drain");
        end
    endtask

    task compare_readback;
        input integer tile;
        input integer pixel;
        input [PMEM_WIDTH-1:0] expected;
        input integer is_relu;
        integer lane;
        begin
            check(pmem_rsp_valid === 1'b1 && pmem_rsp_tile_id === tile_tag(tile),
                  "output is missing its expected tile tag");
            for (lane = 0; lane < COLS; lane = lane + 1) begin
                if ((^expected[lane*PSUM_W +: PSUM_W]) === 1'bx ||
                    pmem_rsp_data[lane*PSUM_W +: PSUM_W] !== expected[lane*PSUM_W +: PSUM_W]) begin
                    $display("FAIL multicore_perf_tb: relu=%0d tile=%0d pixel=%0d lane=%0d actual=%0d expected=%0d",
                             is_relu, tile, pixel, lane,
                             $signed(pmem_rsp_data[lane*PSUM_W +: PSUM_W]),
                             $signed(expected[lane*PSUM_W +: PSUM_W]));
                    $finish_and_return(1);
                end
            end
            if (is_relu) begin
                relu_lanes = relu_lanes + COLS;
                $fdisplay(relu_file, "%0d %0d %064h", pmem_rsp_tile_id, pixel, pmem_rsp_data);
            end else begin
                raw_lanes = raw_lanes + COLS;
                $fdisplay(raw_file, "%0d %0d %064h", pmem_rsp_tile_id, pixel, pmem_rsp_data);
            end
        end
    endtask

    task run_wave;
        input integer first_tile;
        integer tile, slot, tap, index, pixel, address;
        begin
            phase = P_LIFECYCLE;
            for (slot = 0; slot < NUM_CORES; slot = slot + 1)
                allocate_tile(first_tile + slot, slot);
            check(allocated_mask === {NUM_CORES{1'b1}}, "wave did not allocate every core");

            // Cold per-tile input loading is identical in all configurations.
            // There is no broadcast and no cross-wave scratchpad-cache credit.
            phase = P_INPUT;
            for (index = 0; index < PADDED_PIXELS; index = index + 1)
                for (slot = 0; slot < NUM_CORES; slot = slot + 1)
                    send_command(first_tile + slot, xmem_write_inst(index), activation[index], 0, 0, 0);

            for (tap = 0; tap < TAPS; tap = tap + 1) begin
                phase = P_WEIGHT;
                for (index = 0; index < COLS; index = index + 1)
                    for (slot = 0; slot < NUM_CORES; slot = slot + 1) begin
                        tile = first_tile + slot;
                        send_command(tile, xmem_write_inst(WEIGHT_BASE + index),
                                     weights[(tile*TAPS + tap)*COLS + index], 0, 0, 0);
                    end

                phase = P_WEIGHT_PREPARE;
                for (index = 0; index < COLS; index = index + 1)
                    for (slot = 0; slot < NUM_CORES; slot = slot + 1)
                        enqueue_xmem(first_tile + slot, WEIGHT_BASE + index);
                for (index = 0; index < COLS; index = index + 1)
                    for (slot = 0; slot < NUM_CORES; slot = slot + 1)
                        send_command(first_tile + slot, LOAD_INST, 0, 0, 0, 0);
                wait_for_arrays;

                phase = P_ACTIVATION_PREPARE;
                for (index = 0; index < PADDED_PIXELS; index = index + 1)
                    for (slot = 0; slot < NUM_CORES; slot = slot + 1)
                        enqueue_xmem(first_tile + slot, index);

                phase = P_EXECUTE;
                for (index = 0; index < PADDED_PIXELS; index = index + 1)
                    for (slot = 0; slot < NUM_CORES; slot = slot + 1)
                        send_command(first_tile + slot, EXECUTE_INST, 0, 0, 0, 0);
                wait_for_arrays;
                check(ofifo_valid_mask === {NUM_CORES{1'b1}}, "wave has missing OFIFO results");

                phase = P_PARTIAL_WRITEBACK;
                for (index = 0; index < PADDED_PIXELS; index = index + 1) begin
                    address = tap*PADDED_PIXELS + index;
                    for (slot = 0; slot < NUM_CORES; slot = slot + 1)
                        send_command(first_tile + slot, pmem_inst(address, 0, 1), 0, 0, 0, 0);
                end
                check(ofifo_valid_mask === 0, "wave has extra OFIFO results");
            end

            phase = P_SFU;
            for (pixel = 0; pixel < PIXELS; pixel = pixel + 1)
                for (slot = 0; slot < NUM_CORES; slot = slot + 1) begin
                    tile = first_tile + slot;
                    address = RESULT_BASE + pixel;
                    send_command(tile, IDLE_INST, 0, 0, 1, 0);
                    for (tap = 0; tap < TAPS; tap = tap + 1) begin
                        send_command(tile, pmem_inst(acc_addresses[pixel*TAPS + tap], 1, 0), 0, 0, 0, 0);
                        send_command(tile, IDLE_INST | (34'd1 << 33), 0, 0, 0, 0);
                    end
                    send_command(tile, pmem_inst(address, 0, 0), 0, 1, 0, 0);
                    // This read is required by the existing SFU's ReLU input.
                    // Comparing its raw value adds no transaction or edge.
                    send_command(tile, pmem_inst(address, 1, 0), 0, 0, 0, 0);
                    compare_readback(tile, pixel, raw_expected[tile*PIXELS + pixel], 0);
                    send_command(tile, IDLE_INST, 0, 0, 0, 1);
                    send_command(tile, pmem_inst(address, 0, 0), 0, 2, 0, 0);
                end

            phase = P_OUTPUT;
            for (pixel = 0; pixel < PIXELS; pixel = pixel + 1)
                for (slot = 0; slot < NUM_CORES; slot = slot + 1) begin
                    tile = first_tile + slot;
                    send_command(tile, pmem_inst(RESULT_BASE + pixel, 1, 0), 0, 0, 0, 0);
                    compare_readback(tile, pixel, relu_expected[tile*PIXELS + pixel], 1);
                end

            phase = P_LIFECYCLE;
            wait_edge; // Drain the last public PMEM response before release.
            for (slot = 0; slot < NUM_CORES; slot = slot + 1)
                release_tile(first_tile + slot);
            wait_edge; // Include the staged board RTL's registered core reset.
            check(allocated_mask === 0 && array_busy_mask === 0 && ofifo_valid_mask === 0,
                  "wave did not finish with all cores free and drained");
        end
    endtask

    task report_phase;
        input integer index;
        input [8*32-1:0] name;
        begin
            $display("MC_PERF_PHASE name=%0s cycles=%0d commands=%0d array_busy_core_cycles=%0d",
                     name, phase_cycles[index], phase_commands[index], phase_busy[index]);
        end
    endtask

    initial begin
        check(NUM_CORES == 1 || NUM_CORES == 2 || NUM_CORES == 4, "NUM_CORES must be 1, 2 or 4");
        check(TILES == 4 || TILES == 8, "TILES must be 4 or 8");
        check(TILES % NUM_CORES == 0, "benchmark requires complete waves");
        for (initial_index = 0; initial_index < PHASES; initial_index = initial_index + 1) begin
            phase_cycles[initial_index] = 0;
            phase_commands[initial_index] = 0;
            phase_busy[initial_index] = 0;
        end
        for (initial_index = 0; initial_index < NUM_CORES; initial_index = initial_index + 1) begin
            core_busy[initial_index] = 0;
            core_allocated[initial_index] = 0;
            core_execute[initial_index] = 0;
        end
        if (!$value$plusargs("VECTOR_DIR=%s", vector_dir) ||
            !$value$plusargs("OUTPUT_DIR=%s", output_dir)) begin
            $display("FAIL multicore_perf_tb: provide +VECTOR_DIR=<fixtures> +OUTPUT_DIR=<run directory>");
            $finish_and_return(1);
        end
        $sformat(file_path, "%0s/input.hex", vector_dir);
        $readmemh(file_path, activation);
        $sformat(file_path, "%0s/weight.hex", vector_dir);
        $readmemh(file_path, weights);
        $sformat(file_path, "%0s/acc_addr.hex", vector_dir);
        $readmemh(file_path, acc_addresses);
        $sformat(file_path, "%0s/raw.hex", vector_dir);
        $readmemh(file_path, raw_expected);
        $sformat(file_path, "%0s/relu.hex", vector_dir);
        $readmemh(file_path, relu_expected);
        for (initial_index = 0; initial_index < PADDED_PIXELS; initial_index = initial_index + 1)
            check((^activation[initial_index]) !== 1'bx, "input fixture contains missing/unknown data");
        for (initial_index = 0; initial_index < TILES*TAPS*COLS; initial_index = initial_index + 1)
            check((^weights[initial_index]) !== 1'bx, "weight fixture contains missing/unknown data");
        for (initial_index = 0; initial_index < PIXELS*TAPS; initial_index = initial_index + 1)
            check((^acc_addresses[initial_index]) !== 1'bx && acc_addresses[initial_index] < TAPS*PADDED_PIXELS,
                  "accumulation address fixture is invalid");
        for (initial_index = 0; initial_index < TILES*PIXELS; initial_index = initial_index + 1) begin
            check((^raw_expected[initial_index]) !== 1'bx, "raw fixture contains missing/unknown data");
            check((^relu_expected[initial_index]) !== 1'bx, "ReLU fixture contains missing/unknown data");
        end
        $sformat(file_path, "%0s/raw_readback.txt", output_dir);
        raw_file = $fopen(file_path, "w");
        $sformat(file_path, "%0s/relu_readback.txt", output_dir);
        relu_file = $fopen(file_path, "w");
        check(raw_file != 0 && relu_file != 0, "cannot open output readback files");

        repeat (3) wait_edge;
        @(negedge clk);
        reset = 1'b0;
        wait_edge;
        check(allocated_mask === 0, "reset did not free every core");
        measuring = 1'b1;
        for (wave = 0; wave < WAVES; wave = wave + 1)
            run_wave(wave*NUM_CORES);
        measuring = 1'b0;
        $fclose(raw_file);
        $fclose(relu_file);

        check(commands == TILES*2004, "accepted-command count disagrees with fixed workload");
        check(alloc_commands == TILES && release_commands == TILES, "tile lifecycle count mismatch");
        check(cycles == commands + alloc_commands + release_commands + idle_cycles,
              "cycle categories do not sum to total");
        check(execute_commands == TILES*TAPS*PADDED_PIXELS, "execute-vector count mismatch");
        check(l0_push_commands == TILES*TAPS*(COLS + PADDED_PIXELS), "L0-push count mismatch");
        check(weight_load_commands == TILES*TAPS*COLS, "weight-load count mismatch");
        check(ofifo_pop_commands == execute_commands, "OFIFO-pop count mismatch");
        check(responses == TILES*PIXELS*(TAPS + 2), "PMEM-response count mismatch");
        check(raw_lanes == TILES*PIXELS*COLS && relu_lanes == raw_lanes,
              "final output lane count mismatch");
        sum_cycles = 0;
        sum_commands = 0;
        sum_busy = 0;
        for (initial_index = 0; initial_index < PHASES; initial_index = initial_index + 1) begin
            sum_cycles = sum_cycles + phase_cycles[initial_index];
            sum_commands = sum_commands + phase_commands[initial_index];
            sum_busy = sum_busy + phase_busy[initial_index];
        end
        check(sum_cycles == cycles && sum_commands == commands && sum_busy == array_busy_core_cycles,
              "phase counters do not sum to total");

        $display("MC_PERF_RESULT cores=%0d tiles=%0d waves=%0d cycles=%0d commands=%0d responses=%0d raw_lanes=%0d relu_lanes=%0d array_busy_core_cycles=%0d any_array_busy_cycles=%0d multi_array_busy_cycles=%0d allocated_core_cycles=%0d execute_commands=%0d alloc_commands=%0d release_commands=%0d idle_cycles=%0d l0_push_commands=%0d weight_load_commands=%0d ofifo_pop_commands=%0d all_array_busy_cycles=%0d busy_idle_cycles=%0d",
                 NUM_CORES, TILES, WAVES, cycles, commands, responses, raw_lanes, relu_lanes,
                 array_busy_core_cycles, any_array_busy_cycles, multi_array_busy_cycles,
                 allocated_core_cycles, execute_commands, alloc_commands, release_commands,
                 idle_cycles, l0_push_commands, weight_load_commands, ofifo_pop_commands,
                 all_array_busy_cycles, busy_idle_cycles);
        for (initial_index = 0; initial_index < NUM_CORES; initial_index = initial_index + 1)
            $display("MC_PERF_CORE core=%0d busy_cycles=%0d allocated_cycles=%0d execute_commands=%0d",
                     initial_index, core_busy[initial_index], core_allocated[initial_index], core_execute[initial_index]);
        report_phase(P_LIFECYCLE, "lifecycle");
        report_phase(P_INPUT, "input_load");
        report_phase(P_WEIGHT, "weight_load");
        report_phase(P_WEIGHT_PREPARE, "weight_prepare");
        report_phase(P_ACTIVATION_PREPARE, "activation_prepare");
        report_phase(P_EXECUTE, "execute");
        report_phase(P_PARTIAL_WRITEBACK, "partial_writeback");
        report_phase(P_SFU, "sfu");
        report_phase(P_OUTPUT, "output_readback");
        $display("PASS multicore_perf_tb");
        $finish_and_return(0);
    end

    initial begin
        #2000000;
        $display("FAIL multicore_perf_tb: timeout");
        $finish_and_return(1);
    end
endmodule

`default_nettype wire
