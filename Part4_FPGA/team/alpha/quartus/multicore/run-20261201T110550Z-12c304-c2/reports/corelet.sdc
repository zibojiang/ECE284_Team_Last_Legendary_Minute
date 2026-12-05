# Part 5 timing constraints for top = corelet (template; fpga/scripts/prepare_course_quartus.py
# fills the input/output port placeholders below from the hardware/rtl/corelet.v port list).
# 20 ns (50 MHz) is a fixed comparison budget, not a course-mandated clock and not the measured
# frequency: the reported result is the Fmax of each timing model in the .sta report.
# Every non-clock port is a virtual pin; the 2 ns / 0 ns budgets model the SRAM/TB registers
# outside corelet so input->register and register->output paths are constrained too.
create_clock -name corelet_clk -period 20.000 [get_ports {clk}]
derive_clock_uncertainty
set_input_delay -clock corelet_clk -max 2.000 [get_ports {reset tile_alloc_valid tile_alloc_id[*] tile_release_valid tile_release_id[*] tile_cmd_valid tile_cmd_id[*] tile_cmd_inst[*] tile_cmd_d_xmem[*] tile_cmd_acc_clear tile_cmd_sfu_relu tile_cmd_pmem_write_sel[*]}]
set_input_delay -clock corelet_clk -min 0.000 [get_ports {reset tile_alloc_valid tile_alloc_id[*] tile_release_valid tile_release_id[*] tile_cmd_valid tile_cmd_id[*] tile_cmd_inst[*] tile_cmd_d_xmem[*] tile_cmd_acc_clear tile_cmd_sfu_relu tile_cmd_pmem_write_sel[*]}]
set_output_delay -clock corelet_clk -max 2.000 [get_ports {tile_alloc_ready tile_alloc_core[*] tile_release_ready tile_cmd_ready tile_cmd_core[*] tile_status_valid tile_status_ofifo_valid tile_status_sfp_out[*] tile_status_array_busy tile_status_l0_ready tile_status_l0_full tile_status_error pmem_rsp_valid pmem_rsp_tile_id[*] pmem_rsp_data[*] allocated_mask[*] array_busy_mask[*] ofifo_valid_mask[*] error_mask[*]}]
set_output_delay -clock corelet_clk -min 0.000 [get_ports {tile_alloc_ready tile_alloc_core[*] tile_release_ready tile_cmd_ready tile_cmd_core[*] tile_status_valid tile_status_ofifo_valid tile_status_sfp_out[*] tile_status_array_busy tile_status_l0_ready tile_status_l0_full tile_status_error pmem_rsp_valid pmem_rsp_tile_id[*] pmem_rsp_data[*] allocated_mask[*] array_busy_mask[*] ofifo_valid_mask[*] error_mask[*]}]
