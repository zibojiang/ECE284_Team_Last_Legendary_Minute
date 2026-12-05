`timescale 1ns/1ps
`default_nettype none

// Output-stationary systolic array.
//
// Row r holds one output pixel and column c one output channel, so tile (r,c)
// accumulates the complete partial sum of that pixel and channel. One execute
// token is one term of the convolution sum, i.e. one (kernel position, input
// channel) pair: in_act[r*BW +: BW] is the activation that output pixel r
// needs for that term and in_weight[c*BW +: BW] is the weight of output
// channel c for the same term. Activations travel east, weights travel south,
// and partial sums stay where they are.
//
// Row r of in_act is delayed r cycles and column c of in_weight is delayed c
// cycles, so both operands of a token presented in cycle t reach tile (r,c)
// in cycle t+r+c. The last accumulator is updated ROWS+COLS-1 edges after the
// token is presented; busy stays high until then. Bubbles are supported.
//
// in_shift moves every accumulator one row south and loads zero into row 0.
// During a shift cycle out_data[c*PSUM_W +: PSUM_W] is the bottom row, so
// ROWS consecutive shifts present rows ROWS-1 down to 0 and leave the array
// cleared for the next tile. The caller shifts only while busy is low.
module os_mac_array #(
    parameter BW = 4,
    parameter PSUM_W = 32,
    parameter ROWS = 8,
    parameter COLS = 8
) (
    input  wire                      clk,
    input  wire                      reset,
    input  wire [ROWS*BW-1:0]        in_act,
    input  wire [COLS*BW-1:0]        in_weight,
    input  wire                      in_valid,
    input  wire                      in_shift,
    output wire [COLS*PSUM_W-1:0]    out_data,
    output wire                      busy
);
    // Flattened buses remain compatible with Verilog-2005. Horizontal buses
    // include a west boundary per row; vertical buses include a north boundary.
    wire [ROWS*(COLS+1)*BW-1:0] east_data;
    wire [ROWS*(COLS+1)-1:0] east_valid;
    wire [(ROWS+1)*COLS*BW-1:0] south_weight;
    wire [(ROWS+1)*COLS*PSUM_W-1:0] south_psum;
    wire [ROWS*COLS-1:0] tile_busy;
    wire [ROWS-1:0] skew_busy;

    // Including the presented input prevents a false idle indication on the
    // very cycle a new token is offered. Weight skew stages need no valid of
    // their own: a weight is used only where its token arrives.
    assign busy = in_valid | (|skew_busy) | (|tile_busy);

    genvar r;
    genvar c;
    generate
        for (c = 0; c < COLS; c = c + 1) begin : g_north
            // Zero enters the top row during a shift.
            assign south_psum[c*PSUM_W +: PSUM_W] = {PSUM_W{1'b0}};
            assign out_data[c*PSUM_W +: PSUM_W] =
                south_psum[(ROWS*COLS+c)*PSUM_W +: PSUM_W];
            if (c == 0) begin : g_unskewed
                assign south_weight[c*BW +: BW] = in_weight[c*BW +: BW];
            end else begin : g_skewed
                reg [BW-1:0] weight_q [0:c-1];
                integer stage;

                assign south_weight[c*BW +: BW] = weight_q[c-1];

                always @(posedge clk) begin
                    if (reset) begin
                        for (stage = 0; stage < c; stage = stage + 1)
                            weight_q[stage] <= {BW{1'b0}};
                    end else begin
                        weight_q[0] <= in_weight[c*BW +: BW];
                        for (stage = 1; stage < c; stage = stage + 1)
                            weight_q[stage] <= weight_q[stage-1];
                    end
                end
            end
        end

        for (r = 0; r < ROWS; r = r + 1) begin : g_row
            localparam WEST = r*(COLS+1);
            if (r == 0) begin : g_unskewed
                assign east_data[WEST*BW +: BW] = in_act[r*BW +: BW];
                assign east_valid[WEST] = in_valid;
                assign skew_busy[r] = 1'b0;
            end else begin : g_skewed
                reg [BW-1:0] data_q [0:r-1];
                reg [r-1:0] valid_q;
                integer stage;

                assign east_data[WEST*BW +: BW] = data_q[r-1];
                assign east_valid[WEST] = valid_q[r-1];
                assign skew_busy[r] = |valid_q;

                always @(posedge clk) begin
                    if (reset) begin
                        valid_q <= {r{1'b0}};
                        for (stage = 0; stage < r; stage = stage + 1)
                            data_q[stage] <= {BW{1'b0}};
                    end else begin
                        data_q[0] <= in_act[r*BW +: BW];
                        valid_q[0] <= in_valid;
                        for (stage = 1; stage < r; stage = stage + 1) begin
                            data_q[stage] <= data_q[stage-1];
                            valid_q[stage] <= valid_q[stage-1];
                        end
                    end
                end
            end

            for (c = 0; c < COLS; c = c + 1) begin : g_col
                localparam H = r*(COLS+1)+c;
                localparam N = r*COLS+c;
                localparam S = (r+1)*COLS+c;
                os_mac_tile #(.BW(BW), .PSUM_W(PSUM_W)) u_tile (
                    .clk(clk), .reset(reset),
                    .in_w(east_data[H*BW +: BW]),
                    .in_valid(east_valid[H]),
                    .in_n(south_weight[N*BW +: BW]),
                    .shift(in_shift),
                    .in_psum(south_psum[N*PSUM_W +: PSUM_W]),
                    .out_e(east_data[(H+1)*BW +: BW]),
                    .out_e_valid(east_valid[H+1]),
                    .out_s(south_weight[S*BW +: BW]),
                    .out_psum(south_psum[S*PSUM_W +: PSUM_W]),
                    .busy(tile_busy[r*COLS+c])
                );
            end
        end
    endgenerate
endmodule

`default_nettype wire
