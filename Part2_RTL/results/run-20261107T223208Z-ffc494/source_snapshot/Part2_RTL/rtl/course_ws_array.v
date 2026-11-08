`timescale 1ns/1ps
// Actual 64-PE 8x8 weight-stationary datapath. One EXEC produces eight output
// channels for one spatial position and one kernel offset (eight input lanes).
module course_ws_array #(
    parameter integer ACT_UNSIGNED = 0
) (
    input wire clk, rst,
    input wire weight_shift,
    input wire [31:0] weight_data,
    input wire start,
    input wire [31:0] act_data,
    output reg busy,
    output reg out_valid,
    output reg [255:0] out_data
);
    reg [31:0] activation;
    reg [4:0] exec_cycle;
    wire signed [3:0] a [0:7][0:8];
    wire av [0:7][0:8];
    wire signed [3:0] w [0:7][0:8];
    wire signed [31:0] p [0:8][0:7];
    wire pv [0:8][0:7];
    genvar r, c;
    generate
        for (r=0; r<8; r=r+1) begin: rows
            assign a[r][0] = activation[4*r +: 4];
            assign av[r][0] = busy && (exec_cycle == r);
            assign w[r][0] = weight_data[4*r +: 4];
            for (c=0; c<8; c=c+1) begin: cols
                course_ws_pe #(.ACT_UNSIGNED(ACT_UNSIGNED)) pe (
                    .clk(clk), .rst(rst), .clear(start), .step(busy),
                    .weight_shift(weight_shift),
                    .weight_in(w[r][c]), .weight_out(w[r][c+1]),
                    .act_in(a[r][c]), .act_valid_in(av[r][c]),
                    .act_out(a[r][c+1]), .act_valid_out(av[r][c+1]),
                    .psum_in(p[r][c]), .psum_valid_in(pv[r][c]),
                    .psum_out(p[r+1][c]), .psum_valid_out(pv[r+1][c])
                );
            end
        end
        for (c=0; c<8; c=c+1) begin: north
            assign p[0][c] = 32'sd0;
            assign pv[0][c] = 1'b1;
        end
    endgenerate
    integer lane;
    always @(posedge clk) begin
        if (rst) begin
            activation <= 32'b0;
            exec_cycle <= 5'b0;
            busy <= 1'b0;
            out_valid <= 1'b0;
            out_data <= 256'b0;
        end else begin
            out_valid <= 1'b0;
            if (start) begin
                activation <= act_data;
                exec_cycle <= 5'b0;
                busy <= 1'b1;
                out_data <= 256'b0;
            end else if (busy) begin
                exec_cycle <= exec_cycle + 1'b1;
                // Output channel c is captured at execution step 8+c.
                for (lane=0; lane<8; lane=lane+1)
                    if (pv[8][lane]) out_data[32*lane +: 32] <= p[8][lane];
                if (pv[8][7]) begin
                    busy <= 1'b0;
                    out_valid <= 1'b1;
                end
            end
        end
    end
endmodule
