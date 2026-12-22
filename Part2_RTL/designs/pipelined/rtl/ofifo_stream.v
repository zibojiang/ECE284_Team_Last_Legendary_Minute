`timescale 1ns/1ps
// Part6 Alpha2: output FIFO with per-column deskew for the streaming array.
// Column c of a vector leaves the array c cycles after column 0, so lane c is
// delayed by (7-c) register stages; all eight lanes are then aligned with
// column 7 and one complete vector is pushed per cycle (col_valid[7]).
// Lanes are kept LANE_W (= psum_bw) bits wide. At the default 32 the signed-32
// array lanes are kept whole; a smaller psum_bw truncates them here, which gives
// the same psum SRAM contents as the baseline's truncation at the SRAM write
// (docs/overnight/2026-11-02/PART3_DESIGN.md section 6).
// FIFO: 2^DEPTH_LOG2 entries, shift style: entry 0 is always the head, so
// front_data comes straight from a register (no read multiplexer on the
// corelet -> pmem_d output path). A pop shifts the entries toward the head.
// A push is accepted when not full or when a pop happens at the same edge (the
// array cannot stall; an overflow drops the vector and is reported in
// simulation). Pop on empty is ignored.
// The deskew registers have a synchronous reset: deterministic contents and
// they stay flip-flops (Quartus would otherwise map the longer delay lines into
// M9K shift-tap RAM, which the baseline does not use).
// Plain Verilog-2001.
module ofifo_stream #(
    parameter integer LANE_W = 32,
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
                always @(posedge clk)
                    if (rst) q <= {LANE_W{1'b0}};
                    else q <= col_data[32*c +: LANE_W];
                assign aligned[LANE_W*c +: LANE_W] = q;
            end else begin: g_dn
                reg [LANE_W*D-1:0] q;   // newest in [LANE_W-1:0]
                always @(posedge clk)
                    if (rst) q <= {(LANE_W*D){1'b0}};
                    else q <= {q[LANE_W*(D-1)-1:0], col_data[32*c +: LANE_W]};
                assign aligned[LANE_W*c +: LANE_W] = q[LANE_W*D-1 -: LANE_W];
            end
        end
    endgenerate
    wire push = col_valid[7];

    // ---- FIFO (shift style, entry 0 = head) ----
    localparam integer VW = 8*LANE_W;
    reg [DEPTH*VW-1:0] st;                      // entry e = st[e*VW +: VW]
    wire [(DEPTH+1)*VW-1:0] chain = {aligned, st};
    assign front_data = st[VW-1:0];
    assign full  = (count == DEPTH);
    assign empty = (count == 0);
    wire pop_ok  = pop && !empty;
    wire push_ok = push && (!full || pop_ok);
    integer e;
    always @(posedge clk) begin
        if (rst) begin
            count <= {(DEPTH_LOG2+1){1'b0}};
        end else begin
            for (e=0; e<DEPTH; e=e+1) begin
                if (pop_ok) begin
                    if (push_ok && count == e+1) st[e*VW +: VW] <= aligned;   // new tail after the shift
                    else st[e*VW +: VW] <= chain[(e+1)*VW +: VW];              // shift toward the head
                end else if (push_ok && count == e)
                    st[e*VW +: VW] <= aligned;
            end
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
