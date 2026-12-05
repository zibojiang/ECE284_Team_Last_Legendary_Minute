`timescale 1ns/1ps
// Part6 Alpha2: output FIFO with per-column deskew for the streaming array.
// Column c of a vector leaves the array c cycles after column 0, so lane c is
// delayed by (7-c) register stages; all eight lanes are then aligned with
// column 7 and one complete vector is pushed per cycle (col_valid[7]).
// Lanes are kept LANE_W (= psum_bw) bits wide: the baseline truncates the
// signed-32 array lanes to psum_bw at the psum SRAM write, so truncating here
// gives the same psum SRAM contents (lossless for this layer, see
// docs/overnight/2026-11-02/PART3_DESIGN.md section 6).
// FIFO: 2^DEPTH_LOG2 entries; a push is accepted when not full or when a pop
// happens at the same edge (the array cannot stall; an overflow drops the
// vector and is reported in simulation). Pop on empty is ignored.
// Plain Verilog-2001.
module course_ofifo_stream #(
    parameter integer LANE_W = 16,
    parameter integer DEPTH_LOG2 = 2
) (
    input wire clk, rst,
    input wire [7:0] col_valid,
    input wire [255:0] col_data,
    input wire pop,
    output wire [8*LANE_W-1:0] front_data,
    output wire full, empty,
    output reg [DEPTH_LOG2:0] count
);
    localparam integer DEPTH = 1 << DEPTH_LOG2;

    // ---- deskew ----
    wire [8*LANE_W-1:0] aligned;
    genvar c;
    generate
        for (c=0; c<8; c=c+1) begin: deskew
            localparam integer D = 7 - c;
            if (D == 0) begin: g_direct
                assign aligned[LANE_W*c +: LANE_W] = col_data[32*c +: LANE_W];
            end else if (D == 1) begin: g_d1
                reg [LANE_W-1:0] q;
                always @(posedge clk) q <= col_data[32*c +: LANE_W];
                assign aligned[LANE_W*c +: LANE_W] = q;
            end else begin: g_dn
                reg [LANE_W*D-1:0] q;   // newest in [LANE_W-1:0]
                always @(posedge clk) q <= {q[LANE_W*(D-1)-1:0], col_data[32*c +: LANE_W]};
                assign aligned[LANE_W*c +: LANE_W] = q[LANE_W*D-1 -: LANE_W];
            end
        end
    endgenerate
    wire push = col_valid[7];

    // ---- FIFO ----
    reg [8*LANE_W-1:0] storage [0:DEPTH-1];
    reg [DEPTH_LOG2-1:0] read_ptr, write_ptr;
    assign front_data = storage[read_ptr];
    assign full  = (count == DEPTH);
    assign empty = (count == 0);
    wire pop_ok  = pop && !empty;
    wire push_ok = push && (!full || pop_ok);
    always @(posedge clk) begin
        if (rst) begin
            read_ptr <= {DEPTH_LOG2{1'b0}};
            write_ptr <= {DEPTH_LOG2{1'b0}};
            count <= {(DEPTH_LOG2+1){1'b0}};
        end else begin
            if (push_ok) begin
                storage[write_ptr] <= aligned;
                write_ptr <= write_ptr + 1'b1;
            end
            if (pop_ok) read_ptr <= read_ptr + 1'b1;
            case ({push_ok, pop_ok})
                2'b10: count <= count + 1'b1;
                2'b01: count <= count - 1'b1;
                default: count <= count;
            endcase
        end
    end
    // synthesis translate_off
    always @(posedge clk)
        if (!rst && push && !push_ok)
            $display("OFIFO_STREAM_OVERFLOW time=%0t (vector dropped)", $time);
    // synthesis translate_on
endmodule
