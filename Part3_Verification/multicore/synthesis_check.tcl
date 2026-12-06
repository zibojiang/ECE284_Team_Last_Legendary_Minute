# One-core (or explicitly selected core-count) out-of-context synthesis check.
# Inputs are a frozen source list prepared with run_autonomous.stage_sources.
# This checks synthesizability, inferred latches, black boxes and LUT loops.
# It does not place/route, measure achieved frequency, or program hardware.
# Usage: vivado -mode batch -source synthesis_check.tcl -tclargs \
#        <source-list.txt> <evidence-directory> <work-directory> <core-count>
if {$argc != 4} {
    error "Expected source list, evidence directory, work directory and core count"
}
set source_list [file normalize [lindex $argv 0]]
set evidence [file normalize [lindex $argv 1]]
set work_dir [file normalize [lindex $argv 2]]
set core_count [lindex $argv 3]
if {$core_count ni {1 2 4}} { error "Core count must be 1, 2 or 4" }
file mkdir $evidence
set handle [open $source_list r]
set sources [split [string trim [read $handle]] "\n"]
close $handle
foreach source $sources {
    if {![file isfile $source]} { error "Missing frozen source: $source" }
}
set part xc7z020clg400-2
create_project -in_memory -part $part
read_verilog $sources
synth_design -top autonomous_multicore -part $part -mode out_of_context \
    -generic NUM_CORES=$core_count -flatten_hierarchy rebuilt
# A reference clock permits structural timing diagnostics. No achieved timing
# or Fmax claim is made from this unplaced synthesis result.
create_clock -name clk -period 10 [get_ports clk]
report_utilization -file [file join $evidence utilization.rpt]
check_timing -verbose -file [file join $evidence check_timing.rpt]
set loop_checks [get_drc_checks -quiet LUTLP-1]
if {[llength $loop_checks] != 1} { error "LUTLP-1 check is unavailable" }
report_drc -checks $loop_checks -file [file join $evidence combinational_loops.rpt]
set loop_violations [get_drc_violations -quiet]
set latch_cells [get_cells -quiet -hier -filter {REF_NAME == LDCE || REF_NAME == LDPE}]
set black_boxes [get_cells -quiet -hier -filter {IS_BLACKBOX == 1}]
set handle [open [file join $evidence synthesis_metrics.json] w]
puts $handle "{"
puts $handle "  \"vivado_version\": \"[version -short]\","
puts $handle "  \"part\": \"$part\","
puts $handle "  \"top\": \"autonomous_multicore\","
puts $handle "  \"cores\": $core_count,"
puts $handle "  \"out_of_context_synthesis_completed\": true,"
puts $handle "  \"latch_cells\": [llength $latch_cells],"
puts $handle "  \"black_boxes\": [llength $black_boxes],"
puts $handle "  \"lutlp1_violations\": [llength $loop_violations],"
puts $handle "  \"placed_or_routed\": false"
puts $handle "}"
close $handle
write_checkpoint -force [file join $work_dir synthesis.dcp]
if {[llength $latch_cells] || [llength $black_boxes] || [llength $loop_violations]} {
    error "Synthesis completed with structural findings; inspect the recorded reports"
}
puts "AUTONOMOUS_SYNTHESIS_CHECK_PASS cores=$core_count latches=0 black_boxes=0 LUTLP1=0"
exit 0
