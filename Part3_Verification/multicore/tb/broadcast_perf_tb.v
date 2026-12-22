`timescale 1ns/1ps
`default_nettype none

// The host supplies one transaction at a time through the public interface.
// The common activation and all nine weight taps per tile are delivered inside the
// timing window. After START, real per-core RTL sequencers generate their own
// commands. Debug raw events are observation-only numerical checks, NOT a second
// host data channel. The actual inference output is returned through host
// PMEM_READ.
//
// This harness is fused_perf_tb plus one host capability and one monitor.
//
// +INPUT_MODE=0 (default) is fused_perf_tb's host procedure, transaction for
// transaction: every tile gets its 36 activation words by 36 WRITEs.
// +INPUT_MODE=1 uses opcode 5, WRITE_ALL: the tiles of a group are allocated
// first, the 36 activation words are then sent once and stored into every one of
// them in the same clock, and each tile finally gets its own 72 weight words and
// START. A group is one wave (HOST_POLICY=0), or the tiles that can be loaded at
// that moment (HOST_POLICY=1: all cores at first, one refilled core later).
// +INPUT_MODE=2 uses one initial WRITE_ALL group. Each simulation is one
// immutable activation field. XMEM retains it through release/allocate reset.
// Each new job starts cold. The physical-core scoreboard records real writes.
// LOCAL_ACCUM replaces SFU replay with per-pixel accumulation on each pop.
//
// The payload monitor does not trust the host-side counts. On every clock it
// looks at each core's own XMEM pins: a write may appear only for an accepted
// WRITE/WRITE_ALL, only on a core that is allocated, out of reset and waiting
// for START, with the address and data the host sent and the data of the
// fixture; WRITE must reach exactly the tile it names and WRITE_ALL exactly the
// tiles the testbench itself knows to be waiting. START is accepted only for a
// core with a complete input for this job and a fresh set of 72 weights
// loaded after the current allocation.
//
// +HOST_GAP=N inserts N idle edges before every legal host transaction.
// +PROTOCOL_CHECK=1 adds rejected-request checks; use only as validation, not as
// the main performance result. All additional edges remain honestly counted.
// +HOST_POLICY=0 (default) is the wave barrier: load one tile per core, wait
// until every core is done, then read and release them.
// +HOST_POLICY=1 changes only the HOST's order: load whenever a core is unowned,
// otherwise read and release the oldest tile as soon as its own core is done.
//
// POSITIONS_PER_TAP is 36 for the staged sequencer and 16 for the fused one.
// Local work is counted per micro-operation because a fused clock issues several
// of them at once.
module broadcast_perf_tb #(
    parameter NUM_CORES = 1,
    parameter TILES = 4,
    parameter POSITIONS_PER_TAP = 16,
    // Clocks with at least one local micro-operation per tile; 0 = unchecked.
    parameter ISSUE_CYCLES_PER_TILE = 0,
    parameter LOCAL_ACCUM = 0
);
    localparam EXECUTES_PER_TILE = 9 * POSITIONS_PER_TAP;
    localparam XMEM_READS_PER_TILE = 9 * (8 + POSITIONS_PER_TAP);
    localparam PMEM_WRITES_PER_TILE = 9 * POSITIONS_PER_TAP + 32;
    localparam PMEM_READS_PER_TILE = 160;   // 144 tap gathers + 16 raw reads
    localparam SFU_ADDS_PER_TILE = 144;
    localparam WEIGHT_LOADS_PER_TILE = 72;
    localparam WAVES = TILES / NUM_CORES;
    localparam [2:0] OP_ALLOC = 0, OP_WRITE = 1, OP_START = 2,
                     OP_READ = 3, OP_RELEASE = 4, OP_WRITE_ALL = 5;
    localparam WEIGHT_BASE = 1024;
    localparam RESULT_BASE = 512;
    localparam NO_TILE = -1;                // tile_tag(NO_TILE) is the unused tag 0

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
    integer input_mode = 0;
    integer protocol_checks = 0;
    reg measuring = 0;
    reg intentional_gap = 0;
    reg waiting_done = 0;
    reg early_read_mode = 0;
    reg require_pmem_overlap = 0;
    integer cycles = 0;
    integer host_transactions = 0;
    integer alloc_commands = 0, write_commands = 0, start_commands = 0;
    integer read_commands = 0, release_commands = 0, write_all_commands = 0;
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
    // Payload monitor: words seen at the cores' own XMEM pins.
    integer input_words_delivered = 0, weight_words_delivered = 0;
    integer broadcast_targets = 0, peak_broadcast_targets = 0;
    integer waiting_tiles = 0;              // allocated, START not yet accepted
    reg [35:0] input_seen [0:NUM_CORES-1];
    reg [71:0] weight_seen [0:NUM_CORES-1];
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
    integer expected_groups, expected_transactions, expected_input_deliveries;
    integer local_updates = 0, overlapping_updates = 0;
    integer update_index [0:NUM_CORES-1];

    function [7:0] tile_tag;
        input integer tile;
        begin tile_tag = tile + 1; end
    endfunction

    // Read-only diagnostics used by validation mode. A local PMEM access is
    // generated by that core's RTL sequencer, not by a second TB command port.
    function other_local_activity;
        input [7:0] read_tag;
        integer core_index;
        begin
            other_local_activity = 0;
            for (core_index = 0; core_index < NUM_CORES; core_index = core_index + 1)
                if (allocated_mask[core_index] && dbg_local_cmd_valid[core_index] &&
                    dut.owner_tiles[core_index*8 +: 8] != read_tag &&
                    (LOCAL_ACCUM ? dut.local_inst[core_index*34+6] :
                     dut.local_inst[core_index*34+32 -: 2] == 2'b01))
                    other_local_activity = 1;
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
                $display("FAIL broadcast_perf_tb: %0s cycle=%0d", message, cycles);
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
                    $display("FAIL broadcast_perf_tb: relu=%0d tile=%0d pixel=%0d lane=%0d actual=%0d expected=%0d",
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

    // What each core's XMEM samples on this edge, checked against the accepted
    // host transaction and the fixture. Called before NBA, like the counters.
    task monitor_payload;
        input fire;
        reg [33:0] pin_word;
        reg [31:0] pin_data;
        integer core_index, strobes, address, owner;
        begin
            strobes = 0;
            for (core_index = 0; core_index < NUM_CORES; core_index = core_index + 1) begin
                pin_word = dut.core_inst[core_index*34 +: 34];
                pin_data = dut.core_data[core_index*32 +: 32];
                check((^pin_word[19:18]) !== 1'bx, "unknown XMEM control at a core");
                if (pin_word[19:18] == 2'b00) begin
                    strobes = strobes + 1;
                    check(fire && (host_op == OP_WRITE || host_op == OP_WRITE_ALL),
                          "XMEM write at a core without an accepted host write");
                    check(measuring, "host payload write outside the measurement window");
                    check(reset === 1'b0 && dut.core_reset_q[core_index] === 1'b0,
                          "host word presented to a core held in reset");
                    check(allocated_mask[core_index] === 1'b1 && busy_mask[core_index] === 1'b0 &&
                          done_mask[core_index] === 1'b0,
                          "host word reached a core that is not waiting for START");
                    check(pin_word[17:7] === host_addr, "core XMEM address pins differ from the host address");
                    check(pin_data === host_data, "core XMEM data pins differ from the host word");
                    address = host_addr;
                    owner = dut.owner_tiles[core_index*8 +: 8];
                    owner = owner - 1;
                    check(owner >= 0 && owner < TILES, "payload written for a tag outside the workload");
                    if (host_op == OP_WRITE)
                        check(dut.owner_tiles[core_index*8 +: 8] === host_tile,
                              "WRITE reached a core that another tile owns");
                    if (address < 36) begin
                        check(pin_data === activation[address], "activation word differs from the fixture");
                        check(input_seen[core_index][address] === 1'b0,
                              "activation word delivered twice to one tile");
                        input_seen[core_index][address] = 1'b1;
                        input_words_delivered = input_words_delivered + 1;
                    end else begin
                        check(host_op == OP_WRITE, "WRITE_ALL stored a word outside the activations");
                        check(address >= WEIGHT_BASE && address < WEIGHT_BASE + 72,
                              "host write to an unexpected XMEM address");
                        check(pin_data === weights[owner*72 + address - WEIGHT_BASE],
                              "weight word differs from the fixture of the owning tile");
                        check(weight_seen[core_index][address - WEIGHT_BASE] === 1'b0,
                              "weight word delivered twice to one tile");
                        weight_seen[core_index][address - WEIGHT_BASE] = 1'b1;
                        weight_words_delivered = weight_words_delivered + 1;
                    end
                end
            end
            if (fire && host_op == OP_WRITE)
                check(strobes == 1, "WRITE must store into exactly one core");
            if (fire && host_op == OP_WRITE_ALL) begin
                check(strobes == waiting_tiles && strobes >= 1,
                      "WRITE_ALL did not reach exactly the tiles waiting for START");
                broadcast_targets = broadcast_targets + strobes;
                if (strobes > peak_broadcast_targets)
                    peak_broadcast_targets = strobes;
            end
            if (fire && host_op == OP_ALLOC) begin
                check((^dut.free_index) !== 1'bx, "unknown core chosen for an allocation");
                // A new owner always reloads weights. Only a fully written
                // common input can survive a local reset in resident mode.
                if (input_mode != 2)
                    input_seen[dut.free_index] = 36'd0;
                update_index[dut.free_index] = 0;
                weight_seen[dut.free_index] = 72'd0;
                waiting_tiles = waiting_tiles + 1;
            end
            if (fire && host_op == OP_START) begin
                check(input_seen[dut.owner_index] === {36{1'b1}} &&
                      weight_seen[dut.owner_index] === {72{1'b1}},
                      "tile started without its 36 activation and 72 weight words");
                waiting_tiles = waiting_tiles - 1;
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
            monitor_payload(fire);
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
                            if (host_addr < 36) begin
                                check(input_mode == 0, "per-tile activation write in the WRITE_ALL input mode");
                                input_writes = input_writes + 1;
                            end else if (host_addr >= WEIGHT_BASE && host_addr < WEIGHT_BASE + 72)
                                weight_writes = weight_writes + 1;
                            else
                                check(1'b0, "benchmark writes an unexpected XMEM address");
                        end
                        OP_WRITE_ALL: begin
                            check(input_mode != 0, "WRITE_ALL used in the per-tile input mode");
                            check(host_addr < 36, "benchmark broadcasts an unexpected XMEM address");
                            write_all_commands = write_all_commands + 1;
                            input_writes = input_writes + 1;
                        end
                        OP_START: start_commands = start_commands + 1;
                        OP_READ: begin
                            read_commands = read_commands + 1;
                            if (other_local_activity(host_tile)) begin
                                if (LOCAL_ACCUM) overlapping_updates = overlapping_updates + 1;
                                else overlapping_host_read_with_local_pmem_reads =
                                    overlapping_host_read_with_local_pmem_reads + 1;
                            end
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
                        if (local_word[32:31] == 2'b00) begin
                            if (LOCAL_ACCUM) begin
                                check(local_word[6] && local_word[30:20] === update_index[core_index],
                                      "local accumulator expects one ordered address per pop");
                                update_index[core_index] = update_index[core_index] + 1;
                                local_updates = local_updates + 1;
                            end else pmem_writes = pmem_writes + 1;
                        end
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
            // target an edge where another core reads PMEM or updates its accumulator.
            // This adds counted idle clocks, never bypasses host handshaking.
            timeout = 0;
            if (require_pmem_overlap) begin
                while (!other_local_activity(tile_tag(tile)) && timeout < 20000) begin
                    host_valid = 1'b0;
                    wait_edge;
                    timeout = timeout + 1;
                    @(negedge clk);
                end
                check(other_local_activity(tile_tag(tile)),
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

    // INPUT_MODE=0. ALLOC, 36 activation words, 72 weight words and START for
    // one tile, exactly as in fused_perf_tb.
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

    // INPUT_MODE=1. ALLOC for `count` tiles, the 36 activation words once for
    // all of them, then 72 weight words and START for each tile.
    task load_group;
        input integer first_tile;
        input integer count;
        integer slot, index;
        begin
            for (slot = 0; slot < count; slot = slot + 1) begin
                send_host(OP_ALLOC, first_tile + slot, 0, 0);
                if (protocol_mode) begin
                    // This clock is the new core's registered allocation
                    // reset. A broadcast accepted now would skip that core.
                    reject_host(OP_WRITE_ALL, NO_TILE, 0);
                    // The reset pulse is over: these check ownership and
                    // completion, not reset gating.
                    reject_host(OP_ALLOC, first_tile + slot, 0);
                    reject_host(OP_READ, first_tile + slot, RESULT_BASE);
                end
            end
            if (protocol_mode) begin
                // Only the 36 activation words can be broadcast.
                reject_host(OP_WRITE_ALL, NO_TILE, 36);
                reject_host(OP_WRITE_ALL, NO_TILE, RESULT_BASE);
                reject_host(OP_WRITE_ALL, NO_TILE, WEIGHT_BASE);
            end
            if (input_mode != 2 || first_tile == 0) begin
                for (index = 0; index < 36; index = index + 1)
                    send_host(OP_WRITE_ALL, NO_TILE, index, activation[index]);
            end
            for (slot = 0; slot < count; slot = slot + 1) begin
                for (index = 0; index < 72; index = index + 1)
                    send_host(OP_WRITE, first_tile + slot, WEIGHT_BASE + index,
                              weights[(first_tile+slot)*72+index]);
                send_host(OP_START, first_tile + slot, 0, 0);
                if (protocol_mode) begin
                    reject_host(OP_WRITE, first_tile + slot, 0);
                    reject_host(OP_READ, first_tile + slot, RESULT_BASE);
                    reject_host(OP_START, first_tile + slot, 0);
                    reject_host(OP_RELEASE, first_tile + slot, 0);
                end
            end
            if (protocol_mode) begin
                // Every owned core has started (or already completed): there
                // is no tile left that a broadcast could legally reach.
                check(waiting_tiles == 0, "a loaded group still has a tile waiting for START");
                reject_host(OP_WRITE_ALL, NO_TILE, 0);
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
            if (input_mode == 0) begin
                for (slot = 0; slot < NUM_CORES; slot = slot + 1)
                    load_tile(first_tile + slot);
            end else begin
                load_group(first_tile, NUM_CORES);
            end
            check(allocated_mask === {NUM_CORES{1'b1}}, "wave does not own every core");
            if (protocol_mode)
                reject_host(OP_ALLOC, 249, 0);
            if (protocol_mode && NUM_CORES > 1) begin
                // Exercise response isolation while another core is still
                // performing internal reads or local updates. These are the first tile's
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

    // HOST_POLICY=1: the same work without the barrier. Tiles are loaded and
    // collected in index order; a finished core is refilled as soon as its tile
    // has been read and released, while the other cores keep computing.
    task run_stream;
        integer next_load, next_collect, count;
        begin
            next_load = 0;
            next_collect = 0;
            while (next_collect < TILES) begin
                if (next_load < TILES && next_load - next_collect < NUM_CORES) begin
                    if (input_mode == 0) begin
                        load_tile(next_load);
                        next_load = next_load + 1;
                    end else begin
                        // Every tile that has a free core right now: all
                        // cores at the start, one refilled core afterwards.
                        count = NUM_CORES - (next_load - next_collect);
                        if (count > TILES - next_load)
                            count = TILES - next_load;
                        load_group(next_load, count);
                        next_load = next_load + count;
                    end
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
        check(TILES == 4 || TILES == 8 || TILES == 64, "TILES must be 4, 8 or 64");
        check(TILES % NUM_CORES == 0, "only complete waves are supported");
        check(POSITIONS_PER_TAP == 16 || POSITIONS_PER_TAP == 36, "POSITIONS_PER_TAP must be 16 or 36");
        check(ISSUE_CYCLES_PER_TILE >= 0, "ISSUE_CYCLES_PER_TILE must not be negative");
        if ($value$plusargs("HOST_GAP=%d", host_gap)) begin end
        if ($value$plusargs("PROTOCOL_CHECK=%d", protocol_mode)) begin end
        if ($value$plusargs("HOST_POLICY=%d", host_policy)) begin end
        if ($value$plusargs("INPUT_MODE=%d", input_mode)) begin end
        check(host_gap >= 0 && host_gap <= 16, "HOST_GAP must be in 0..16");
        check(protocol_mode == 0 || protocol_mode == 1, "PROTOCOL_CHECK must be 0 or 1");
        check(host_policy == 0 || host_policy == 1, "HOST_POLICY must be 0 or 1");
        check(input_mode >= 0 && input_mode <= 2, "INPUT_MODE must be 0, 1 or 2");
        check(!(host_policy != 0 && protocol_mode != 0),
              "PROTOCOL_CHECK scenarios are defined for the wave barrier only");
        if (!$value$plusargs("VECTOR_DIR=%s", vector_dir) || !$value$plusargs("OUTPUT_DIR=%s", output_dir)) begin
            $display("FAIL broadcast_perf_tb: provide VECTOR_DIR and OUTPUT_DIR");
            $finish_and_return(1);
        end
        for (initial_index = 0; initial_index < NUM_CORES; initial_index = initial_index + 1) begin
            core_busy[initial_index] = 0;
            core_array_busy[initial_index] = 0;
            core_allocated[initial_index] = 0;
            core_commands[initial_index] = 0;
            core_execute[initial_index] = 0;
            input_seen[initial_index] = 36'd0;
            weight_seen[initial_index] = 72'd0;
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
            if (input_mode != 0) begin
                reject_host(3'd6, 249, 0);
                reject_host(OP_WRITE_ALL, NO_TILE, 0); // No tile is allocated yet.
            end
        end
        measuring = 1;
        if (host_policy == 0) begin
            for (wave = 0; wave < WAVES; wave = wave + 1)
                run_wave(wave*NUM_CORES);
        end else begin
            run_stream;
        end
        measuring = 0;
        if (protocol_mode && input_mode != 0)
            reject_host(OP_WRITE_ALL, NO_TILE, 0); // Every tile has been released.
        $fclose(raw_file);
        $fclose(relu_file);

        // Activation words reach the cores in groups when they are broadcast:
        // once per job, once per wave, or once per fill.
        if (input_mode == 0)
            expected_groups = 0;
        else if (input_mode == 2)
            expected_groups = 1;
        else if (host_policy == 0)
            expected_groups = WAVES;
        else
            expected_groups = TILES - NUM_CORES + 1;
        expected_transactions = (input_mode == 0) ? TILES*127 : TILES*91 + 36*expected_groups;
        check(host_transactions == expected_transactions, "host transaction count changed");
        check(alloc_commands == TILES && start_commands == TILES && release_commands == TILES,
              "lifecycle/start transaction count changed");
        check(write_all_commands == 36*expected_groups && weight_writes == TILES*72 &&
              input_writes == ((input_mode == 0) ? TILES*36 : write_all_commands) &&
              write_commands == weight_writes + input_writes - write_all_commands,
              "input/weight write count changed");
        expected_input_deliveries = ((input_mode == 2) ? NUM_CORES : TILES)*36;
        check(input_words_delivered == expected_input_deliveries && weight_words_delivered == TILES*72 && waiting_tiles == 0,
              "a tile did not receive exactly its own activation and weight words");
        check(broadcast_targets == ((input_mode == 0) ? 0 : expected_input_deliveries) &&
              peak_broadcast_targets == ((input_mode == 0) ? 0 : NUM_CORES),
              "broadcast fan-out differs from the tiles it had to reach");
        check(read_commands == TILES*16 && responses == read_commands, "host output response count changed");
        check(cycles == host_transactions + idle_cycles, "host/idle cycle accounting mismatch");
        check(host_gap_cycles == host_transactions*host_gap, "injected host gaps were not counted");
        // The mathematical workload fixes every micro-operation count. Only
        // the number of clocks they are packed into depends on the sequencer.
        check(execute_commands == TILES*EXECUTES_PER_TILE, "execute count differs from the fixed workload");
        check(xmem_reads == TILES*XMEM_READS_PER_TILE && l0_pushes == xmem_reads,
              "operand read/push count differs from the fixed workload");
        check(weight_loads == TILES*WEIGHT_LOADS_PER_TILE, "weight-load count differs from the fixed workload");
        check(ofifo_pops == execute_commands, "every launched vector must leave the OFIFO exactly once");
        if (LOCAL_ACCUM) begin
            check(local_updates == TILES*144 && pmem_writes == 0 && pmem_reads == 0 &&
                  sfu_adds == 0 && sfu_clears == 0 && sfu_relus == 0,
                  "expected one local update per pop and no SFU replay");
            $display("LOCAL_ACCUM_RESULT updates=%0d concurrent_reads=%0d", local_updates, overlapping_updates);
        end else begin
            check(pmem_writes == TILES*PMEM_WRITES_PER_TILE && pmem_reads == TILES*PMEM_READS_PER_TILE,
                  "local PMEM access count differs from the fixed workload");
            check(sfu_adds == TILES*SFU_ADDS_PER_TILE && sfu_clears == TILES*16 && sfu_relus == TILES*16,
                  "SFU operation count differs from the fixed workload");
        end
        if (ISSUE_CYCLES_PER_TILE != 0)
            check(local_commands == TILES*ISSUE_CYCLES_PER_TILE,
                  "local issue clocks differ from the pinned schedule");
        check(raw_lanes == TILES*128 && relu_lanes == raw_lanes, "output lane count mismatch");
        check(peak_local_issue <= NUM_CORES && peak_local_issue >= 1, "invalid peak local issue count");
        if (NUM_CORES == 1)
            check(multi_local_issue_cycles == 0, "single core claims concurrent local issue");
        if (protocol_mode && NUM_CORES > 1) begin
            check((LOCAL_ACCUM ? overlapping_updates : overlapping_host_read_with_local_pmem_reads) >= WAVES,
                  "validation did not observe concurrent host and local accesses");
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
        $display("BCAST_PERF_RESULT cores=%0d tiles=%0d waves=%0d cycles=%0d host_transactions=%0d alloc_commands=%0d write_commands=%0d input_writes=%0d weight_writes=%0d start_commands=%0d read_commands=%0d release_commands=%0d idle_cycles=%0d host_backpressure_cycles=%0d host_gap_cycles=%0d wait_done_cycles=%0d responses=%0d raw_lanes=%0d relu_lanes=%0d local_commands=%0d execute_commands=%0d busy_core_cycles=%0d array_busy_core_cycles=%0d allocated_core_cycles=%0d any_local_issue_cycles=%0d multi_local_issue_cycles=%0d all_local_issue_cycles=%0d peak_local_issue=%0d host_gap=%0d protocol_checks=%0d overlapping_host_read_with_local_pmem_reads=%0d early_read_commands=%0d host_policy=%0d positions_per_tap=%0d issue_cycles_per_tile=%0d xmem_reads=%0d l0_pushes=%0d weight_loads=%0d ofifo_pops=%0d pmem_writes=%0d pmem_reads=%0d sfu_adds=%0d sfu_clears=%0d sfu_relus=%0d input_mode=%0d write_all_commands=%0d input_words_delivered=%0d weight_words_delivered=%0d broadcast_targets=%0d peak_broadcast_targets=%0d",
                 NUM_CORES,TILES,WAVES,cycles,host_transactions,alloc_commands,write_commands,input_writes,
                 weight_writes,start_commands,read_commands,release_commands,idle_cycles,host_backpressure_cycles,
                 host_gap_cycles,wait_done_cycles,responses,raw_lanes,relu_lanes,local_commands,execute_commands,
                 busy_core_cycles,array_busy_core_cycles,allocated_core_cycles,any_local_issue_cycles,
                 multi_local_issue_cycles,all_local_issue_cycles,peak_local_issue,host_gap,protocol_checks,
                 overlapping_host_read_with_local_pmem_reads,early_read_commands,host_policy,
                 POSITIONS_PER_TAP,ISSUE_CYCLES_PER_TILE,xmem_reads,l0_pushes,weight_loads,ofifo_pops,
                 pmem_writes,pmem_reads,sfu_adds,sfu_clears,sfu_relus,input_mode,write_all_commands,
                 input_words_delivered,weight_words_delivered,broadcast_targets,peak_broadcast_targets);
        for (initial_index = 0; initial_index < NUM_CORES; initial_index = initial_index + 1)
            $display("BCAST_PERF_CORE core=%0d busy_cycles=%0d array_busy_cycles=%0d allocated_cycles=%0d local_commands=%0d execute_commands=%0d phase_other=%0d phase_weight=%0d phase_activation=%0d phase_execute=%0d phase_store=%0d phase_sfu=%0d",
                     initial_index,core_busy[initial_index],core_array_busy[initial_index],core_allocated[initial_index],
                     core_commands[initial_index],core_execute[initial_index],
                     core_phase[initial_index*6+0],core_phase[initial_index*6+1],core_phase[initial_index*6+2],
                     core_phase[initial_index*6+3],core_phase[initial_index*6+4],core_phase[initial_index*6+5]);
        $display("PASS broadcast_perf_tb");
        $finish_and_return(0);
    end

    initial begin
        #5000000;
        $display("FAIL broadcast_perf_tb: watchdog timeout");
        $finish_and_return(1);
    end
endmodule

`default_nettype wire
