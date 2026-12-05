`timescale 1ns/1ps
`default_nettype none

// Public-interface verification for the scalable wrapper.  Two output-channel
// tiles receive different weights/activations, execute on separate 8x8 cores,
// and return tagged PMEM vectors through the shared response channel.
module scalable_core_tb;
    localparam NUM_CORES = 2;
    localparam TILE_ID_W = 8;
    localparam CORE_ID_W = 1;
    localparam BW = 4;
    localparam ROWS = 8;
    localparam COLS = 8;
    localparam PSUM_W = 32;
    localparam PMEM_WIDTH = PSUM_W * COLS;
    localparam [TILE_ID_W-1:0] TILE_A = 8'h21;
    localparam [TILE_ID_W-1:0] TILE_B = 8'h42;
    localparam [TILE_ID_W-1:0] TILE_C = 8'h63;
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
    integer i;

    scalable_core #(
        .bw(BW), .psum_bw(PSUM_W), .row(ROWS), .col(COLS),
        .FIFO_DEPTH(8), .NUM_CORES(NUM_CORES),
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

    function [33:0] pmem_store_inst;
        input [10:0] address;
        begin
            pmem_store_inst = IDLE_INST;
            pmem_store_inst[32:31] = 2'b00;
            pmem_store_inst[30:20] = address;
            pmem_store_inst[6] = 1'b1;
        end
    endfunction

    function [33:0] pmem_read_inst;
        input [10:0] address;
        begin
            pmem_read_inst = IDLE_INST;
            pmem_read_inst[32:31] = 2'b01;
            pmem_read_inst[30:20] = address;
        end
    endfunction

    function [PMEM_WIDTH-1:0] repeated_lane;
        input [PSUM_W-1:0] lane;
        integer lane_index;
        begin
            repeated_lane = {PMEM_WIDTH{1'b0}};
            for (lane_index = 0; lane_index < COLS;
                 lane_index = lane_index + 1)
                repeated_lane[lane_index*PSUM_W +: PSUM_W] = lane;
        end
    endfunction

    task check;
        input condition;
        input [8*100-1:0] message;
        begin
            checks = checks + 1;
            if (!condition) begin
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
        begin
            @(negedge clk);
            tile_cmd_id = tile;
            tile_cmd_inst = instruction;
            tile_cmd_d_xmem = data;
            tile_cmd_pmem_write_sel = write_select;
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
            commands = commands + 1;
        end
    endtask

    task enqueue_xmem;
        input [TILE_ID_W-1:0] tile;
        input [10:0] address;
        begin
            send_command(tile, xmem_read_inst(address), 0, 0);
            send_command(tile, IDLE_INST | (34'd1 << 2), 0, 0);
        end
    endtask

    task wait_for_outputs;
        integer timeout;
        begin
            timeout = 0;
            while ((array_busy_mask !== 2'b00 ||
                    ofifo_valid_mask !== 2'b11) && timeout < 100) begin
                wait_edge;
                timeout = timeout + 1;
            end
            check(timeout < 100, "parallel arrays did not produce both tiles");
            check(array_busy_mask === 2'b00,
                  "both systolic arrays must be drained");
            check(ofifo_valid_mask === 2'b11,
                  "both output tiles must be resident in OFIFOs");
        end
    endtask

    task read_and_check;
        input [TILE_ID_W-1:0] tile;
        input [PMEM_WIDTH-1:0] expected;
        begin
            @(negedge clk);
            tile_cmd_id = tile;
            tile_cmd_inst = pmem_read_inst(11'd9);
            tile_cmd_valid = 1'b1;
            #1;
            check(tile_cmd_ready === 1'b1, "PMEM read command rejected");
            wait_edge;
            check(pmem_rsp_valid === 1'b1, "PMEM response missing");
            check(pmem_rsp_tile_id === tile, "PMEM response tag mismatch");
            check(pmem_rsp_data === expected, "PMEM merged data mismatch");
            tile_cmd_valid = 1'b0;
            tile_cmd_inst = IDLE_INST;
            commands = commands + 1;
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

    initial begin
        repeat (3) wait_edge;
        @(negedge clk);
        reset = 1'b0;
        wait_edge;
        check(allocated_mask === 2'b00, "reset must free all cores");

        allocate_tile(TILE_A, 1'b0);
        reject_allocation(TILE_A);
        allocate_tile(TILE_B, 1'b1);
        reject_allocation(TILE_C);
        check(allocated_mask === 2'b11, "two tiles must own two cores");

        // Tile A: every output column has eight +1 weights, activation=2.
        // Tile B: every output column has eight -1 weights, activation=3.
        for (i = 0; i < COLS; i = i + 1) begin
            send_command(TILE_A, xmem_write_inst(i), 32'h11111111, 0);
            send_command(TILE_B, xmem_write_inst(i), 32'hffffffff, 0);
        end
        send_command(TILE_A, xmem_write_inst(11'd16), 32'h22222222, 0);
        send_command(TILE_B, xmem_write_inst(11'd16), 32'h33333333, 0);

        for (i = 0; i < COLS; i = i + 1) begin
            enqueue_xmem(TILE_A, i);
            enqueue_xmem(TILE_B, i);
        end
        @(negedge clk);
        tile_release_id = TILE_A;
        tile_release_valid = 1'b1;
        #1;
        check(tile_release_ready === 1'b0,
              "tile with buffered L0 work must not release");
        wait_edge;
        tile_release_valid = 1'b0;

        // Interleaving launch commands gives both cores independent in-flight
        // systolic waves despite the single shared command input.
        for (i = 0; i < COLS; i = i + 1) begin
            send_command(TILE_A, LOAD_INST, 0, 0);
            send_command(TILE_B, LOAD_INST, 0, 0);
        end
        enqueue_xmem(TILE_A, 11'd16);
        enqueue_xmem(TILE_B, 11'd16);
        send_command(TILE_A, EXECUTE_INST, 0, 0);
        send_command(TILE_B, EXECUTE_INST, 0, 0);
        check(array_busy_mask !== 2'b00,
              "at least one array must report in-flight work");
        wait_for_outputs;

        send_command(TILE_A, pmem_store_inst(11'd9), 0, 0);
        send_command(TILE_B, pmem_store_inst(11'd9), 0, 0);
        check(ofifo_valid_mask === 2'b00,
              "merged stores must consume both OFIFO vectors");

        // Consecutive reads exercise the tagged output merge across cores.
        read_and_check(TILE_A, repeated_lane(32'd16));
        read_and_check(TILE_B, repeated_lane(32'hffffffe8));
        wait_edge;

        release_tile(TILE_A);
        release_tile(TILE_B);
        check(allocated_mask === 2'b00, "release must free both cores");
        allocate_tile(TILE_C, 1'b0);
        check(allocated_mask === 2'b01,
              "round-robin allocator must reuse the first free core");

        $display("PASS scalable_core_tb: cores=%0d tiles=2 commands=%0d checks=%0d A=16 B=-24 tagged_merge=2",
                 NUM_CORES, commands, checks);
        $finish_and_return(0);
    end

    initial begin
        #20000;
        $display("FAIL: scalable_core_tb timeout");
        $finish_and_return(1);
    end
endmodule

`default_nettype wire
