set_param general.maxThreads 4
set f [open sources.txt r]
set srcs [split [string trim [read $f]] "\n"]
close $f
if {[llength $srcs] != 11} {error "Expected 11 Verilog files"}
foreach f $srcs {read_verilog $f}
read_xdc clk.xdc
synth_design -top autonomous_multicore -part xc7z020clg400-2 -mode out_of_context -generic NUM_CORES=8 -flatten_hierarchy rebuilt
if {[llength [get_clocks clk]] != 1} {error "Clock missing"}
report_utilization -file synth_util.rpt
report_drc -checks {LUTLP-1} -file synth_loops.rpt
opt_design
place_design
phys_opt_design
route_design
set slack_before [get_property SLACK [get_timing_paths -delay_type max -max_paths 1]]
puts "ROUTE_PREOPT_SETUP=$slack_before"
if {$slack_before < 0.0} {
    report_timing_summary -delay_type min_max -report_unconstrained -max_paths 8 -file timing_prepostopt.rpt
    report_route_status -file route_status_prepostopt.rpt
    phys_opt_design
    report_route_status -file route_status_postopt.rpt
    set rf [open route_status_postopt.rpt r]
    set status [read $rf]
    close $rf
    if {[regexp {# of nets with routing errors[. ]+:[ ]*([0-9]+)} $status dummy errors] && $errors > 0} {
        route_design
    }
}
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
set slack_10 [get_property SLACK [get_timing_paths -delay_type max -max_paths 1]]
puts "ROUTE_SETUP_10NS=$slack_10"
if {$slack_10 < 0.0} {
    create_clock -name clk -period 12.500 [get_ports clk]
    if {[llength [get_clocks clk]] != 1 || [get_property PERIOD [get_clocks clk]] != 12.500} {error "Cannot set 80 MHz clock"}
    report_timing_summary -delay_type min_max -report_unconstrained -max_paths 8 -file timing80.rpt
    report_clocks -file clocks80.rpt
    check_timing -verbose -file checks80.rpt
    report_route_status -file route_status80.rpt
    set file [open metrics80.txt w]
    puts $file "version=[version -short]"
    puts $file "clock_period_ns=[get_property PERIOD [get_clocks clk]]"
    foreach delay {max min} {
        set path [get_timing_paths -delay_type $delay -max_paths 1]
        foreach attr {SLACK STARTPOINT_PIN ENDPOINT_PIN DATAPATH_DELAY} {
            puts $file "$delay.$attr=[get_property $attr $path]"
        }
    }
    close $file
    puts "STATIC_TIMING_80MHZ_COMPLETED"
}
puts "ROUTE_PROBE_COMPLETED"
