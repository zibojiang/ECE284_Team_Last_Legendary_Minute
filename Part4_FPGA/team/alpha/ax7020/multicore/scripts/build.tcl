# Multicore AX7020 self-test, Vivado 2018.3 non-project build:
# VIO IP -> synth -> impl -> reports -> bitstream + debug probes (written only
# when setup and hold timing are met). Driven by run_build.py; every path must
# be ASCII without spaces. Same flow as ../../baseline/scripts/build.tcl; the
# top is mc_board_top and the VIO has 12 inputs (adds commands and first_cycle).
# argv: out_dir sources_file xdc mem_dir clk_div build_id_hex mode(synth|full)
proc ax_metric {f key value} { puts $f "$key=$value"; puts "AX_METRIC $key=$value" }

proc ax_main {} {
    if {$::argc != 7} { error "usage: out sources xdc mem_dir clk_div build_id_hex synth|full" }
    lassign $::argv out sources xdc mem_dir clk_div build_id mode
    if {![string match "2018.3*" [version -short]]} { error "validated for Vivado 2018.3 only" }
    set part xc7z020clg400-2
    file mkdir $out $out/ip
    set_param general.maxThreads 4
    create_project -in_memory -part $part

    # VIO: 12 inputs (status, counters, first_fail, BUILD_ID, commands, first_cycle), 2 outputs (start, case)
    create_ip -name vio -vendor xilinx.com -library ip -version 3.0 -module_name vio_mc -dir $out/ip
    set_property -dict [list CONFIG.C_NUM_PROBE_IN {12} CONFIG.C_NUM_PROBE_OUT {2} \
        CONFIG.C_PROBE_IN0_WIDTH {8} CONFIG.C_PROBE_IN1_WIDTH {16} CONFIG.C_PROBE_IN2_WIDTH {16} \
        CONFIG.C_PROBE_IN3_WIDTH {32} CONFIG.C_PROBE_IN4_WIDTH {16} CONFIG.C_PROBE_IN5_WIDTH {16} \
        CONFIG.C_PROBE_IN6_WIDTH {16} CONFIG.C_PROBE_IN7_WIDTH {16} CONFIG.C_PROBE_IN8_WIDTH {32} \
        CONFIG.C_PROBE_IN9_WIDTH {32} CONFIG.C_PROBE_IN10_WIDTH {16} CONFIG.C_PROBE_IN11_WIDTH {16} \
        CONFIG.C_PROBE_OUT0_WIDTH {1} CONFIG.C_PROBE_OUT1_WIDTH {3}] [get_ips vio_mc]
    generate_target all [get_ips vio_mc]
    synth_ip [get_ips vio_mc]

    set fd [open $sources r]
    foreach src [split [read $fd] "\n"] {
        set src [string trim $src]
        if {$src ne ""} { read_verilog $src }
    }
    close $fd
    read_xdc $xdc
    synth_design -top mc_board_top -part $part \
        -generic MEM_DIR=$mem_dir -generic CLK_DIV=$clk_div -generic BUILD_ID=32'h$build_id
    write_checkpoint -force $out/synth.dcp
    report_utilization -file $out/synth_utilization.rpt
    report_utilization -hierarchical -file $out/synth_utilization_hier.rpt
    if {$mode eq "synth"} { puts "AX_BUILD_DONE mode=synth"; return }

    opt_design
    place_design
    phys_opt_design
    route_design
    write_checkpoint -force $out/route.dcp
    report_utilization -file $out/route_utilization.rpt
    report_utilization -hierarchical -file $out/route_utilization_hier.rpt
    report_timing_summary -delay_type min_max -report_unconstrained -check_timing_verbose \
        -max_paths 10 -file $out/route_timing_summary.rpt
    report_clock_utilization -file $out/route_clock_utilization.rpt
    report_route_status -file $out/route_status.rpt
    report_drc -file $out/route_drc.rpt
    report_power -file $out/route_power.rpt
    report_clocks -file $out/route_clocks.rpt

    set f [open $out/metrics.txt w]
    set ok 1
    foreach {kind label} {-setup setup -hold hold} {
        set p [get_timing_paths $kind -max_paths 1 -nworst 1]
        set slack [get_property SLACK $p]
        ax_metric $f ${label}_wns_ns $slack
        ax_metric $f ${label}_endpoint [get_property ENDPOINT_PIN $p]
        if {$slack eq "" || $slack < 0} { set ok 0 }
    }
    set clk [get_clocks -of_objects [get_pins u_bufg/O]]
    ax_metric $f core_clock [get_property NAME $clk]
    ax_metric $f core_clock_period_ns [get_property PERIOD $clk]
    ax_metric $f unrouted_nets [llength [get_nets -quiet -hierarchical -filter {ROUTE_STATUS == UNROUTED}]]
    ax_metric $f timing_met $ok
    close $f
    if {!$ok} { puts "AX_BUILD_DONE mode=full timing_met=0 (no bitstream)"; return }
    write_bitstream -force $out/mc_board_top.bit
    write_debug_probes -force $out/mc_board_top.ltx
    puts "AX_BUILD_DONE mode=full timing_met=1"
}
if {[catch {ax_main} msg opts]} {
    puts "AX_BUILD_ERROR $msg"
    puts [dict get $opts -errorinfo]
    exit 3
}
exit 0
