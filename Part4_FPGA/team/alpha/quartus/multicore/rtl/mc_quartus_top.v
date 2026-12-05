`timescale 1ns/1ps
`default_nettype none

// Quartus top for the multi-core design: a port-for-port pass-through to
// scalable_core (board version, see ../../../ax7020/multicore/README.md), with
// constant parameters so that fpga/scripts/prepare_course_quartus.py can parse
// the ANSI header (it does not evaluate scalable_core's $clog2 default). No
// logic is added. scripts/prepare_mc_quartus.py writes a copy with NUM_CORES and
// CORE_ID_W set for each compiled size.
module mc_quartus_top #(
    parameter NUM_CORES = 2,
    parameter CORE_ID_W = 1
) (
    input  wire                 clk,
    input  wire                 reset,
    input  wire                 tile_alloc_valid,
    output wire                 tile_alloc_ready,
    input  wire [7:0]           tile_alloc_id,
    output wire [CORE_ID_W-1:0] tile_alloc_core,
    input  wire                 tile_release_valid,
    output wire                 tile_release_ready,
    input  wire [7:0]           tile_release_id,
    input  wire                 tile_cmd_valid,
    output wire                 tile_cmd_ready,
    input  wire [7:0]           tile_cmd_id,
    input  wire [33:0]          tile_cmd_inst,
    input  wire [31:0]          tile_cmd_d_xmem,
    input  wire                 tile_cmd_acc_clear,
    input  wire                 tile_cmd_sfu_relu,
    input  wire [1:0]           tile_cmd_pmem_write_sel,
    output wire [CORE_ID_W-1:0] tile_cmd_core,
    output wire                 tile_status_valid,
    output wire                 tile_status_ofifo_valid,
    output wire [255:0]         tile_status_sfp_out,
    output wire                 tile_status_array_busy,
    output wire                 tile_status_l0_ready,
    output wire                 tile_status_l0_full,
    output wire                 tile_status_error,
    output wire                 pmem_rsp_valid,
    output wire [7:0]           pmem_rsp_tile_id,
    output wire [255:0]         pmem_rsp_data,
    output wire [NUM_CORES-1:0] allocated_mask,
    output wire [NUM_CORES-1:0] array_busy_mask,
    output wire [NUM_CORES-1:0] ofifo_valid_mask,
    output wire [NUM_CORES-1:0] error_mask
);
    scalable_core #(
        .bw(4), .psum_bw(32), .row(8), .col(8), .FIFO_DEPTH(64),
        .NUM_CORES(NUM_CORES), .TILE_ID_W(8), .CORE_ID_W(CORE_ID_W)
    ) u_scalable (
        .clk(clk), .reset(reset),
        .tile_alloc_valid(tile_alloc_valid), .tile_alloc_ready(tile_alloc_ready),
        .tile_alloc_id(tile_alloc_id), .tile_alloc_core(tile_alloc_core),
        .tile_release_valid(tile_release_valid), .tile_release_ready(tile_release_ready),
        .tile_release_id(tile_release_id),
        .tile_cmd_valid(tile_cmd_valid), .tile_cmd_ready(tile_cmd_ready), .tile_cmd_id(tile_cmd_id),
        .tile_cmd_inst(tile_cmd_inst), .tile_cmd_d_xmem(tile_cmd_d_xmem),
        .tile_cmd_acc_clear(tile_cmd_acc_clear), .tile_cmd_sfu_relu(tile_cmd_sfu_relu),
        .tile_cmd_pmem_write_sel(tile_cmd_pmem_write_sel), .tile_cmd_core(tile_cmd_core),
        .tile_status_valid(tile_status_valid), .tile_status_ofifo_valid(tile_status_ofifo_valid),
        .tile_status_sfp_out(tile_status_sfp_out), .tile_status_array_busy(tile_status_array_busy),
        .tile_status_l0_ready(tile_status_l0_ready), .tile_status_l0_full(tile_status_l0_full),
        .tile_status_error(tile_status_error),
        .pmem_rsp_valid(pmem_rsp_valid), .pmem_rsp_tile_id(pmem_rsp_tile_id), .pmem_rsp_data(pmem_rsp_data),
        .allocated_mask(allocated_mask), .array_busy_mask(array_busy_mask),
        .ofifo_valid_mask(ofifo_valid_mask), .error_mask(error_mask)
    );
endmodule

`default_nettype wire
