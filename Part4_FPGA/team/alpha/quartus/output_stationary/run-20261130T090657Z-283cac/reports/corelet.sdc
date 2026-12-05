# Part 5 timing constraints for top = corelet (template; fpga/scripts/prepare_course_quartus.py
# fills the input/output port placeholders below from the hardware/rtl/corelet.v port list).
# 20 ns (50 MHz) is a fixed comparison budget, not a course-mandated clock and not the measured
# frequency: the reported result is the Fmax of each timing model in the .sta report.
# Every non-clock port is a virtual pin; the 2 ns / 0 ns budgets model the SRAM/TB registers
# outside corelet so input->register and register->output paths are constrained too.
create_clock -name corelet_clk -period 20.000 [get_ports {clk}]
derive_clock_uncertainty
set_input_delay -clock corelet_clk -max 2.000 [get_ports {reset inst[*] Q_xmem[*] Q_pmem[*] acc_clear sfu_relu pmem_write_sel[*] psum_shift}]
set_input_delay -clock corelet_clk -min 0.000 [get_ports {reset inst[*] Q_xmem[*] Q_pmem[*] acc_clear sfu_relu pmem_write_sel[*] psum_shift}]
set_output_delay -clock corelet_clk -max 2.000 [get_ports {D_pmem[*] pmem_write_ready ofifo_valid sfp_out[*] array_busy l0_ready l0_full ififo_ready ififo_full error}]
set_output_delay -clock corelet_clk -min 0.000 [get_ports {D_pmem[*] pmem_write_ready ofifo_valid sfp_out[*] array_busy l0_ready l0_full ififo_ready ififo_full error}]
