`timescale 1ns/1ps
`default_nettype none

// The host supplies one transaction at a time through the public interface.
// Every tile's activation and all nine weight taps are loaded inside the timing
// window. After START, real per-core RTL sequencers generate their own commands.
// Debug raw events are observation-only numerical checks, NOT a second host data
// channel. The actual inference output is returned through host PMEM_READ.
//
// +HOST_GAP=N inserts N idle edges before every legal host transaction.
// +PROTOCOL_CHECK=1 adds rejected-request checks; use only as validation, not as
// the main performance result. All additional edges remain honestly counted.
// +HOST_POLICY=0 (default) is the wave barrier of autonomous_perf_tb: load one
// tile per core, wait until every core is done, then read and release them.
// +HOST_POLICY=1 changes only the HOST's order of the same transactions: load
// the next tile whenever a core is unowned, otherwise read and release the
// oldest tile as soon as its own core is done. Every transaction still uses the
// one host port inside the timing window; the RTL is identical for both.
//
// This harness is autonomous_perf_tb with the same host protocol, timing window
// and value checks, generalized over the per-core sequencer. POSITIONS_PER_TAP
// is 36 for the staged sequencer (every padded position) and 16 for the fused
// one (only the positions a 4x4 output uses). Local work is counted per
// micro-operation because a fused clock issues several of them at once.
module fused_perf_tb #(
    parameter NUM_CORES = 1,
    parameter TILES = 4,
    parameter POSITIONS_PER_TAP = 16,
    // Clocks with at least one local micro-operation per tile; 0 = unchecked.
    parameter ISSUE_CYCLES_PER_TILE = 0
);
    localparam EXECUTES_PER_TILE = 9 * POSITIONS_PER_TAP;
    localparam XMEM_READS_PER_TILE = 9 * (8 + POSITIONS_PER_TAP);
    localparam PMEM_WRITES_PER_TILE = 9 * POSITIONS_PER_TAP + 32;
    localparam PMEM_READS_PER_TILE = 160;   // 144 tap gathers + 16 raw reads
    localparam SFU_ADDS_PER_TILE = 144;
    localparam WEIGHT_LOADS_PER_TILE = 72;
    localparam WAVES = TILES / NUM_CORES;
    localparam [2:0] OP_ALLOC = 0, OP_WRITE = 1, OP_START = 2,
                     OP_READ = 3, OP_RELEASE = 4;
    localparam WEIGHT_BASE = 1024;
    localparam RESULT_BASE = 512;

    reg clk = 0;
    reg reset = 1;
    always #5 clk = ~clk;
    reg host_valid = 0;
    wire host_ready;
    reg [2:0] host_op = OP_ALLOC;
    reg [7:0] host_tile = 0;
    reg [10:0] host_addr = 0;
    reg [31:0] host_data = 0;
    wire rsp_valid;
    wire [7:0] rsp_tile;
    wire [10:0] rsp_addr;
    wire [255:0] rsp_data;
    wire [NUM_CORES-1:0] allocated_mask, busy_mask, done_mask;
    wire [NUM_CORES-1:0] error_mask, array_busy_mask;
    wire [NUM_CORES-1:0] dbg_raw_valid, dbg_local_cmd_valid, dbg_execute;
    wire [NUM_CORES*4-1:0] dbg_raw_pixel, dbg_phase;
    wire [NUM_CORES*8-1:0] dbg_raw_tile;
    wire [NUM_CORES*256-1:0] dbg_raw_data;

    autonomous_multicore #(.NUM_CORES(NUM_CORES)) dut (
        .clk(clk), .reset(reset), .host_valid(host_valid), .host_ready(host_ready),
        .host_op(host_op), .host_tile(host_tile), .host_addr(host_addr), .host_data(host_data),
        .rsp_valid(rsp_valid), .rsp_tile(rsp_tile), .rsp_addr(rsp_addr), .rsp_data(rsp_data),
        .allocated_mask(allocated_mask), .busy_mask(busy_mask), .done_mask(done_mask),
        .error_mask(error_mask), .array_busy_mask(array_busy_mask),
        .dbg_raw_valid(dbg_raw_valid), .dbg_raw_pixel(dbg_raw_pixel),
        .dbg_raw_data(dbg_raw_data), .dbg_raw_tile(dbg_raw_tile),
        .dbg_local_cmd_valid(dbg_local_cmd_valid), .dbg_execute(dbg_execute), .dbg_phase(dbg_phase)
    );

    reg [31:0] activation [0:35];
    reg [31:0] weights [0:TILES*72-1];
    reg [255:0] raw_expected [0:TILES*16-1];
    reg [255:0] relu_expected [0:TILES*16-1];
    reg raw_seen [0:TILES*16-1];
    reg relu_seen [0:TILES*16-1];
    reg [8*4096-1:0] vector_dir, output_dir, file_path;
    integer raw_file, relu_file;
    integer host_gap = 0;
    integer protocol_mode = 0;
    integer host_policy = 0;
    integer protocol_checks = 0;
    reg measuring = 0;
    reg intentional_gap = 0;
    reg waiting_done = 0;
    reg early_read_mode = 0;
    reg require_pmem_overlap = 0;
    integer cycles = 0;
    integer host_transactions = 0;
    integer alloc_commands = 0, write_commands = 0, start_commands = 0;
    integer read_commands = 0, release_commands = 0;
    integer input_writes = 0, weight_writes = 0;
    integer idle_cycles = 0, host_backpressure_cycles = 0;
    integer host_gap_cycles = 0, wait_done_cycles = 0;
    integer responses = 0, raw_lanes = 0, relu_lanes = 0;
    integer local_commands = 0, execute_commands = 0;
    integer busy_core_cycles = 0, array_busy_core_cycles = 0;
    integer allocated_core_cycles = 0;
    integer overlapping_host_read_with_local_pmem_reads = 0;
    integer early_read_commands = 0;
    integer any_local_issue_cycles = 0, multi_local_issue_cycles = 0;
    integer all_local_issue_cycles = 0, peak_local_issue = 0;
    // Local micro-operations requested by the sequencers. A refused request
    // sets the core's sticky error, which every edge checks, so in a passing
    // run these equal the operations the datapath performed.
    integer xmem_reads = 0, l0_pushes = 0, weight_loads = 0, ofifo_pops = 0;
    integer pmem_writes = 0, pmem_reads = 0;
    integer sfu_adds = 0, sfu_clears = 0, sfu_relus = 0;
    integer core_busy [0:NUM_CORES-1];
    integer core_array_busy [0:NUM_CORES-1];
    integer core_allocated [0:NUM_CORES-1];
    integer core_commands [0:NUM_CORES-1];
    integer core_execute [0:NUM_CORES-1];
    // Busy clocks by the sequencer's own phase diagnostic: 1 weight
    // preparation, 2 activation preparation, 3 execute (fused: the whole
    // overlapped operand stream), 4 partial writeback, 5 SFU; 0 collects any
    // other value seen while busy.
    integer core_phase [0:NUM_CORES*6-1];
    integer initial_index, wave, total_check;

    function [7:0] tile_tag;
        input integer tile;
        begin tile_tag = tile + 1; end
    endfunction

    // Read-only diagnostics used by validation mode. A local PMEM access is
    // generated by that core's RTL sequencer, not by a second TB command port.
    function other_local_pmem_read;
        input [7:0] read_tag;
        integer core_index;
        begin
            other_local_pmem_read = 0;
            for (core_index = 0; core_index < NUM_CORES; core_index = core_index + 1)
                if (allocated_mask[core_index] && dbg_local_cmd_valid[core_index] &&
                    dut.owner_tiles[core_index*8 +: 8] != read_tag &&
                    dut.local_inst[core_index*34+32 -: 2] == 2'b01)
                    other_local_pmem_read = 1;
        end
    endfunction

    function logical_tile_done;
        input [7:0] requested_tag;
        integer core_index;
        begin
            logical_tile_done = 0;
            for (core_index = 0; core_index < NUM_CORES; core_index = core_index + 1)
                if (allocated_mask[core_index] && done_mask[core_index] &&
                    dut.owner_tiles[core_index*8 +: 8] == requested_tag)
                    logical_tile_done = 1;
        end
    endfunction

    task check;
        input condition;
        input [8*140-1:0] message;
        begin
            if (condition !== 1'b1) begin
                $display("FAIL fused_perf_tb: %0s cycle=%0d", message, cycles);
                $finish_and_return(1);
            end
        end
    endtask

    task check_word;
        input integer tile;
        input integer pixel;
        input integer is_relu;
        input [255:0] actual;
        reg [255:0] expected;
        integer lane;
        begin
            check(tile >= 0 && tile < TILES && pixel >= 0 && pixel < 16,
                  "output tile/pixel lies outside the workload");
            expected = is_relu ? relu_expected[tile*16+pixel] : raw_expected[tile*16+pixel];
            for (lane = 0; lane < 8; lane = lane + 1) begin
                if ((^expected[lane*32 +: 32]) === 1'bx ||
                    actual[lane*32 +: 32] !== expected[lane*32 +: 32]) begin
                    $display("FAIL fused_perf_tb: relu=%0d tile=%0d pixel=%0d lane=%0d actual=%0d expected=%0d",
                             is_relu, tile, pixel, lane,
                             $signed(actual[lane*32 +: 32]), $signed(expected[lane*32 +: 32]));
                    $finish_and_return(1);
                end
            end
            if (is_relu) begin
                check(relu_seen[tile*16+pixel] === 1'b0, "duplicate final output readback");
                relu_seen[tile*16+pixel] = 1'b1;
                relu_lanes = relu_lanes + 8;
                $fdisplay(relu_file, "%0d %0d %064h", tile_tag(tile), pixel, actual);
            end else begin
                check(raw_seen[tile*16+pixel] === 1'b0, "duplicate internal raw observation");
                raw_seen[tile*16+pixel] = 1'b1;
                raw_lanes = raw_lanes + 8;
                $fdisplay(raw_file, "%0d %0d %064h", tile_tag(tile), pixel, actual);
            end
        end
    endtask

    // The task visits every clock edge, including waits and host gaps. Local
    // controls are sampled before NBA; registered raw/rsp events after NBA.
    task wait_edge;
        reg fire, expected_read;
        reg [7:0] expected_tag;
        reg [10:0] expected_addr;
        reg [33:0] local_word;
        integer core_index, issue_count, observed_tile, observed_pixel, phase_value;
        begin
            @(posedge clk);
            fire = host_valid && host_ready;
            expected_read = fire && host_op == OP_READ;
            expected_tag = host_tile;
            expected_addr = host_addr;
            if (measuring) begin
                check((^allocated_mask) !== 1'bx && (^busy_mask) !== 1'bx &&
                      (^array_busy_mask) !== 1'bx && (^dbg_local_cmd_valid) !== 1'bx &&
                      (^dbg_execute) !== 1'bx, "unknown status or local instruction mask");
                cycles = cycles + 1;
                if (fire) begin
                    host_transactions = host_transactions + 1;
                    case (host_op)
                        OP_ALLOC: alloc_commands = alloc_commands + 1;
                        OP_WRITE: begin
                            write_commands = write_commands + 1;
                            if (host_addr < 36)
                                input_writes = input_writes + 1;
                            else if (host_addr >= WEIGHT_BASE && host_addr < WEIGHT_BASE + 72)
                                weight_writes = weight_writes + 1;
                            else
                                check(1'b0, "benchmark writes an unexpected XMEM address");
                        end
                        OP_START: start_commands = start_commands + 1;
                        OP_READ: begin
                            read_commands = read_commands + 1;
                            if (other_local_pmem_read(host_tile))
                                overlapping_host_read_with_local_pmem_reads =
                                    overlapping_host_read_with_local_pmem_reads + 1;
                            // A read accepted while any sequencer still runs
                            // precedes the wave barrier.
                            if (early_read_mode || (host_policy != 0 && busy_mask != 0))
                                early_read_commands = early_read_commands + 1;
                        end
                        OP_RELEASE: release_commands = release_commands + 1;
                        default: check(1'b0, "invalid host opcode accepted");
                    endcase
                end else begin
                    idle_cycles = idle_cycles + 1;
                    if (host_valid)
                        host_backpressure_cycles = host_backpressure_cycles + 1;
                end
                if (intentional_gap) begin
                    check(!host_valid, "intentional gap must not send a transaction");
                    host_gap_cycles = host_gap_cycles + 1;
                end
                if (waiting_done)
                    wait_done_cycles = wait_done_cycles + 1;
                issue_count = 0;
                for (core_index = 0; core_index < NUM_CORES; core_index = core_index + 1) begin
                    if (allocated_mask[core_index]) begin
                        allocated_core_cycles = allocated_core_cycles + 1;
                        core_allocated[core_index] = core_allocated[core_index] + 1;
                    end
                    if (busy_mask[core_index]) begin
                        busy_core_cycles = busy_core_cycles + 1;
                        core_busy[core_index] = core_busy[core_index] + 1;
                        check((^dbg_phase[core_index*4 +: 4]) !== 1'bx, "unknown sequencer phase");
                        phase_value = dbg_phase[core_index*4 +: 4];
                        if (phase_value < 1 || phase_value > 5)
                            phase_value = 0;
                        core_phase[core_index*6+phase_value] = core_phase[core_index*6+phase_value] + 1;
                    end
                    if (array_busy_mask[core_index]) begin
                        array_busy_core_cycles = array_busy_core_cycles + 1;
                        core_array_busy[core_index] = core_array_busy[core_index] + 1;
                    end
                    if (dbg_local_cmd_valid[core_index]) begin
                        local_commands = local_commands + 1;
                        core_commands[core_index] = core_commands[core_index] + 1;
                        issue_count = issue_count + 1;
                        local_word = dut.local_inst[core_index*34 +: 34];
                        check((^local_word) !== 1'bx && dut.local_clear[core_index] !== 1'bx &&
                              dut.local_relu[core_index] !== 1'bx, "unknown local micro-operation");
                        check(local_word[19:18] != 2'b00, "a sequencer must never write XMEM");
                        if (local_word[19:18] == 2'b01) xmem_reads = xmem_reads + 1;
                        if (local_word[2]) l0_pushes = l0_pushes + 1;
                        if (local_word[3] && local_word[0]) weight_loads = weight_loads + 1;
                        if (local_word[6]) ofifo_pops = ofifo_pops + 1;
                        if (local_word[32:31] == 2'b00) pmem_writes = pmem_writes + 1;
                        if (local_word[32:31] == 2'b01) pmem_reads = pmem_reads + 1;
                        if (local_word[33]) sfu_adds = sfu_adds + 1;
                        if (dut.local_clear[core_index]) sfu_clears = sfu_clears + 1;
                        if (dut.local_relu[core_index]) sfu_relus = sfu_relus + 1;
                    end
                    if (dbg_execute[core_index]) begin
                        check(dbg_local_cmd_valid[core_index], "execute lacks a local command");
                        execute_commands = execute_commands + 1;
                        core_execute[core_index] = core_execute[core_index] + 1;
                    end
                end
                if (issue_count > 0)
                    any_local_issue_cycles = any_local_issue_cycles + 1;
                if (issue_count > 1)
                    multi_local_issue_cycles = multi_local_issue_cycles + 1;
                if (issue_count == NUM_CORES)
                    all_local_issue_cycles = all_local_issue_cycles + 1;
                if (issue_count > peak_local_issue)
                    peak_local_issue = issue_count;
            end
            #1;
            check(error_mask === {NUM_CORES{1'b0}}, "core or sequencer control error");
            check(rsp_valid === expected_read, "host response must match exactly an accepted host read");
            if (expected_read) begin
                check(rsp_tile === expected_tag && rsp_addr === expected_addr, "host response tag/address mismatch");
                if (measuring)
                    responses = responses + 1;
            end
            check((^dbg_raw_valid) !== 1'bx, "unknown raw-event valid mask");
            for (core_index = 0; core_index < NUM_CORES; core_index = core_index + 1) begin
                if (dbg_raw_valid[core_index]) begin
                    check(measuring, "raw output escaped the measurement window");
                    check((^dbg_raw_tile[core_index*8 +: 8]) !== 1'bx &&
                          (^dbg_raw_pixel[core_index*4 +: 4]) !== 1'bx, "raw event has unknown tag/pixel");
                    observed_tile = dbg_raw_tile[core_index*8 +: 8] - 1;
                    observed_pixel = dbg_raw_pixel[core_index*4 +: 4];
                    check_word(observed_tile, observed_pixel, 0, dbg_raw_data[core_index*256 +: 256]);
                end
            end
        end
    endtask

    task send_host;
        input [2:0] operation;
        input integer tile;
        input [10:0] address;
        input [31:0] data;
        integer gap, timeout;
        begin
            for (gap = 0; gap < host_gap; gap = gap + 1) begin
                @(negedge clk);
                host_valid = 1'b0;
                intentional_gap = 1'b1;
                wait_edge;
                intentional_gap = 1'b0;
            end
            @(negedge clk);
            // Validation-only: after the requested host gaps have elapsed,
            // target an edge where another core really reads private PMEM.
            // This adds counted idle clocks, never bypasses host handshaking.
            timeout = 0;
            if (require_pmem_overlap) begin
                while (!other_local_pmem_read(tile_tag(tile)) && timeout < 20000) begin
                    host_valid = 1'b0;
                    wait_edge;
                    timeout = timeout + 1;
                    @(negedge clk);
                end
                check(other_local_pmem_read(tile_tag(tile)),
                      "validation failed to create a host/local PMEM read overlap");
            end
            host_op = operation;
            host_tile = tile_tag(tile);
            host_addr = address;
            host_data = data;
            host_valid = 1'b1;
            #1;
            timeout = 0;
            while (host_ready !== 1'b1 && timeout < 10000) begin
                wait_edge;
                timeout = timeout + 1;
                @(negedge clk);
                #1;
            end
            check(host_ready === 1'b1, "legal host operation timed out under backpressure");
            wait_edge;
            host_valid = 1'b0;
            host_addr = 0;
            host_data = 0;
        end
    endtask

    task reject_host;
        input [2:0] operation;
        input integer tile;
        input [10:0] address;
        begin
            @(negedge clk);
            host_op = operation;
            host_tile = tile_tag(tile);
            host_addr = address;
            host_data = 32'hffffffff;
            host_valid = 1'b1;
            #1;
            check(host_ready === 1'b0, "unsafe/invalid host operation was accepted");
            wait_edge;
            host_valid = 1'b0;
            protocol_checks = protocol_checks + 1;
        end
    endtask

    // ALLOC, 36 activation words, 72 weight words and START for one tile.
    task load_tile;
        input integer tile;
        integer index;
        begin
            send_host(OP_ALLOC, tile, 0, 0);
            if (protocol_mode) begin
                // Wait for the registered per-core allocation reset, so
                // these check ownership/completion and not just reset gating.
                wait_edge;
                reject_host(OP_ALLOC, tile, 0);
                reject_host(OP_READ, tile, RESULT_BASE);
            end
            for (index = 0; index < 36; index = index + 1)
                send_host(OP_WRITE, tile, index, activation[index]);
            for (index = 0; index < 72; index = index + 1)
                send_host(OP_WRITE, tile, WEIGHT_BASE + index, weights[tile*72+index]);
            send_host(OP_START, tile, 0, 0);
            if (protocol_mode) begin
                reject_host(OP_WRITE, tile, 0);
                reject_host(OP_READ, tile, RESULT_BASE);
                reject_host(OP_START, tile, 0);
                reject_host(OP_RELEASE, tile, 0);
            end
        end
    endtask

    task wait_tile;
        input integer tile;
        integer timeout;
        begin
            timeout = 0;
            waiting_done = 1'b1;
            while (!logical_tile_done(tile_tag(tile)) && timeout < 20000) begin
                wait_edge;
                timeout = timeout + 1;
            end
            waiting_done = 1'b0;
            check(logical_tile_done(tile_tag(tile)), "tile never completed");
        end
    endtask

    // The final reads not taken yet, then RELEASE.
    task collect_tile;
        input integer tile;
        input integer check_pending_response;
        integer pixel;
        begin
            for (pixel = 0; pixel < 16; pixel = pixel + 1) begin
                if (!relu_seen[tile*16+pixel]) begin
                    send_host(OP_READ, tile, RESULT_BASE + pixel, 0);
                    check_word(tile, pixel, 1, rsp_data);
                end
            end
            if (protocol_mode && check_pending_response)
                reject_host(OP_RELEASE, tile, 0); // Last host response still pending.
            send_host(OP_RELEASE, tile, 0, 0);
            if (protocol_mode)
                reject_host(OP_READ, tile, RESULT_BASE); // Released tag must disappear.
        end
    endtask

    // HOST_POLICY=0: one tile per core, then a barrier until every core is done.
    task run_wave;
        input integer first_tile;
        integer slot, pixel, timeout;
        begin
            for (slot = 0; slot < NUM_CORES; slot = slot + 1)
                load_tile(first_tile + slot);
            check(allocated_mask === {NUM_CORES{1'b1}}, "wave does not own every core");
            if (protocol_mode)
                reject_host(OP_ALLOC, 249, 0);
            if (protocol_mode && NUM_CORES > 1) begin
                // Exercise response isolation while another core is still
                // performing internal SFU reads. These are the first tile's
                // normal final reads, moved earlier rather than duplicated.
                wait_tile(first_tile);
                early_read_mode = 1'b1;
                for (pixel = 0; pixel < 16; pixel = pixel + 1) begin
                    require_pmem_overlap = pixel == 0;
                    send_host(OP_READ, first_tile, RESULT_BASE + pixel, 0);
                    check_word(first_tile, pixel, 1, rsp_data);
                    require_pmem_overlap = 1'b0;
                end
                early_read_mode = 1'b0;
                reject_host(OP_RELEASE, first_tile, 0); // Its last early response is pending.
            end
            timeout = 0;
            waiting_done = 1'b1;
            while (done_mask !== {NUM_CORES{1'b1}} && timeout < 20000) begin
                wait_edge;
                timeout = timeout + 1;
            end
            waiting_done = 1'b0;
            check(done_mask === {NUM_CORES{1'b1}} && busy_mask === 0, "autonomous wave did not complete");
            for (slot = 0; slot < NUM_CORES; slot = slot + 1)
                collect_tile(first_tile + slot, !(NUM_CORES > 1 && slot == 0));
            wait_edge; // Registered release reset is part of the timed work.
            check(allocated_mask === 0 && busy_mask === 0 && array_busy_mask === 0,
                  "wave did not finish with all cores free and drained");
        end
    endtask

    // HOST_POLICY=1: the same transactions without the barrier. Tiles are loaded
    // and collected in index order; a finished core is refilled as soon as its
    // tile has been read and released, while the other cores keep computing.
    task run_stream;
        integer next_load, next_collect;
        begin
            next_load = 0;
            next_collect = 0;
            while (next_collect < TILES) begin
                if (next_load < TILES && next_load - next_collect < NUM_CORES) begin
                    load_tile(next_load);
                    next_load = next_load + 1;
                end else begin
                    wait_tile(next_collect);
                    collect_tile(next_collect, 0);
                    next_collect = next_collect + 1;
                end
            end
            wait_edge; // Last registered release reset is part of the timed work.
            check(allocated_mask === 0 && busy_mask === 0 && array_busy_mask === 0,
                  "stream did not finish with all cores free and drained");
        end
    endtask

    initial begin
        check(NUM_CORES == 1 || NUM_CORES == 2 || NUM_CORES == 4, "NUM_CORES must be 1, 2, or 4");
        check(TILES == 4 || TILES == 8, "TILES must be 4 or 8");
        check(TILES % NUM_CORES == 0, "only complete waves are supported");
        check(POSITIONS_PER_TAP == 16 || POSITIONS_PER_TAP == 36, "POSITIONS_PER_TAP must be 16 or 36");
        check(ISSUE_CYCLES_PER_TILE >= 0, "ISSUE_CYCLES_PER_TILE must not be negative");
        if ($value$plusargs("HOST_GAP=%d", host_gap)) begin end
        if ($value$plusargs("PROTOCOL_CHECK=%d", protocol_mode)) begin end
        if ($value$plusargs("HOST_POLICY=%d", host_policy)) begin end
        check(host_gap >= 0 && host_gap <= 16, "HOST_GAP must be in 0..16");
        check(protocol_mode == 0 || protocol_mode == 1, "PROTOCOL_CHECK must be 0 or 1");
        check(host_policy == 0 || host_policy == 1, "HOST_POLICY must be 0 or 1");
        check(!(host_policy != 0 && protocol_mode != 0),
              "PROTOCOL_CHECK scenarios are defined for the wave barrier only");
        if (!$value$plusargs("VECTOR_DIR=%s", vector_dir) || !$value$plusargs("OUTPUT_DIR=%s", output_dir)) begin
            $display("FAIL fused_perf_tb: provide VECTOR_DIR and OUTPUT_DIR");
            $finish_and_return(1);
        end
        for (initial_index = 0; initial_index < NUM_CORES; initial_index = initial_index + 1) begin
            core_busy[initial_index] = 0;
            core_array_busy[initial_index] = 0;
            core_allocated[initial_index] = 0;
            core_commands[initial_index] = 0;
            core_execute[initial_index] = 0;
        end
        for (initial_index = 0; initial_index < NUM_CORES*6; initial_index = initial_index + 1)
            core_phase[initial_index] = 0;
        for (initial_index = 0; initial_index < TILES*16; initial_index = initial_index + 1) begin
            raw_seen[initial_index] = 0;
            relu_seen[initial_index] = 0;
        end
        $sformat(file_path, "%0s/input.hex", vector_dir);
        $readmemh(file_path, activation);
        $sformat(file_path, "%0s/weight.hex", vector_dir);
        $readmemh(file_path, weights);
        $sformat(file_path, "%0s/raw.hex", vector_dir);
        $readmemh(file_path, raw_expected);
        $sformat(file_path, "%0s/relu.hex", vector_dir);
        $readmemh(file_path, relu_expected);
        for (initial_index = 0; initial_index < 36; initial_index = initial_index + 1)
            check((^activation[initial_index]) !== 1'bx, "unknown activation fixture data");
        for (initial_index = 0; initial_index < TILES*72; initial_index = initial_index + 1)
            check((^weights[initial_index]) !== 1'bx, "unknown weight fixture data");
        for (initial_index = 0; initial_index < TILES*16; initial_index = initial_index + 1)
            check((^raw_expected[initial_index]) !== 1'bx && (^relu_expected[initial_index]) !== 1'bx,
                  "unknown golden fixture data");
        $sformat(file_path, "%0s/raw_readback.txt", output_dir);
        raw_file = $fopen(file_path, "w");
        $sformat(file_path, "%0s/relu_readback.txt", output_dir);
        relu_file = $fopen(file_path, "w");
        check(raw_file != 0 && relu_file != 0, "cannot open readback output files");

        repeat (3) wait_edge;
        @(negedge clk);
        reset = 0;
        wait_edge;
        if (protocol_mode) begin
            reject_host(OP_READ, 249, RESULT_BASE);
            reject_host(OP_START, 249, 0);
            reject_host(OP_RELEASE, 249, 0);
            reject_host(3'd7, 249, 0);
        end
        measuring = 1;
        if (host_policy == 0) begin
            for (wave = 0; wave < WAVES; wave = wave + 1)
                run_wave(wave*NUM_CORES);
        end else begin
            run_stream;
        end
        measuring = 0;
        $fclose(raw_file);
        $fclose(relu_file);

        check(host_transactions == TILES*127, "host transaction count changed");
        check(alloc_commands == TILES && start_commands == TILES && release_commands == TILES,
              "lifecycle/start transaction count changed");
        check(input_writes == TILES*36 && weight_writes == TILES*72 && write_commands == TILES*108,
              "input/weight write count changed");
        check(read_commands == TILES*16 && responses == read_commands, "host output response count changed");
        check(cycles == host_transactions + idle_cycles, "host/idle cycle accounting mismatch");
        check(host_gap_cycles == TILES*127*host_gap, "injected host gaps were not counted");
        // The mathematical workload fixes every micro-operation count. Only
        // the number of clocks they are packed into depends on the sequencer.
        check(execute_commands == TILES*EXECUTES_PER_TILE, "execute count differs from the fixed workload");
        check(xmem_reads == TILES*XMEM_READS_PER_TILE && l0_pushes == xmem_reads,
              "operand read/push count differs from the fixed workload");
        check(weight_loads == TILES*WEIGHT_LOADS_PER_TILE, "weight-load count differs from the fixed workload");
        check(ofifo_pops == execute_commands, "every launched vector must leave the OFIFO exactly once");
        check(pmem_writes == TILES*PMEM_WRITES_PER_TILE && pmem_reads == TILES*PMEM_READS_PER_TILE,
              "local PMEM access count differs from the fixed workload");
        check(sfu_adds == TILES*SFU_ADDS_PER_TILE && sfu_clears == TILES*16 && sfu_relus == TILES*16,
              "SFU operation count differs from the fixed workload");
        if (ISSUE_CYCLES_PER_TILE != 0)
            check(local_commands == TILES*ISSUE_CYCLES_PER_TILE,
                  "local issue clocks differ from the pinned schedule");
        check(raw_lanes == TILES*128 && relu_lanes == raw_lanes, "output lane count mismatch");
        check(peak_local_issue <= NUM_CORES && peak_local_issue >= 1, "invalid peak local issue count");
        if (NUM_CORES == 1)
            check(multi_local_issue_cycles == 0, "single core claims concurrent local issue");
        if (protocol_mode && NUM_CORES > 1) begin
            check(overlapping_host_read_with_local_pmem_reads >= WAVES,
                  "validation did not observe host/local PMEM read concurrency");
            check(early_read_commands == WAVES*16, "early final-read coverage is incomplete");
        end else if (host_policy == 0 || NUM_CORES == 1) begin
            check(overlapping_host_read_with_local_pmem_reads == 0 && early_read_commands == 0,
                  "unexpected early reads in a schedule that waits for every running core");
        end
        for (initial_index = 0; initial_index < TILES*16; initial_index = initial_index + 1)
            check(raw_seen[initial_index] && relu_seen[initial_index], "missing logical output");
        total_check = 0;
        for (initial_index = 0; initial_index < NUM_CORES; initial_index = initial_index + 1) begin
            check(core_execute[initial_index] == (TILES/NUM_CORES)*EXECUTES_PER_TILE,
                  "unequal per-core execution workload");
            if (ISSUE_CYCLES_PER_TILE != 0)
                check(core_commands[initial_index] == (TILES/NUM_CORES)*ISSUE_CYCLES_PER_TILE,
                      "unequal per-core command workload");
            check(core_busy[initial_index] <= core_allocated[initial_index] &&
                  core_allocated[initial_index] <= cycles, "per-core busy/allocation counter overflow");
            check(core_phase[initial_index*6+0] + core_phase[initial_index*6+1] +
                  core_phase[initial_index*6+2] + core_phase[initial_index*6+3] +
                  core_phase[initial_index*6+4] + core_phase[initial_index*6+5] ==
                  core_busy[initial_index], "per-core phase clocks do not sum to busy clocks");
            total_check = total_check + core_commands[initial_index];
        end
        check(total_check == local_commands, "per-core local commands do not sum to total");
        $display("FUSED_PERF_RESULT cores=%0d tiles=%0d waves=%0d cycles=%0d host_transactions=%0d alloc_commands=%0d write_commands=%0d input_writes=%0d weight_writes=%0d start_commands=%0d read_commands=%0d release_commands=%0d idle_cycles=%0d host_backpressure_cycles=%0d host_gap_cycles=%0d wait_done_cycles=%0d responses=%0d raw_lanes=%0d relu_lanes=%0d local_commands=%0d execute_commands=%0d busy_core_cycles=%0d array_busy_core_cycles=%0d allocated_core_cycles=%0d any_local_issue_cycles=%0d multi_local_issue_cycles=%0d all_local_issue_cycles=%0d peak_local_issue=%0d host_gap=%0d protocol_checks=%0d overlapping_host_read_with_local_pmem_reads=%0d early_read_commands=%0d host_policy=%0d positions_per_tap=%0d issue_cycles_per_tile=%0d xmem_reads=%0d l0_pushes=%0d weight_loads=%0d ofifo_pops=%0d pmem_writes=%0d pmem_reads=%0d sfu_adds=%0d sfu_clears=%0d sfu_relus=%0d",
                 NUM_CORES,TILES,WAVES,cycles,host_transactions,alloc_commands,write_commands,input_writes,
                 weight_writes,start_commands,read_commands,release_commands,idle_cycles,host_backpressure_cycles,
                 host_gap_cycles,wait_done_cycles,responses,raw_lanes,relu_lanes,local_commands,execute_commands,
                 busy_core_cycles,array_busy_core_cycles,allocated_core_cycles,any_local_issue_cycles,
                 multi_local_issue_cycles,all_local_issue_cycles,peak_local_issue,host_gap,protocol_checks,
                 overlapping_host_read_with_local_pmem_reads,early_read_commands,host_policy,
                 POSITIONS_PER_TAP,ISSUE_CYCLES_PER_TILE,xmem_reads,l0_pushes,weight_loads,ofifo_pops,
                 pmem_writes,pmem_reads,sfu_adds,sfu_clears,sfu_relus);
        for (initial_index = 0; initial_index < NUM_CORES; initial_index = initial_index + 1)
            $display("FUSED_PERF_CORE core=%0d busy_cycles=%0d array_busy_cycles=%0d allocated_cycles=%0d local_commands=%0d execute_commands=%0d phase_other=%0d phase_weight=%0d phase_activation=%0d phase_execute=%0d phase_store=%0d phase_sfu=%0d",
                     initial_index,core_busy[initial_index],core_array_busy[initial_index],core_allocated[initial_index],
                     core_commands[initial_index],core_execute[initial_index],
                     core_phase[initial_index*6+0],core_phase[initial_index*6+1],core_phase[initial_index*6+2],
                     core_phase[initial_index*6+3],core_phase[initial_index*6+4],core_phase[initial_index*6+5]);
        $display("PASS fused_perf_tb");
        $finish_and_return(0);
    end

    initial begin
        #5000000;
        $display("FAIL fused_perf_tb: watchdog timeout");
        $finish_and_return(1);
    end
endmodule

`default_nettype wire
