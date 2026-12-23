# Complete Zynq system: PS7, two AXI DMAs, dual_dma_top, 100 MHz from FCLK_CLK0.
# Run it in a folder prepared by build.py, which holds sources.txt and rtl/.
#   M_AXI_GP0 -> registers of dma0, dma1 and accel
#   dma0 <-> S_AXI_HP0 and cluster 0,  dma1 <-> S_AXI_HP2 and cluster 1
# HP0/HP1 share one port of the DDR controller and HP2/HP3 the other, so the
# two DMAs do not compete for a port.
# Arguments: optional directives for place_design, phys_opt_design, route_design.
proc report_all {stage} {
    report_utilization -file ${stage}_util.rpt
    report_utilization -hierarchical -hierarchical_depth 6 -file ${stage}_util_hier.rpt
    report_timing_summary -delay_type min_max -report_unconstrained -check_timing_verbose -max_paths 8 -file ${stage}_timing.rpt
    report_drc -file ${stage}_drc.rpt
}
# Worst setup and hold slack over the paths that start or end in one block.
proc report_blocks {} {
    set f [open block_timing.txt w]
    foreach block {accel dma0 dma1 mem0 mem1 ctl} {
        set cells [get_cells -quiet -hierarchical -filter "NAME =~ sys_i/$block/* && IS_SEQUENTIAL && IS_PRIMITIVE"]
        foreach delay {max min} {
            set worst {}
            foreach end {-from -to} {
                set path [get_timing_paths -quiet -delay_type $delay -max_paths 1 $end $cells]
                if {[llength $path] == 1} {lappend worst [list [get_property SLACK $path] [get_property STARTPOINT_PIN $path] [get_property ENDPOINT_PIN $path]]}
            }
            puts $f "$block.$delay=[lindex [lsort -real -index 0 $worst] 0]"
        }
        report_timing -from $cells -max_paths 2 -file route_timing_from_$block.rpt
        report_timing -to $cells -max_paths 2 -file route_timing_to_$block.rpt
    }
    close $f
}
proc build {} {
    set directives [list Default Default Default]
    if {$::argc == 3} {set directives $::argv}
    lassign $directives place_mode phys_mode route_mode
    puts "DIRECTIVES place=$place_mode phys_opt=$phys_mode route=$route_mode"
    set_param general.maxThreads 8
    create_project sys project -part xc7z020clg400-2 -force
    set_property target_language Verilog [current_project]
    # The block design comes first. Vivado 2018.3 otherwise looks for its own
    # Tcl files in the elaboration folder.
    create_bd_design sys
    set f [open sources.txt r]
    set srcs [split [string trim [read $f]] "\n"]
    close $f
    if {[llength $srcs] != 14} {error "Expected 14 Verilog files"}
    add_files -norecurse $srcs

    set ps [create_bd_cell -type ip -vlnv xilinx.com:ip:processing_system7:5.5 ps7]
    source ps7_ax7020.tcl
    set_property -dict $ps7_ax7020 $ps
    set_property -dict [list CONFIG.PCW_FPGA0_PERIPHERAL_FREQMHZ {100} \
        CONFIG.PCW_USE_S_AXI_HP0 {1} CONFIG.PCW_S_AXI_HP0_DATA_WIDTH {64} \
        CONFIG.PCW_USE_S_AXI_HP2 {1} CONFIG.PCW_S_AXI_HP2_DATA_WIDTH {64} \
        CONFIG.PCW_USE_FABRIC_INTERRUPT {0} CONFIG.PCW_IRQ_F2P_INTR {0}] $ps
    make_bd_intf_pins_external [get_bd_intf_pins ps7/DDR]
    make_bd_intf_pins_external [get_bd_intf_pins ps7/FIXED_IO]
    set f [open ps7_effective.tsv w]
    foreach prop [lsort [list_property $ps]] {
        if {[string match "CONFIG.PCW_*" $prop]} {puts $f "$prop\t[get_property $prop $ps]"}
    }
    close $f

    set rst [create_bd_cell -type ip -vlnv xilinx.com:ip:proc_sys_reset:5.0 rst]
    connect_bd_net [get_bd_pins ps7/FCLK_RESET0_N] [get_bd_pins rst/ext_reset_in]
    set accel [create_bd_cell -type module -reference dual_dma_top accel]
    set ctl [create_bd_cell -type ip -vlnv xilinx.com:ip:axi_interconnect:2.1 ctl]
    set_property -dict [list CONFIG.NUM_SI {1} CONFIG.NUM_MI {3} CONFIG.STRATEGY {1}] $ctl
    set clocks [list ps7/M_AXI_GP0_ACLK ps7/S_AXI_HP0_ACLK ps7/S_AXI_HP2_ACLK rst/slowest_sync_clk \
        accel/aclk ctl/ACLK ctl/S00_ACLK ctl/M00_ACLK ctl/M01_ACLK ctl/M02_ACLK]
    set resets [list accel/aresetn ctl/S00_ARESETN ctl/M00_ARESETN ctl/M01_ARESETN ctl/M02_ARESETN]
    set fabric_resets [list ctl/ARESETN]
    connect_bd_intf_net [get_bd_intf_pins ps7/M_AXI_GP0] [get_bd_intf_pins ctl/S00_AXI]
    connect_bd_intf_net [get_bd_intf_pins ctl/M02_AXI] [get_bd_intf_pins accel/s_axi]

    foreach n {0 1} hp {0 2} {
        # Simple mode, 64-bit data on both sides, bursts of 16, transfers up to
        # 8,388,607 bytes. The default 14-bit length ends at 16,383 bytes, one
        # byte short of the 512-channel result of one cluster. Reads and writes
        # share one memory port, so no arbiter is needed in front of the HP port.
        set dma [create_bd_cell -type ip -vlnv xilinx.com:ip:axi_dma:7.1 dma$n]
        set_property -dict [list CONFIG.c_include_sg {0} CONFIG.c_sg_include_stscntrl_strm {0} \
            CONFIG.c_sg_length_width {23} CONFIG.c_single_interface {1} \
            CONFIG.c_m_axi_mm2s_data_width {64} CONFIG.c_m_axis_mm2s_tdata_width {64} \
            CONFIG.c_m_axi_s2mm_data_width {64} \
            CONFIG.c_mm2s_burst_size {16} CONFIG.c_s2mm_burst_size {16} \
            CONFIG.c_include_mm2s_dre {0} CONFIG.c_include_s2mm_dre {0}] $dma
        # One master and one slave, so this is only the AXI4 to AXI3 conversion.
        set mem [create_bd_cell -type ip -vlnv xilinx.com:ip:axi_interconnect:2.1 mem$n]
        set_property -dict [list CONFIG.NUM_SI {1} CONFIG.NUM_MI {1}] $mem
        connect_bd_intf_net [get_bd_intf_pins dma$n/M_AXI] [get_bd_intf_pins mem$n/S00_AXI]
        connect_bd_intf_net [get_bd_intf_pins mem$n/M00_AXI] [get_bd_intf_pins ps7/S_AXI_HP$hp]
        connect_bd_intf_net [get_bd_intf_pins dma$n/M_AXIS_MM2S] [get_bd_intf_pins accel/s${n}_axis]
        connect_bd_intf_net [get_bd_intf_pins accel/m${n}_axis] [get_bd_intf_pins dma$n/S_AXIS_S2MM]
        connect_bd_intf_net [get_bd_intf_pins ctl/M0${n}_AXI] [get_bd_intf_pins dma$n/S_AXI_LITE]
        lappend clocks dma$n/s_axi_lite_aclk dma$n/m_axi_mm2s_aclk dma$n/m_axi_s2mm_aclk mem$n/ACLK mem$n/S00_ACLK mem$n/M00_ACLK
        lappend resets dma$n/axi_resetn mem$n/S00_ARESETN mem$n/M00_ARESETN
        lappend fabric_resets mem$n/ARESETN
    }
    foreach {source pins} [list ps7/FCLK_CLK0 $clocks rst/peripheral_aresetn $resets rst/interconnect_aresetn $fabric_resets] {
        foreach pin $pins {connect_bd_net [get_bd_pins $source] [get_bd_pins $pin]}
    }

    foreach {pin base} {dma0/S_AXI_LITE/Reg 0x40400000 dma1/S_AXI_LITE/Reg 0x40410000 accel/s_axi/reg0 0x43C00000} {
        assign_bd_address -offset $base -range 0x00010000 -target_address_space [get_bd_addr_spaces ps7/Data] [get_bd_addr_segs $pin]
    }
    foreach n {0 1} hp {0 2} {
        assign_bd_address -target_address_space [get_bd_addr_spaces dma$n/Data] [get_bd_addr_segs ps7/S_AXI_HP$hp/HP${hp}_DDR_LOWOCM]
    }
    validate_bd_design
    foreach n {0 1} {
        # This width follows from the connected stream.
        if {[get_property CONFIG.c_s_axis_s2mm_tdata_width [get_bd_cells dma$n]] != 64} {error "S2MM stream is not 64 bits wide"}
    }
    save_bd_design
    write_bd_tcl -force recreate_bd.tcl
    set f [open address_map.txt w]
    foreach space {ps7/Data dma0/Data dma1/Data} {
        foreach seg [get_bd_addr_segs -of_objects [get_bd_addr_spaces $space]] {
            puts $f "$seg offset=[get_property OFFSET $seg] range=[get_property RANGE $seg]"
        }
    }
    close $f

    set bd [get_files */sys.bd]
    set_property synth_checkpoint_mode None $bd
    generate_target all $bd
    add_files -norecurse [make_wrapper -files $bd -top]
    set_property top sys_wrapper [current_fileset]
    update_compile_order -fileset sources_1
    synth_design -top sys_wrapper -part xc7z020clg400-2 -flatten_hierarchy rebuilt
    set clock [get_clocks -quiet clk_fpga_0]
    if {[llength $clock] != 1 || abs([get_property PERIOD $clock]-10.0) > 0.001} {error "FCLK_CLK0 is not 100 MHz"}
    if {[llength [get_cells -quiet -hierarchical -filter {IS_BLACKBOX == 1}]] != 0} {error "Unexpected black box"}
    write_checkpoint -force synth.dcp
    report_all synth
    opt_design
    place_design -directive $place_mode
    phys_opt_design -directive $phys_mode
    route_design -directive $route_mode
    set slack [get_property SLACK [get_timing_paths -delay_type max -max_paths 1]]
    puts "ROUTE_PREOPT_SETUP=$slack"
    if {$slack < 0.0} {
        report_timing_summary -delay_type min_max -max_paths 8 -file timing_prepostopt.rpt
        phys_opt_design
        route_design -directive $route_mode
    }
    write_checkpoint -force routed.dcp
    report_all route
    report_route_status -file route_status.rpt
    report_clocks -file route_clocks.rpt
    report_ram_utilization -file route_util_ram.rpt
    report_power -file route_power.rpt
    report_blocks
    set f [open metrics.txt w]
    puts $f "version=[version -short]"
    puts $f "clock_period_ns=[get_property PERIOD [get_clocks clk_fpga_0]]"
    set met 1
    foreach delay {max min} {
        set path [get_timing_paths -delay_type $delay -max_paths 1]
        foreach attr {SLACK STARTPOINT_PIN ENDPOINT_PIN DATAPATH_DELAY LOGIC_LEVELS} {
            puts $f "$delay.$attr=[get_property $attr $path]"
        }
        if {[get_property SLACK $path] < 0} {set met 0}
    }
    puts $f "timing_met=$met"
    close $f
    # The bitstream is written only when the timing is met.
    if {$met} {
        write_bitstream -force sys.bit
        write_hwdef -force -file sys.hwdef
        write_sysdef -force -hwdef sys.hwdef -bitfile sys.bit -file sys.hdf
    }
    close_project
    puts "SYSTEM_BUILD_COMPLETED timing_met=$met"
}
if {[catch {build} message options]} {
    puts "ERROR: system build failed: $message"
    puts [dict get $options -errorinfo]
    exit 3
}
exit 0
