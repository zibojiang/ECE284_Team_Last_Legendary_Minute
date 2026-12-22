`timescale 1ns/1ps
`default_nettype none
// Observe the external grant on sampled cycles. A separate finish cycle
// publishes the peak only if two sampled low-to-high transitions were seen.
module grant_selector(
    input wire clk, reset, sample, grant, finish,
    input wire [1:0] mode,
    output wire use_two,
    output wire [9:0] last_peak,
    output wire confirmed
);
    reg [9:0] run_length, peak, published;
    reg [1:0] rises;
    reg previous_low, repeated;
    wire publish = finish && !sample;
    wire [9:0] extended_run = (&run_length) ? run_length : run_length + 10'd1;
    wire [9:0] observation = (rises == 2'd2) ? peak : 10'd0;

    always @(posedge clk) begin
        if (reset || publish) begin
            run_length <= 10'd0;
            peak <= 10'd0;
            rises <= 2'd0;
            previous_low <= 1'b0; // An initially high grant is not a rising edge.
        end else if (sample) begin
            previous_low <= !grant;
            run_length <= grant ? extended_run : 10'd0;
            if (grant && extended_run > peak)
                peak <= extended_run;
            if (grant && previous_low && rises < 2'd2)
                rises <= rises + 2'd1;
        end

        if (reset) begin
            published <= 10'd0;
            repeated <= 1'b0;
        end else if (publish) begin
            published <= observation;
            repeated <= (observation != 10'd0) && (observation == published);
        end
    end

    assign last_peak = published;
    assign confirmed = repeated;
    assign use_two = confirmed && (
        (mode == 2'd0 && last_peak <= 10'd91) ||
        (mode == 2'd1 && last_peak <= 10'd155) ||
        (mode == 2'd2 && last_peak <= 10'd539));
endmodule
`default_nettype wire
