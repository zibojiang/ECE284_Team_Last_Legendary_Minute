`timescale 1ns/1ps
// Part6 Alpha2: streaming (pipelined) 8x8 weight-stationary array.
// Same 64 ws_pe instances and the same west->east weight / activation
// and north->south psum links as Part2_RTL/rtl/ws_array.v, but a new
// activation vector may enter EVERY cycle:
//  - input skew: row r receives the vector r cycles after row 0 (shift
//    registers, 1+2+...+7 = 28 stages of 4-bit activation + valid);
//  - PEs step every cycle (step=1, clear=0); a vector's MAC at PE(r,c)
//    happens r+c cycles after it entered row 0, so successive vectors follow
//    each other through the array one cycle apart;
//  - outputs leave the bottom row SKEWED: column c of a vector is valid c
//    cycles after column 0. ofifo_stream deskews them.
// Weights stay stationary; weight_shift (load) must only be used when no
// activation is in flight (the testbench waits until the last vector of the
// previous kij has been popped from the OFIFO). Plain Verilog-2001.
module ws_array_stream #(
    parameter integer ACT_UNSIGNED = 0
) (
    input wire clk, rst,
    input wire weight_shift,
    input wire [31:0] weight_data,
    input wire in_valid,             // a vector enters row 0 at this edge
    input wire [31:0] act_data,      // lane r = row r (input channel r)
    output wire [7:0] col_valid,     // bottom-row psum valid, column c (skewed by c)
    output wire [255:0] col_data     // bottom-row psum, signed 32 per column
);
    wire signed [3:0] a [0:7][0:8];
    wire av [0:7][0:8];
    wire signed [3:0] w [0:7][0:8];
    wire signed [31:0] p [0:8][0:7];
    wire pv [0:8][0:7];
    genvar r, c;
    generate
        for (r=0; r<8; r=r+1) begin: rows
            // Input skew for row r: r register stages (row 0 is direct).
            if (r == 0) begin: g_noskew
                assign a[r][0]  = act_data[3:0];
                assign av[r][0] = in_valid;
            end else if (r == 1) begin: g_skew1
                reg [3:0] sa;
                reg sv;
                always @(posedge clk) begin
                    if (rst) begin sa <= 4'b0; sv <= 1'b0; end
                    else begin sa <= act_data[7:4]; sv <= in_valid; end
                end
                assign a[r][0]  = sa;
                assign av[r][0] = sv;
            end else begin: g_skew
                reg [4*r-1:0] sa;   // newest nibble in [3:0], oldest in [4r-1:4r-4]
                reg [r-1:0] sv;
                always @(posedge clk) begin
                    if (rst) begin sa <= {4*r{1'b0}}; sv <= {r{1'b0}}; end
                    else begin
                        sa <= {sa[4*r-5:0], act_data[4*r +: 4]};
                        sv <= {sv[r-2:0], in_valid};
                    end
                end
                assign a[r][0]  = sa[4*r-1 -: 4];
                assign av[r][0] = sv[r-1];
            end
            assign w[r][0] = weight_data[4*r +: 4];
            for (c=0; c<8; c=c+1) begin: cols
                ws_pe #(.ACT_UNSIGNED(ACT_UNSIGNED)) pe (
                    .clk(clk), .rst(rst), .clear(1'b0), .step(1'b1),
                    .weight_shift(weight_shift),
                    .weight_in(w[r][c]), .weight_out(w[r][c+1]),
                    .act_in(a[r][c]), .act_valid_in(av[r][c]),
                    .act_out(a[r][c+1]), .act_valid_out(av[r][c+1]),
                    .psum_in(p[r][c]), .psum_valid_in(pv[r][c]),
                    .psum_out(p[r+1][c]), .psum_valid_out(pv[r+1][c])
                );
            end
        end
        for (c=0; c<8; c=c+1) begin: south
            assign p[0][c]  = 32'sd0;
            assign pv[0][c] = 1'b1;
            assign col_valid[c] = pv[8][c];
            assign col_data[32*c +: 32] = p[8][c];
        end
    endgenerate
endmodule
