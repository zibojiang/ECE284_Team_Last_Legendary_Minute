set_param general.maxThreads 4
set f [open sources.txt r]
set srcs [split [string trim [read $f]] "\n"]
close $f
if {[llength $srcs] != 13} {error "Expected 13 Verilog files"}
foreach f $srcs {read_verilog $f}
read_xdc clk.xdc
synth_design -top autonomous_multicore -part xc7z020clg400-2 -mode out_of_context -generic NUM_CORES=4 -flatten_hierarchy rebuilt
if {[llength [get_clocks clk]] != 1} {error "Clock missing"}
report_utilization -file synth_util.rpt
report_drc -checks {LUTLP-1} -file synth_loops.rpt
opt_design
place_design
route_design
report_route_status -file route_status.rpt
report_timing_summary -delay_type min_max -report_unconstrained -max_paths 8 -file timing.rpt
report_drc -file drc.rpt
report_utilization -file util.rpt
report_utilization -hierarchical -file util_hier.rpt
report_clocks -file clocks.rpt
check_timing -verbose -file checks.rpt
report_drc -checks {LUTLP-1} -file loops.rpt
set file [open metrics.txt w]
puts $file "version=[version -short]"
puts $file "clock_period_ns=[get_property PERIOD [get_clocks clk]]"
foreach delay {max min} {
    set path [get_timing_paths -delay_type $delay -max_paths 1]
    foreach attr {SLACK STARTPOINT_PIN ENDPOINT_PIN DATAPATH_DELAY} {
       puts $file "$delay.$attr=[get_property $attr $path]"
    }
}
close $file
puts "ROUTE_PROBE_COMPLETED"
