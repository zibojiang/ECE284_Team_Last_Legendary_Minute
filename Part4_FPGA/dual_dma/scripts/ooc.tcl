# Out-of-context implementation of dual_dma_top at 10 ns.
# Same steps and default directives as packed-ooc/c8-idx/run.tcl. Only the top,
# the clock port and the source list differ. Run it in a folder prepared by
# build.py, which holds sources.txt, clk.xdc and rtl/.
set_param general.maxThreads 4
set f [open sources.txt r]
set srcs [split [string trim [read $f]] "\n"]
close $f
if {[llength $srcs] != 14} {error "Expected 14 Verilog files"}
foreach f $srcs {read_verilog $f}
read_xdc clk.xdc
synth_design -top dual_dma_top -part xc7z020clg400-2 -mode out_of_context -flatten_hierarchy rebuilt
if {[llength [get_clocks aclk]] != 1} {error "Clock missing"}
report_utilization -file synth_util.rpt
report_utilization -hierarchical -hierarchical_depth 3 -file synth_util_hier.rpt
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
# Paths of the new logic: the registered host port and both stream buffers.
set host [get_cells -hier -regexp -filter {NAME =~ ".*cluster[01]/(host|park)_.*_reg.*"}]
set stream [get_cells -hier -regexp -filter {NAME =~ ".*cluster[01]/(input|result)_fifo/.*" && IS_SEQUENTIAL}]
puts "HOST_CELLS=[llength $host] STREAM_CELLS=[llength $stream]"
report_timing -from $host -max_paths 4 -file timing_from_host.rpt
report_timing -to $host -max_paths 4 -file timing_to_host.rpt
report_timing -to $stream -max_paths 4 -file timing_to_stream.rpt
report_drc -file drc.rpt
report_utilization -file util.rpt
report_utilization -hierarchical -file util_hier.rpt
report_ram_utilization -file util_ram.rpt
report_clocks -file clocks.rpt
check_timing -verbose -file checks.rpt
report_drc -checks {LUTLP-1} -file loops.rpt
set file [open metrics.txt w]
puts $file "version=[version -short]"
puts $file "clock_period_ns=[get_property PERIOD [get_clocks aclk]]"
foreach delay {max min} {
    set path [get_timing_paths -delay_type $delay -max_paths 1]
    foreach attr {SLACK STARTPOINT_PIN ENDPOINT_PIN DATAPATH_DELAY LOGIC_LEVELS} {
        puts $file "$delay.$attr=[get_property $attr $path]"
    }
}
close $file
write_checkpoint -force routed.dcp
puts "ROUTE_PROBE_COMPLETED"
