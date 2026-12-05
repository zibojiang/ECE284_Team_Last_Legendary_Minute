# Output-stationary AX7020 board run (Vivado 2018.3 hardware manager, batch).
# Volatile JTAG configuration of the PL only: no flash/eMMC/SD access.
# argv: bit ltx result_file cable_pattern runs
#   runs = "tw:case tw:case ...", started through VIO after the automatic
#   in-place case-0 run that follows configuration (tw 1 = tap-wise).
# Prints and writes one AX_HW_RESULT line per run (run=1 is the automatic run).
# VIO probes are found by TYPE and PROBE_PORT (see fpga/os_board_top.v):
#   in  0 status {tw, slot_ok, case[2:0], busy, done, fail, pass}
#       1 mismatches  2 checks  3 cycles  4 err_ticks  5 timeouts  6 proto
#       7 runs  8 first_fail  9 BUILD_ID
#   out 0 start (rising edge)  1 sel[3:0] = {tw, case[2:0]}
# The .ltx splits a constant probe such as BUILD_ID into one probe per bit;
# PROBE_PORT_BITS then gives the bit index, and 0 for a whole probe, so every
# value is reassembled as sum(value << PROBE_PORT_BITS).
proc ax_probes {vio type port} {
    set out {}
    foreach p [get_hw_probes -of_objects $vio] {
        if {[get_property TYPE $p] eq $type && [get_property PROBE_PORT $p] == $port} { lappend out $p }
    }
    if {![llength $out]} { error "no $type probe on port $port" }
    return $out
}
proc ax_value {vio port} {
    set v 0
    foreach p [ax_probes $vio vio_input $port] {
        set_property INPUT_VALUE_RADIX UNSIGNED $p
        set v [expr {$v + ([get_property INPUT_VALUE $p] << [get_property PROBE_PORT_BITS $p])}]
    }
    return $v
}
proc ax_read {vio} {
    refresh_hw_vio $vio
    set r [dict create]
    foreach {key port} {mismatches 1 checks 2 cycles 3 err_ticks 4 timeouts 5 proto 6 runs 7} {
        dict set r $key [ax_value $vio $port]
    }
    dict set r first_fail [format %08X [ax_value $vio 8]]
    dict set r build_id [format %08X [ax_value $vio 9]]
    set s [ax_value $vio 0]
    foreach {key bit} {pass 0 fail 1 done 2 busy 3 slot_ok 7 tw 8} { dict set r $key [expr {($s >> $bit) & 1}] }
    dict set r case [expr {($s >> 4) & 7}]
    return $r
}
proc ax_line {r} {
    set line "AX_HW_RESULT"
    foreach k {runs tw case slot_ok done busy pass fail mismatches checks cycles err_ticks timeouts proto
               first_fail build_id} {
        set name [expr {$k eq "runs" ? "run" : $k}]
        append line " $name=[dict get $r $k]"
    }
    return $line
}
proc ax_set {vio port value} {
    set ps [ax_probes $vio vio_output $port]
    if {[llength $ps] != 1} { error "expected one vio_output probe on port $port, got: $ps" }
    set p [lindex $ps 0]
    set_property OUTPUT_VALUE_RADIX UNSIGNED $p
    set_property OUTPUT_VALUE $value $p
    commit_hw_vio $p
}
proc ax_main {} {
    if {$::argc != 5} { error "usage: bit ltx result cable_pattern runs" }
    lassign $::argv bit ltx result pattern runs
    set f [open $result w]
    puts "AX_HW_TOOL [version -short]"
    open_hw
    connect_hw_server
    set targets [get_hw_targets -quiet]
    puts "AX_HW_TARGETS $targets"
    set sel [lsearch -all -inline $targets $pattern]
    if {[llength $sel] != 1} { error "need exactly one target matching $pattern, got: $targets" }
    current_hw_target [lindex $sel 0]
    open_hw_target
    set devs [get_hw_devices -quiet xc7z020*]
    puts "AX_HW_DEVICES [get_hw_devices -quiet]"
    if {[llength $devs] != 1} { error "need exactly one xc7z020 device, got: $devs" }
    set dev [lindex $devs 0]
    current_hw_device $dev
    set_property PROGRAM.FILE $bit $dev
    set_property PROBES.FILE $ltx $dev
    set_property FULL_PROBES.FILE $ltx $dev
    puts "AX_HW_PROGRAM bit=$bit"
    program_hw_devices $dev
    refresh_hw_device $dev
    puts "AX_HW_DONE_PIN [get_property REGISTER.CONFIG_STATUS.BIT14_DONE_PIN $dev]"
    set vios [get_hw_vios -of_objects $dev]
    if {[llength $vios] != 1} { error "need exactly one VIO, got: $vios" }
    set vio [lindex $vios 0]
    foreach p [get_hw_probes -of_objects $vio] {
        puts "AX_HW_PROBE name=$p type=[get_property TYPE $p] port=[get_property PROBE_PORT $p] bits=[get_property PROBE_PORT_BITS $p]"
    }
    # The longest run (tap-wise) takes 2320 cycles (under 0.1 ms); 200 ms is ample.
    after 200
    set line [ax_line [ax_read $vio]]
    puts $line; puts $f $line; flush $f
    foreach item $runs {
        lassign [split $item :] tw k
        set before [dict get [ax_read $vio] runs]
        ax_set $vio 1 [expr {8 * $tw + $k}]
        ax_set $vio 0 1
        ax_set $vio 0 0
        after 200
        set r [ax_read $vio]
        if {[dict get $r runs] != $before + 1} { error "run counter $before -> [dict get $r runs] after start" }
        set line [ax_line $r]
        puts $line; puts $f $line; flush $f
    }
    close $f
    close_hw_target
    disconnect_hw_server
    close_hw
    puts "AX_HW_SCRIPT_DONE"
}
if {[catch {ax_main} msg opts]} {
    puts "AX_HW_ERROR $msg"
    puts [dict get $opts -errorinfo]
    catch {close_hw_target}
    catch {disconnect_hw_server}
    exit 3
}
exit 0
