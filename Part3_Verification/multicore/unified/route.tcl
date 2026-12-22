# Run Vivado in batch mode from a fresh directory under
# Part3_Verification/work/unified/ooc*. The top includes the raw debug outputs.
set root [file normalize [file join [file dirname [info script]] ../../..]]
set work [file normalize [pwd]]
set base [file normalize [file join $root Part3_Verification/work/unified]]
if {![string equal -nocase [file dirname $work] $base] ||
    ![string match ooc* [file tail $work]]} {
    error "Use a fresh Part3_Verification/work/unified/ooc* directory"
}
set_param general.maxThreads 4
set fl [open [file join $root Part2_RTL/designs/multicore/unified/rtl.f] r]
set sources [split [read $fl] "\n"]
close $fl
foreach line $sources {
    set src [string trim $line]
    if {$src eq "" || [string match "#*" $src]} {continue}
    read_verilog [file join $root $src]
}
set fp [open clk.xdc {WRONLY CREAT EXCL}]
puts $fp {create_clock -name clk -period 10.000 [get_ports clk]}
close $fp
read_xdc clk.xdc
synth_design -top unified_cluster -part xc7z020clg400-2 -mode out_of_context -flatten_hierarchy rebuilt
if {[llength [get_clocks clk]] != 1} {error "Clock missing"}
report_utilization -file synth_util.rpt
report_drc -checks {LUTLP-1} -file synth_loops.rpt
opt_design
place_design
route_design
report_route_status -file route_status.rpt
report_timing_summary -delay_type min_max -report_unconstrained -max_paths 1 -file timing.rpt
report_drc -file drc.rpt
report_utilization -file util.rpt
report_utilization -hierarchical -hierarchical_depth 2 -file util_hier.rpt
report_clocks -file clocks.rpt
check_timing -verbose -file checks.rpt
report_drc -checks {LUTLP-1} -file loops.rpt
set fp [open metrics.txt w]
puts $fp "version=[version -short]"
puts $fp "clock_period_ns=[get_property PERIOD [get_clocks clk]]"
foreach delay {max min} {
    set path [get_timing_paths -delay_type $delay -max_paths 1]
    foreach attr {SLACK STARTPOINT_PIN ENDPOINT_PIN DATAPATH_DELAY} {
        puts $fp "$delay.$attr=[get_property $attr $path]"
    }
}
foreach cell [lsort [get_cells -hier -filter {REF_NAME =~ RAMB*}]] {
    puts $fp "[get_property REF_NAME $cell] $cell"
}
close $fp
puts "UNIFIED_ROUTE_COMPLETED"
