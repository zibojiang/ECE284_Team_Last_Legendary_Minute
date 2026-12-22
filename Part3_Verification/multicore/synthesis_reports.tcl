# Read-only cost reports from the checkpoint that synthesis_check.tcl wrote.
# Adds per-instance utilization and post-synthesis timing of the same netlist.
# The timing is estimated on an unplaced, unrouted design without clock-tree or
# I/O delays. Use it only to compare two controllers under this one script; it
# is not an achieved or achievable Fmax.
# Usage: vivado -mode batch -source synthesis_reports.tcl -tclargs \
#        <synthesis.dcp> <evidence-directory>
if {$argc != 2} {
    error "Expected synthesized checkpoint and evidence directory"
}
set checkpoint [file normalize [lindex $argv 0]]
set evidence [file normalize [lindex $argv 1]]
if {![file isfile $checkpoint]} { error "Missing checkpoint: $checkpoint" }
file mkdir $evidence
open_checkpoint $checkpoint
if {[llength [get_clocks -quiet clk]] != 1} {
    create_clock -name clk -period 10 [get_ports clk]
}
set period [get_property PERIOD [get_clocks clk]]
report_utilization -hierarchical -file [file join $evidence utilization_hierarchical.rpt]
report_timing_summary -delay_type max -max_paths 1 \
    -file [file join $evidence timing_summary_post_synthesis.rpt]

set controller [get_cells -quiet -hier -filter {NAME =~ *sequencer/* && IS_SEQUENTIAL == 1}]
if {[llength $controller] == 0} { error "No sequencer registers found in the netlist" }

proc path_json {paths} {
    if {[llength $paths] == 0} { return "null" }
    set path [lindex $paths 0]
    set fields [list \
        "\"slack_ns\": [get_property SLACK $path]" \
        "\"datapath_delay_ns\": [get_property DATAPATH_DELAY $path]" \
        "\"logic_levels\": [get_property LOGIC_LEVELS $path]" \
        "\"startpoint\": \"[get_property STARTPOINT_PIN $path]\"" \
        "\"endpoint\": \"[get_property ENDPOINT_PIN $path]\""]
    return "{[join $fields {, }]}"
}

# Host ports carry no I/O delays, so these are register-to-register paths.
set overall [get_timing_paths -quiet -setup -max_paths 1 -nworst 1]
set from_controller [get_timing_paths -quiet -setup -max_paths 1 -nworst 1 -from $controller]
set to_controller [get_timing_paths -quiet -setup -max_paths 1 -nworst 1 -to $controller]
report_timing -setup -max_paths 1 -nworst 1 \
    -file [file join $evidence worst_path_overall.rpt]
report_timing -setup -max_paths 1 -nworst 1 -from $controller \
    -file [file join $evidence worst_path_from_sequencer.rpt]
report_timing -setup -max_paths 1 -nworst 1 -to $controller \
    -file [file join $evidence worst_path_to_sequencer.rpt]

set handle [open [file join $evidence timing_metrics.json] w]
puts $handle "{"
puts $handle "  \"vivado_version\": \"[version -short]\","
puts $handle "  \"design_state\": \"synthesized, unplaced, unrouted\","
puts $handle "  \"clock_period_ns\": $period,"
puts $handle "  \"sequencer_registers\": [llength $controller],"
puts $handle "  \"worst_setup_path\": [path_json $overall],"
puts $handle "  \"worst_setup_path_from_sequencer\": [path_json $from_controller],"
puts $handle "  \"worst_setup_path_to_sequencer\": [path_json $to_controller]"
puts $handle "}"
close $handle
puts "SYNTHESIS_REPORTS_DONE sequencer_registers=[llength $controller]"
exit 0
