`timescale 1ns/1ps
`default_nettype none

// Weight-stationary systolic dot-product array.
//
// Lane r is in_data[r*BW +: BW], representing input channel r. During a load,
// the vector contains W[in_col][r]; during execution, it contains A[r]. Row r
// is internally delayed r cycles so each activation meets the matching north
// partial sum. Within each row, tokens advance one column per clock.
//
// An execute accepted on edge t produces column c after edge t+ROWS-1+c.
// out_data[c*PSUM_W +: PSUM_W] is the signed dot product for output channel c.
// Per-column out_valid is intentionally staggered; an OFIFO realigns columns.
// Input bubbles are supported and preserve their relative position in every
// lane. Callers fence weight updates and reserve capacity before execution.
// in_signed gives the activation type of an execute token (0 unsigned,
// 1 signed) and is skewed and forwarded with it; load tokens ignore it.
module mac_array #(
    parameter BW = 4,
    parameter PSUM_W = 32,
    parameter ROWS = 8,
    parameter COLS = 8,
    parameter COL_W = 3
) (
    input  wire                      clk,
    input  wire                      reset,
    input  wire [ROWS*BW-1:0]        in_data,
    input  wire                      in_valid,
    input  wire                      in_load,
    input  wire                      in_signed,
    input  wire [COL_W-1:0]          in_col,
    output wire [COLS*PSUM_W-1:0]    out_data,
    output wire [COLS-1:0]           out_valid,
    output wire                      busy
);
    // Flattened buses remain compatible with Verilog-2005. Horizontal buses
    // include a west boundary per row; vertical buses include a north boundary.
    wire [ROWS*(COLS+1)*BW-1:0] east_data;
    wire [ROWS*(COLS+1)-1:0] east_valid;
    wire [ROWS*(COLS+1)-1:0] east_load;
    wire [ROWS*(COLS+1)-1:0] east_signed;
    wire [ROWS*(COLS+1)*COL_W-1:0] east_col;
    wire [(ROWS+1)*COLS*PSUM_W-1:0] south_data;
    wire [(ROWS+1)*COLS-1:0] south_valid;
    wire [ROWS*COLS-1:0] tile_busy;
    wire [ROWS-1:0] skew_busy;

    // Including the presented input prevents a false idle indication on the
    // very cycle a new token is offered. All registered in-flight stages are
    // covered, including final output-valid stages and load-only tokens.
    assign busy = in_valid | (|skew_busy) | (|tile_busy);

    genvar r;
    genvar c;
    generate
        for (c = 0; c < COLS; c = c + 1) begin : g_north
            assign south_data[c*PSUM_W +: PSUM_W] = {PSUM_W{1'b0}};
            // The first row always has a valid additive identity available.
            assign south_valid[c] = 1'b1;
            assign out_data[c*PSUM_W +: PSUM_W] =
                south_data[(ROWS*COLS+c)*PSUM_W +: PSUM_W];
            assign out_valid[c] = south_valid[ROWS*COLS+c];
        end

        for (r = 0; r < ROWS; r = r + 1) begin : g_row
            localparam WEST = r*(COLS+1);
            if (r == 0) begin : g_unskewed
                assign east_data[WEST*BW +: BW] = in_data[r*BW +: BW];
                assign east_valid[WEST] = in_valid;
                assign east_load[WEST] = in_load;
                assign east_signed[WEST] = in_signed;
                assign east_col[WEST*COL_W +: COL_W] = in_col;
                assign skew_busy[r] = 1'b0;
            end else begin : g_skewed
                reg [BW-1:0] data_q [0:r-1];
                reg [r-1:0] valid_q;
                reg [r-1:0] load_q;
                reg [r-1:0] signed_q;
                reg [COL_W-1:0] col_q [0:r-1];
                integer stage;

                assign east_data[WEST*BW +: BW] = data_q[r-1];
                assign east_valid[WEST] = valid_q[r-1];
                assign east_load[WEST] = load_q[r-1];
                assign east_signed[WEST] = signed_q[r-1];
                assign east_col[WEST*COL_W +: COL_W] = col_q[r-1];
                assign skew_busy[r] = |valid_q;

                always @(posedge clk) begin
                    if (reset) begin
                        valid_q <= {r{1'b0}};
                        load_q <= {r{1'b0}};
                        signed_q <= {r{1'b0}};
                        for (stage = 0; stage < r; stage = stage + 1) begin
                            data_q[stage] <= {BW{1'b0}};
                            col_q[stage] <= {COL_W{1'b0}};
                        end
                    end else begin
                        data_q[0] <= in_data[r*BW +: BW];
                        valid_q[0] <= in_valid;
                        load_q[0] <= in_load;
                        signed_q[0] <= in_signed;
                        col_q[0] <= in_col;
                        for (stage = 1; stage < r; stage = stage + 1) begin
                            data_q[stage] <= data_q[stage-1];
                            valid_q[stage] <= valid_q[stage-1];
                            load_q[stage] <= load_q[stage-1];
                            signed_q[stage] <= signed_q[stage-1];
                            col_q[stage] <= col_q[stage-1];
                        end
                    end
                end
            end

            for (c = 0; c < COLS; c = c + 1) begin : g_col
                localparam H = r*(COLS+1)+c;
                localparam N = r*COLS+c;
                localparam S = (r+1)*COLS+c;
                mac_tile #(
                    .BW(BW), .PSUM_W(PSUM_W),
                    .COL_W(COL_W), .COL_INDEX(c)
                ) u_tile (
                    .clk(clk), .reset(reset),
                    .in_w(east_data[H*BW +: BW]),
                    .in_valid(east_valid[H]),
                    .in_load(east_load[H]),
                    .in_signed(east_signed[H]),
                    .in_col(east_col[H*COL_W +: COL_W]),
                    .in_n(south_data[N*PSUM_W +: PSUM_W]),
                    .in_n_valid(south_valid[N]),
                    .out_e(east_data[(H+1)*BW +: BW]),
                    .out_e_valid(east_valid[H+1]),
                    .out_e_load(east_load[H+1]),
                    .out_e_signed(east_signed[H+1]),
                    .out_e_col(east_col[(H+1)*COL_W +: COL_W]),
                    .out_s(south_data[S*PSUM_W +: PSUM_W]),
                    .out_s_valid(south_valid[S]),
                    .busy(tile_busy[r*COLS+c])
                );
            end
        end
    endgenerate
endmodule

`default_nettype wire
