`timescale 1ns/1ps
`default_nettype none

// AX7020 (XC7Z020-2CLG400I) board top for the output-stationary core
// self-test, PL only. Same clocking, keys, LEDs and constraints as
// ../../baseline/fpga/ax_board_top.v; the VIO adds the schedule.
//   sys_clk  U18 50 MHz -> MMCME2_BASE (VCO 1000 MHz) -> CLKOUT1 = 1000/CLK_DIV MHz
//   key_n[0] KEY1 N15 : reset (active low)      key_n[1] KEY2 N16 : re-run
//   led_n[0] LED1 M14 : PASS   led_n[1] LED2 M15 : FAIL
//   led_n[2] LED3 K16 : DONE   led_n[3] LED4 J16 : heartbeat (LEDs are active low)
// VIO (JTAG):
//   in  0 status {tw, slot_ok, case[2:0], busy, done, fail, pass}
//       1 mismatches  2 checks  3 cycles  4 err_ticks  5 timeouts  6 proto
//       7 runs  8 first_fail  9 BUILD_ID
//   out 0 start (rising edge starts a run)  1 sel[3:0] = {tw, case[2:0]}
//       (tw = 1: tap-wise schedule, 0: in place)
// One in-place run of case 0 starts automatically after configuration or KEY1 reset.
module os_board_top #(
    parameter MEM_DIR = "",
    parameter integer CLK_DIV = 20,          // 20 -> 50 MHz, 10 -> 100 MHz
    parameter [31:0] BUILD_ID = 32'hB1000000
) (
    input  wire       sys_clk,
    input  wire [1:0] key_n,
    output wire [3:0] led_n
);
    // ---------------- clock ----------------
    wire clkfb, clk_mmcm, locked, clk;
    MMCME2_BASE #(
        .CLKIN1_PERIOD(20.0), .DIVCLK_DIVIDE(1), .CLKFBOUT_MULT_F(20.0),
        .CLKOUT1_DIVIDE(CLK_DIV)
    ) u_mmcm (
        .CLKIN1(sys_clk), .CLKFBIN(clkfb), .CLKFBOUT(clkfb), .CLKFBOUTB(),
        .CLKOUT0(), .CLKOUT0B(), .CLKOUT1(clk_mmcm), .CLKOUT1B(), .CLKOUT2(), .CLKOUT2B(),
        .CLKOUT3(), .CLKOUT3B(), .CLKOUT4(), .CLKOUT5(), .CLKOUT6(),
        .LOCKED(locked), .PWRDWN(1'b0), .RST(1'b0)
    );
    BUFG u_bufg (.I(clk_mmcm), .O(clk));

    // ---------------- reset / keys ----------------
    wire rst;
    ax_reset_sync u_rst (.clk(clk), .arst(!locked || !key_n[0]), .rst(rst));
    (* ASYNC_REG = "TRUE" *) reg [1:0] key2_sync = 2'b11;
    always @(posedge clk) key2_sync <= {key2_sync[0], key_n[1]};
    wire key2_pressed = !key2_sync[1];

    // ---------------- self-test ----------------
    wire        vio_start;
    wire [3:0]  vio_sel;
    wire        busy, done, pass, fail, slot_ok, tw_q;
    wire [2:0]  case_q;
    wire [15:0] mismatches, checks, err_ticks, timeouts, proto, runs;
    wire [31:0] cycles, first_fail;
    os_selftest #(.MEM_DIR(MEM_DIR), .AUTO_START(1)) u_selftest (
        .clk(clk), .rst(rst), .start(vio_start || key2_pressed), .case_in(vio_sel[2:0]),
        .tapwise_in(vio_sel[3]),
        .busy(busy), .done(done), .pass(pass), .fail(fail), .case_q(case_q), .tw_q(tw_q),
        .slot_ok(slot_ok), .mismatches(mismatches), .checks(checks), .err_ticks(err_ticks),
        .timeouts(timeouts), .proto(proto), .runs(runs), .cycles(cycles), .first_fail(first_fail)
    );

    // ---------------- VIO ----------------
    wire [8:0] status = {tw_q, slot_ok, case_q, busy, done, fail, pass};
    vio_os u_vio (
        .clk(clk),
        .probe_in0(status), .probe_in1(mismatches), .probe_in2(checks), .probe_in3(cycles),
        .probe_in4(err_ticks), .probe_in5(timeouts), .probe_in6(proto), .probe_in7(runs),
        .probe_in8(first_fail), .probe_in9(BUILD_ID),
        .probe_out0(vio_start), .probe_out1(vio_sel)
    );

    // ---------------- LEDs (active low) ----------------
    reg [25:0] hb = 26'd0;
    always @(posedge clk) hb <= hb + 26'd1;
    assign led_n = ~{hb[25], done, fail, pass};
endmodule

`default_nettype wire
