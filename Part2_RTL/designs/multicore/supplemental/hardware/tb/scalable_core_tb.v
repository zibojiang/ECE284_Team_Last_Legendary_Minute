`timescale 1ns/1ps
`default_nettype none

// Public-interface verification for the scalable wrapper.  Runs the seven
// core_tb_template stages for a 3x3 convolution with two or three output-channel tiles.
module scalable_core_tb #(parameter TILES = 3);
    localparam NUM_CORES = 2;
    localparam TILE_ID_W = 8;
    localparam CORE_ID_W = 1;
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

    integer checks = 0;
    integer commands = 0;
    integer cycles = 0;
    integer partial_lanes = 0;
    integer raw_lanes = 0;
    integer relu_lanes = 0;
    integer responses = 0;
    integer overlap_taps = 0;
    integer raw_file, relu_file;
    reg [8*4096-1:0] vector_dir, file_path;
    reg [BW*ROWS-1:0] activation [0:PADDED_PIXELS-1];
    reg [BW*ROWS-1:0] weights [0:TILES*TAPS*COLS-1];
    reg [PMEM_WIDTH-1:0] partials [0:TILES*TAPS*PADDED_PIXELS-1];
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
        .pmem_rsp_tile_id(pmem_rsp_tile_id),
        .pmem_rsp_data(pmem_rsp_data),
        .allocated_mask(allocated_mask),
        .array_busy_mask(array_busy_mask),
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
            tile_tag = 8'h21 * (tile + 1);
        end
    endfunction

    task check;
        input condition;
        input [8*100-1:0] message;
        begin
            checks = checks + 1;
            if (condition !== 1'b1) begin
                $display("FAIL: %0s cycle=%0d", message, cycles);
                $finish_and_return(1);
            end
        end
    endtask

    task wait_edge;
        begin
            @(posedge clk);
            #1;
            cycles = cycles + 1;
            check(error_mask === {NUM_CORES{1'b0}},
                  "no core may raise a control error");
            check(pmem_rsp_valid ===
                  (tile_cmd_valid && tile_cmd_ready &&
                   tile_cmd_inst[32:31] == 2'b01),
                  "PMEM response must occur exactly on a read edge");
            if (pmem_rsp_valid) begin
                check(pmem_rsp_tile_id === tile_cmd_id, "PMEM response tag mismatch");
                responses = responses + 1;
            end
        end
    endtask

    task allocate_tile;
        input [TILE_ID_W-1:0] tile;
        input [CORE_ID_W-1:0] expected_core;
        begin
            @(negedge clk);
            tile_alloc_id = tile;
            tile_alloc_valid = 1'b1;
            #1;
            check(tile_alloc_ready === 1'b1, "allocation must be ready");
            check(tile_alloc_core === expected_core,
                  "round-robin allocation selected wrong core");
            wait_edge;
            tile_alloc_valid = 1'b0;
        end
    endtask

    task reject_allocation;
        input [TILE_ID_W-1:0] tile;
        begin
            @(negedge clk);
            tile_alloc_id = tile;
            tile_alloc_valid = 1'b1;
            #1;
            check(tile_alloc_ready === 1'b0,
                  "duplicate/full allocation must backpressure");
            wait_edge;
            tile_alloc_valid = 1'b0;
        end
    endtask

    task send_command;
        input [TILE_ID_W-1:0] tile;
        input [33:0] instruction;
        input [BW*ROWS-1:0] data;
        input [1:0] write_select;
        input clear_accumulator;
        input apply_relu;
        begin
            @(negedge clk);
            tile_cmd_id = tile;
            tile_cmd_inst = instruction;
            tile_cmd_d_xmem = data;
            tile_cmd_pmem_write_sel = write_select;
            tile_cmd_acc_clear = clear_accumulator;
            tile_cmd_sfu_relu = apply_relu;
            tile_cmd_valid = 1'b1;
            #1;
            check(tile_cmd_ready === 1'b1, "resident tile command rejected");
            check(tile_status_valid === 1'b1,
                  "resident tile status lookup failed");
            wait_edge;
            tile_cmd_valid = 1'b0;
            tile_cmd_inst = IDLE_INST;
            tile_cmd_d_xmem = 0;
            tile_cmd_pmem_write_sel = 0;
            tile_cmd_acc_clear = 0;
            tile_cmd_sfu_relu = 0;
            commands = commands + 1;
        end
    endtask

    task enqueue_xmem;
        input [TILE_ID_W-1:0] tile;
        input [10:0] address;
        begin
            // The push must immediately follow the SRAM read on this core.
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

    task read_and_check;
        input [TILE_ID_W-1:0] tile;
        input [10:0] address;
        input [PMEM_WIDTH-1:0] expected;
        input [8*16-1:0] stage;
        integer lane;
        begin
            send_command(tile, pmem_inst(address, 1, 0), 0, 0, 0, 0);
            for (lane = 0; lane < COLS; lane = lane + 1) begin
                if ((^expected[lane*PSUM_W +: PSUM_W]) === 1'bx ||
                    pmem_rsp_data[lane*PSUM_W +: PSUM_W] !== expected[lane*PSUM_W +: PSUM_W]) begin
                    $display("FAIL: stage=%0s tag=%0d addr=%0d lane=%0d actual=%0d expected=%0d",
                             stage, tile, address, lane,
                             $signed(pmem_rsp_data[lane*PSUM_W +: PSUM_W]),
                             $signed(expected[lane*PSUM_W +: PSUM_W]));
                    $finish_and_return(1);
                end
            end
        end
    endtask

    task reject_release;
        input [TILE_ID_W-1:0] tile;
        begin
            @(negedge clk);
            tile_release_id = tile;
            tile_release_valid = 1'b1;
            #1;
            check(tile_release_ready === 1'b0,
                  "tile with live work must not release");
            wait_edge;
            tile_release_valid = 1'b0;
        end
    endtask

    task reject_stale_command;
        input [TILE_ID_W-1:0] tile;
        begin
            @(negedge clk);
            tile_cmd_id = tile;
            tile_cmd_inst = pmem_inst(RESULT_BASE, 1, 0);
            tile_cmd_valid = 1'b1;
            #1;
            check(tile_cmd_ready === 1'b0 && tile_status_valid === 1'b0,
                  "released tile must not route to the reused core");
            wait_edge;
            tile_cmd_valid = 1'b0;
            tile_cmd_inst = IDLE_INST;
        end
    endtask

    task release_tile;
        input [TILE_ID_W-1:0] tile;
        begin
            @(negedge clk);
            tile_release_id = tile;
            tile_release_valid = 1'b1;
            #1;
            check(tile_release_ready === 1'b1, "drained tile not releasable");
            wait_edge;
            tile_release_valid = 1'b0;
        end
    endtask

    task run_wave;
        input integer first_tile;
        input integer second_tile;
        input integer count;
        integer tile, slot, tap, index, pixel, address;
        integer wave_tiles [0:NUM_CORES-1];
        reg [NUM_CORES-1:0] wave_mask;
        reg [TILE_ID_W-1:0] tag;
        begin
            wave_tiles[0] = first_tile;
            wave_tiles[1] = second_tile;
            wave_mask = (1 << count) - 1;
            for (slot = 0; slot < count; slot = slot + 1)
                allocate_tile(tile_tag(wave_tiles[slot]), slot);
            check(allocated_mask === wave_mask, "wave owns the wrong cores");
            reject_allocation(tile_tag(first_tile));
            if (count == NUM_CORES)
                reject_allocation(tile_tag(2));
            else
                reject_stale_command(tile_tag(1));

            // Stage 1: host/DRAM -> private activation SRAM. The padded
            // spatial tile is shared, while each core gets its own weights.
            for (index = 0; index < PADDED_PIXELS; index = index + 1)
                for (slot = 0; slot < count; slot = slot + 1)
                    send_command(tile_tag(wave_tiles[slot]), xmem_write_inst(index),
                                 activation[index], 0, 0, 0);

            for (tap = 0; tap < TAPS; tap = tap + 1) begin
                for (index = 0; index < COLS; index = index + 1)
                    for (slot = 0; slot < count; slot = slot + 1) begin
                        tile = wave_tiles[slot];
                        send_command(tile_tag(tile), xmem_write_inst(WEIGHT_BASE+index),
                                     weights[(tile*TAPS+tap)*COLS+index], 0, 0, 0);
                    end

                // Stage 2: weight SRAM -> L0 -> PE registers.
                for (index = 0; index < COLS; index = index + 1)
                    for (slot = 0; slot < count; slot = slot + 1)
                        enqueue_xmem(tile_tag(wave_tiles[slot]), WEIGHT_BASE+index);
                if (tap == 0)
                    reject_release(tile_tag(first_tile));
                for (index = 0; index < COLS; index = index + 1)
                    for (slot = 0; slot < count; slot = slot + 1)
                        send_command(tile_tag(wave_tiles[slot]), LOAD_INST, 0, 0, 0, 0);
                wait_for_arrays;

                // Stages 3-4: buffer the padded activations and interleave
                // launches across independently running arrays.
                for (index = 0; index < PADDED_PIXELS; index = index + 1)
                    for (slot = 0; slot < count; slot = slot + 1)
                        enqueue_xmem(tile_tag(wave_tiles[slot]), index);
                for (index = 0; index < PADDED_PIXELS; index = index + 1) begin
                    for (slot = 0; slot < count; slot = slot + 1)
                        send_command(tile_tag(wave_tiles[slot]), EXECUTE_INST, 0, 0, 0, 0);
                    if (index == 0 && count > 1) begin
                        check(array_busy_mask === wave_mask,
                              "both arrays must have in-flight execute work");
                        overlap_taps = overlap_taps + 1;
                    end
                end
                wait_for_arrays;
                check(ofifo_valid_mask === wave_mask, "missing OFIFO results");
                if (tap == 0)
                    reject_release(tile_tag(first_tile));

                // Stage 5: OFIFO -> PMEM. Read each result back, alternating
                // tags on consecutive cycles for the two-core wave.
                for (index = 0; index < PADDED_PIXELS; index = index + 1) begin
                    address = tap*PADDED_PIXELS+index;
                    for (slot = 0; slot < count; slot = slot + 1)
                        send_command(tile_tag(wave_tiles[slot]), pmem_inst(address, 0, 1),
                                     0, 0, 0, 0);
                end
                check(ofifo_valid_mask === 0, "extra OFIFO result");
                for (index = 0; index < PADDED_PIXELS; index = index + 1) begin
                    address = tap*PADDED_PIXELS+index;
                    for (slot = 0; slot < count; slot = slot + 1) begin
                        tile = wave_tiles[slot];
                        read_and_check(tile_tag(tile), address,
                                       partials[tile*TAPS*PADDED_PIXELS+address], "kernel_writeback");
                        partial_lanes = partial_lanes + COLS;
                    end
                end
            end

            for (pixel = 0; pixel < PIXELS; pixel = pixel + 1)
                for (slot = 0; slot < count; slot = slot + 1) begin
                    tile = wave_tiles[slot];
                    tag = tile_tag(tile);
                    address = RESULT_BASE+pixel;

                    // Stage 6: gather the nine partials for this pixel,
                    // accumulate in the SFU, and read back the PMEM write.
                    send_command(tag, IDLE_INST, 0, 0, 1, 0);
                    for (tap = 0; tap < TAPS; tap = tap + 1) begin
                        send_command(tag, pmem_inst(acc_addresses[pixel*TAPS+tap], 1, 0),
                                     0, 0, 0, 0);
                        send_command(tag, IDLE_INST | (34'd1 << 33), 0, 0, 0, 0);
                    end
                    send_command(tag, pmem_inst(address, 0, 0), 0, 1, 0, 0);
                    read_and_check(tag, address, raw_expected[tile*PIXELS+pixel], "acc_writeback");
                    raw_lanes = raw_lanes + COLS;
                    $fdisplay(raw_file, "%0d %0d %064h", pmem_rsp_tile_id, pixel, pmem_rsp_data);

                    // Stage 7: apply ReLU to the preceding PMEM read and
                    // overwrite the result address with the SFU output.
                    send_command(tag, IDLE_INST, 0, 0, 0, 1);
                    send_command(tag, pmem_inst(address, 0, 0), 0, 2, 0, 0);
                    read_and_check(tag, address, relu_expected[tile*PIXELS+pixel], "relu_writeback");
                    relu_lanes = relu_lanes + COLS;
                    $fdisplay(relu_file, "%0d %0d %064h", pmem_rsp_tile_id, pixel, pmem_rsp_data);
                end

            // The last read is still pending until the next clock edge.
            reject_release(tile_tag(wave_tiles[count-1]));
            for (slot = 0; slot < count; slot = slot + 1)
                release_tile(tile_tag(wave_tiles[slot]));
            check(allocated_mask === 0, "release must free all cores");
        end
    endtask

    initial begin
        check(TILES == 2 || TILES == 3, "TB requires two or three tiles");
        if (!$value$plusargs("VECTOR_DIR=%s", vector_dir)) begin
            $display("FAIL: provide +VECTOR_DIR=<case directory>");
            $finish_and_return(1);
        end
        $sformat(file_path, "%0s/input.hex", vector_dir);
        $readmemh(file_path, activation);
        $sformat(file_path, "%0s/weight.hex", vector_dir);
        $readmemh(file_path, weights);
        $sformat(file_path, "%0s/tap.hex", vector_dir);
        $readmemh(file_path, partials);
        $sformat(file_path, "%0s/acc_addr.hex", vector_dir);
        $readmemh(file_path, acc_addresses);
        $sformat(file_path, "%0s/raw.hex", vector_dir);
        $readmemh(file_path, raw_expected);
        $sformat(file_path, "%0s/relu.hex", vector_dir);
        $readmemh(file_path, relu_expected);
        $sformat(file_path, "%0s/raw_readback.txt", vector_dir);
        raw_file = $fopen(file_path, "w");
        $sformat(file_path, "%0s/relu_readback.txt", vector_dir);
        relu_file = $fopen(file_path, "w");
        check(raw_file != 0 && relu_file != 0, "cannot open readback files");

        repeat (3) wait_edge;
        @(negedge clk);
        reset = 1'b0;
        wait_edge;
        check(allocated_mask === 0, "reset must free all cores");

        // Launch in a different order from logical output channels. Wave two
        // reuses physical core zero with a different tag and different data.
        run_wave(1, 0, 2);
        if (TILES == 3)
            run_wave(2, 0, 1);

        $fclose(raw_file);
        $fclose(relu_file);
        $display("PASS scalable_core_tb: cores=%0d tiles=%0d waves=%0d commands=%0d cycles=%0d overlap_taps=%0d responses=%0d partial_lanes=%0d raw_lanes=%0d relu_lanes=%0d",
                 NUM_CORES, TILES, WAVES, commands, cycles, overlap_taps, responses,
                 partial_lanes, raw_lanes, relu_lanes);
        $finish_and_return(0);
    end

    initial begin
        #200000;
        $display("FAIL: scalable_core_tb timeout");
        $finish_and_return(1);
    end
endmodule

`default_nettype wire
