`timescale 1ns/1ps
`default_nettype none

// One packed_weights cluster between two 64-bit AXI4-Streams, so that a single
// AXI DMA can serve CORES cores. The cluster RTL is used unchanged.
//
// Input packet:
//   18 beats            activation words 0..35, two per beat, lower word first
//   36 beats per tile   {word[2p+1], word[2p]} for p = 0..35, tiles in order
// With `resident` set the packet ends after the first 18 beats and the cores
// reuse the weights of an earlier run. TLAST must be on the final beat.
//
// Output packet: 16 rows per tile, tiles in order. A 256-bit row leaves as four
// beats, lowest 64 bits first. TLAST is on the final beat of the run.
//
// The host commands and their order are those of multiport_tb.v:
//   ALLOC for every core, 36 WRITE_ALL, then 36 WRITE and START for every core,
//   then for each tile in order 16 READ and RELEASE, followed by ALLOC, 36 WRITE
//   and START for the next waiting tile, which takes over the free core.
// The order is fixed, so READ is presented before its tile is done. The wrapper
// accepts it in the first cycle in which the result exists.
//
// Tags are 1..tiles in tile order. `tiles` must be a multiple of CORES and at
// most 64. The round-robin allocation is then back at core 0 after every run,
// and each tile finds its own weights again. `reset` forgets the weights.
//
// error is sticky until the next start or reset:
//   [0] a core reported an error           [2] a command waited 1,023 cycles,
//   [1] TLAST on the wrong input beat          for example START without weights
//   [3] unusable tile count, run not started
// After errors 0..2 reset the cluster and the DMA before the next run.
module cluster_stream #(
    parameter CORES = 4,                // 4 or 8
    parameter INPUT_BEATS = 512,        // powers of two
    parameter RESULT_ROWS = 512
) (
    input  wire        clk,
    input  wire        reset,
    input  wire        start,           // one cycle, ignored while busy
    input  wire        resident,        // sampled with start
    input  wire [6:0]  tiles,           // sampled with start
    output reg         busy,
    output reg         done,            // until the next start
    output reg  [3:0]  error,
    output reg         released,        // one cycle after the last RELEASE
    output reg         streamed,        // one cycle after the last output beat
    output reg         starved,         // the next command lacks its input beat
    output reg         blocked,         // an output beat is not accepted

    input  wire [63:0] s_axis_tdata,
    input  wire        s_axis_tvalid,
    output wire        s_axis_tready,
    input  wire        s_axis_tlast,

    output reg  [63:0] m_axis_tdata,
    output reg         m_axis_tvalid,
    input  wire        m_axis_tready,
    output reg         m_axis_tlast
);
    localparam CORE_W = $clog2(CORES);
    localparam ROW_W = $clog2(RESULT_ROWS);
    localparam [2:0] OP_ALLOC=0, OP_WRITE=1, OP_START=2, OP_READ=3, OP_RELEASE=4,
                     OP_WRITE_ALL=5;
    localparam [3:0] IDLE=0, ALLOC_ALL=1, INPUT=2, WEIGHT=3, LAUNCH=4,
                     RESULT=5, FREE=6, REFILL=7, FINISH=8;

    // ---------------------------------------------------------------- input
    // The FIFO accepts beats before start, so the DMA can run ahead.
    wire input_full, beat_valid, beat_last, beat_take;
    wire [63:0] beat;
    assign s_axis_tready = !input_full && !reset;
    block_fifo #(.WIDTH(65), .DEPTH(INPUT_BEATS)) input_fifo (
        .clk(clk), .reset(reset),
        .push(s_axis_tvalid && s_axis_tready), .din({s_axis_tlast, s_axis_tdata}),
        .full(input_full), .valid(beat_valid), .dout({beat_last, beat}),
        .pop(beat_take), .fetch()
    );

    // ---------------------------------------------------- command generator
    reg [3:0] state;
    reg resident_q;
    reg [6:0] tiles_q;
    reg [6:0] load_tag;                 // tile being allocated, loaded, started
    reg [6:0] read_tag;                 // tile being read and released
    reg [5:0] index;                    // word, pair or row within a burst
    reg all_released, all_streamed;

    // Every READ reserves a row until that row leaves the result RAM. Rows can
    // therefore always be stored, although responses cannot be stalled.
    reg [ROW_W:0] reserved;
    wire room = !reserved[ROW_W];
    wire row_fetch;

    reg gen_valid;
    reg [2:0] gen_op;
    reg [6:0] gen_tag;
    reg [10:0] gen_addr;
    always @* begin
        gen_valid = 1'b1;
        gen_op = OP_ALLOC;
        gen_tag = load_tag;
        gen_addr = {5'd0, index};
        case (state)
            ALLOC_ALL, REFILL: gen_op = OP_ALLOC;
            INPUT: begin
                gen_op = OP_WRITE_ALL;
                gen_valid = beat_valid;
            end
            WEIGHT: begin
                gen_op = OP_WRITE;
                gen_valid = beat_valid;
                gen_addr = {4'b1000, index, 1'b0};
            end
            LAUNCH: gen_op = OP_START;
            RESULT: begin
                gen_op = OP_READ;
                gen_valid = room;
                gen_tag = read_tag;
                gen_addr = {7'b0100000, index[3:0]};
            end
            FREE: begin
                gen_op = OP_RELEASE;
                gen_tag = read_tag;
            end
            default: gen_valid = 1'b0;
        endcase
    end
    wire upper_word = (state == INPUT) && index[0];
    wire [63:0] gen_data = {beat[63:32], upper_word ? beat[63:32] : beat[31:0]};
    wire load_done = load_tag == tiles_q;
    wire read_done = read_tag == tiles_q;
    wire gen_final = (state == FREE) && read_done;
    wire burst_end = (state == RESULT) ? (index[3:0] == 4'd15) : (index == 6'd35);

    // ------------------------------------------------------------ host port
    // host_* are registers. host_ready is combinational in the wrapper, so it
    // only enables these registers. While the port is stalled the generator
    // moves one more command into the park register and then sees it occupied.
    reg host_valid, host_final, park_valid, park_final;
    reg [2:0] host_op, park_op;
    reg [6:0] host_tag, park_tag;
    reg [10:0] host_addr, park_addr;
    reg [63:0] host_data, park_data;
    wire host_ready;
    wire host_go = !host_valid || host_ready;
    wire step = gen_valid && !park_valid;

    always @(posedge clk) begin
        if (!park_valid) begin
            park_op <= gen_op;
            park_tag <= gen_tag;
            park_addr <= gen_addr;
            park_data <= gen_data;
            park_final <= gen_final;
        end
        if (host_go) begin
            host_op <= park_valid ? park_op : gen_op;
            host_tag <= park_valid ? park_tag : gen_tag;
            host_addr <= park_valid ? park_addr : gen_addr;
            host_data <= park_valid ? park_data : gen_data;
            host_final <= park_valid ? park_final : gen_final;
        end
        if (reset) begin
            host_valid <= 1'b0;
            park_valid <= 1'b0;
        end else if (host_go) begin
            host_valid <= park_valid || gen_valid;
            park_valid <= 1'b0;
        end else if (!park_valid) begin
            park_valid <= gen_valid;
        end
    end

    // ------------------------------------------------------------- sequence
    assign beat_take = step && (state == WEIGHT || upper_word);
    wire last_beat = (index == 6'd35) &&
                     (resident_q ? (state == INPUT) : (state == WEIGHT && load_done));
    wire tiles_bad = (tiles[CORE_W-1:0] != 0) || (tiles == 0) || (tiles > 7'd64);
    wire [CORES-1:0] error_mask;
    reg accepted;
    reg [9:0] waited;

    always @(posedge clk) begin
        if (reset) begin
            state <= IDLE;
            busy <= 1'b0;
            done <= 1'b0;
            error <= 4'd0;
            released <= 1'b0;
            starved <= 1'b0;
            all_released <= 1'b0;
            all_streamed <= 1'b0;
            accepted <= 1'b0;
            waited <= 0;
            resident_q <= 1'b0;
            tiles_q <= 0;
            load_tag <= 7'd1;
            read_tag <= 7'd1;
            index <= 0;
            reserved <= 0;
        end else begin
            accepted <= host_valid && host_ready;
            released <= host_valid && host_ready && host_final;
            starved <= (state == INPUT || state == WEIGHT) && !beat_valid && !park_valid;
            waited <= (host_valid && !accepted) ? waited + 1'b1 : 10'd0;
            if (released)
                all_released <= 1'b1;
            if (streamed)
                all_streamed <= 1'b1;

            if ((step && state == RESULT) && !row_fetch)
                reserved <= reserved + 1'b1;
            else if (!(step && state == RESULT) && row_fetch)
                reserved <= reserved - 1'b1;

            if (state == IDLE) begin
                if (start) begin
                    done <= 1'b0;
                    error <= {tiles_bad, 3'b000};
                    busy <= !tiles_bad;
                    resident_q <= resident;
                    tiles_q <= tiles;
                    load_tag <= 7'd1;
                    read_tag <= 7'd1;
                    index <= 0;
                    all_released <= 1'b0;
                    all_streamed <= 1'b0;
                    if (!tiles_bad)
                        state <= ALLOC_ALL;
                end
            end else if (state == FINISH) begin
                if (all_released && all_streamed) begin
                    busy <= 1'b0;
                    done <= 1'b1;
                    state <= IDLE;
                end
            end else if (step) begin
                case (state)
                    ALLOC_ALL: begin
                        if (load_tag == CORES) begin
                            load_tag <= 7'd1;
                            state <= INPUT;
                        end else load_tag <= load_tag + 1'b1;
                    end
                    INPUT, WEIGHT, RESULT: begin
                        index <= burst_end ? 6'd0 : index + 1'b1;
                        if (burst_end) begin
                            if (state == RESULT)
                                state <= FREE;
                            else if (state == WEIGHT || resident_q)
                                state <= LAUNCH;
                            else
                                state <= WEIGHT;
                        end
                    end
                    LAUNCH: begin
                        // Tags below CORES belong to the first wave, in which
                        // all cores are loaded before the first result.
                        if (load_tag < CORES) begin
                            load_tag <= load_tag + 1'b1;
                            state <= resident_q ? LAUNCH : WEIGHT;
                        end else state <= RESULT;
                    end
                    FREE: begin
                        read_tag <= read_tag + 1'b1;
                        if (!load_done) begin
                            load_tag <= load_tag + 1'b1;
                            state <= REFILL;
                        end else state <= read_done ? FINISH : RESULT;
                    end
                    REFILL: state <= resident_q ? LAUNCH : WEIGHT;
                    default: state <= IDLE;
                endcase
            end

            if (|error_mask)
                error[0] <= 1'b1;
            if (beat_take && beat_last != last_beat)
                error[1] <= 1'b1;
            if (&waited)
                error[2] <= 1'b1;
        end
    end

    // -------------------------------------------------------------- cluster
    wire rsp_valid;
    wire [255:0] rsp_data;
    autonomous_multicore #(.NUM_CORES(CORES), .RAW_OUTPUT(0)) cores (
        .clk(clk), .reset(reset),
        .host_valid(host_valid), .host_ready(host_ready), .host_op(host_op),
        .host_tile({1'b0, host_tag}), .host_addr(host_addr), .host_data(host_data),
        .rsp_valid(rsp_valid), .rsp_tile(), .rsp_addr(), .rsp_data(rsp_data),
        .allocated_mask(), .busy_mask(), .done_mask(), .error_mask(error_mask),
        .array_busy_mask(), .dbg_raw_valid(), .dbg_raw_pixel(), .dbg_raw_data(),
        .dbg_raw_tile(), .dbg_local_cmd_valid(), .dbg_execute(), .dbg_phase()
    );

    // --------------------------------------------------------------- output
    // Responses arrive in READ order. One register stage separates the core
    // read multiplexer from the block RAM.
    reg row_push;
    reg [255:0] row_in;
    always @(posedge clk) begin
        row_push <= rsp_valid && !reset;
        row_in <= rsp_data;
    end

    wire row_valid;
    wire [255:0] row;
    reg [1:0] quarter;
    reg [10:0] rows_left;
    wire beat_load = row_valid && (!m_axis_tvalid || m_axis_tready);
    wire row_pop = beat_load && (quarter == 2'd3);
    block_fifo #(.WIDTH(256), .DEPTH(RESULT_ROWS)) result_fifo (
        .clk(clk), .reset(reset), .push(row_push), .din(row_in), .full(),
        .valid(row_valid), .dout(row), .pop(row_pop), .fetch(row_fetch)
    );

    always @(posedge clk) begin
        if (beat_load) begin
            m_axis_tdata <= row[quarter*64 +: 64];
            m_axis_tlast <= (quarter == 2'd3) && (rows_left == 11'd1);
        end
        if (reset) begin
            m_axis_tvalid <= 1'b0;
            streamed <= 1'b0;
            blocked <= 1'b0;
            quarter <= 2'd0;
            rows_left <= 0;
        end else begin
            streamed <= m_axis_tvalid && m_axis_tready && m_axis_tlast;
            blocked <= m_axis_tvalid && !m_axis_tready;
            if (beat_load)
                m_axis_tvalid <= 1'b1;
            else if (m_axis_tready)
                m_axis_tvalid <= 1'b0;
            if (beat_load)
                quarter <= quarter + 1'b1;
            if (state == IDLE && start)
                rows_left <= {tiles, 4'd0};
            else if (row_pop)
                rows_left <= rows_left - 1'b1;
        end
    end

    // synthesis translate_off
    initial if (CORES != 4 && CORES != 8) begin
        $display("ERROR: cluster_stream supports 4 or 8 cores");
        $finish;
    end
    // synthesis translate_on
endmodule

`default_nettype wire
