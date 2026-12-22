# Standalone OOC only. The cluster, ports and upstream grant source are
# outside this measurement. Run in a fresh ooc-selector* working directory.
set root [file normalize [file join [file dirname [info script]] ../../..]]
set work [file normalize [pwd]]
set base [file normalize [file join $root Part3_Verification/work/unified]]
if {![string equal -nocase [file dirname $work] $base] ||
    ![string match ooc-selector* [file tail $work]]} {
    error "Use a fresh Part3_Verification/work/unified/ooc-selector* directory"
}
set_param general.maxThreads 4
read_verilog [file join $root Part2_RTL/designs/multicore/unified/rtl/grant_selector.v]
set fp [open clk.xdc {WRONLY CREAT EXCL}]
puts $fp {create_clock -name clk -period 10.000 [get_ports clk]}
close $fp
read_xdc clk.xdc
synth_design -top grant_selector -part xc7z020clg400-2 -mode out_of_context -flatten_hierarchy rebuilt
if {[llength [get_clocks clk]] != 1} {error "Clock missing"}
opt_design
place_design
route_design
report_route_status -file route_status.rpt
report_timing_summary -delay_type min_max -report_unconstrained -max_paths 1 -file timing.rpt
report_drc -file drc.rpt
report_utilization -file util.rpt
check_timing -verbose -file checks.rpt
report_drc -checks {LUTLP-1} -file loops.rpt
set fp [open metrics.txt w]
puts $fp "version=[version -short]"
puts $fp "clock_period_ns=[get_property PERIOD [get_clocks clk]]"
foreach delay {max min} {
    set path [get_timing_paths -delay_type $delay -max_paths 1]
    if {[llength $path] != 1} {error "Missing $delay timing path"}
    foreach attr {SLACK STARTPOINT_PIN ENDPOINT_PIN DATAPATH_DELAY} {
        puts $fp "$delay.$attr=[get_property $attr $path]"
    }
}
close $fp
puts "SELECTOR_ROUTE_COMPLETED"
