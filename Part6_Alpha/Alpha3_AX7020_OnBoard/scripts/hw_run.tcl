# Alpha3 on-board run (Vivado 2018.3 hardware manager, batch). Volatile JTAG
# configuration of the PL only: no flash/eMMC/SD access.
# argv: bit ltx result_file cable_pattern runs
#   runs = "s:m s:m ..." (sample 0..2, check_intermediate 0/1) started through VIO
# Prints/writes one A3_HW_RESULT line for the automatic run after configuration
# (run=1) and one per requested run.
# VIO probes are found by TYPE and port number (PROBE_PORT). probe_in7 is the
# constant BUILD_ID, which the .ltx splits into one probe per bit (<const0/1>).
proc a3_probes {vio type port} {
    set out {}
    foreach p [get_hw_probes -of_objects $vio] {
        if {[get_property TYPE $p] eq $type && [get_property PROBE_PORT $p] == $port} { lappend out $p }
    }
    return $out
}
proc a3_probe {vio type port} {
    set ps [a3_probes $vio $type $port]
    if {[llength $ps] != 1} { error "expected one $type probe on port $port, got: $ps" }
    return [lindex $ps 0]
}
proc a3_build_id {vio} {
    set id 0
    set n 0
    foreach p [a3_probes $vio vio_input 7] {
        if {![regexp {(\d+)} [get_property PROBE_PORT_BITS $p] -> bit]} { error "PROBE_PORT_BITS of $p" }
        set_property INPUT_VALUE_RADIX UNSIGNED $p
        set id [expr {$id | ([get_property INPUT_VALUE $p] << $bit)}]
        incr n
    }
    if {$n != 32} { error "BUILD_ID probe has $n bits" }
    return [format %08X $id]
}
proc a3_read {vio} {
    refresh_hw_vio $vio
    set r [dict create]
    foreach {key port} {status 0 mismatches 1 checks 2 cycles 3 watchdog 4 runs 5 first_fail 6} {
        set p [a3_probe $vio vio_input $port]
        if {$key eq "first_fail"} {
            set_property INPUT_VALUE_RADIX HEX $p
        } else {
            set_property INPUT_VALUE_RADIX UNSIGNED $p
        }
        dict set r $key [get_property INPUT_VALUE $p]
    }
    dict set r build_id [a3_build_id $vio]
    set s [dict get $r status]
    foreach {key bit} {pass 0 fail 1 done 2 busy 3 inter 4} { dict set r $key [expr {($s >> $bit) & 1}] }
    dict set r sample [expr {($s >> 5) & 3}]
    return $r
}
proc a3_line {r} {
    set line "A3_HW_RESULT"
    foreach k {runs sample inter done busy pass fail mismatches checks cycles watchdog first_fail build_id} {
        set name [expr {$k eq "runs" ? "run" : $k}]
        append line " $name=[dict get $r $k]"
    }
    return $line
}
proc a3_set {vio port value} {
    set p [a3_probe $vio vio_output $port]
    set_property OUTPUT_VALUE_RADIX UNSIGNED $p
    set_property OUTPUT_VALUE $value $p
    commit_hw_vio $p
}
proc a3_main {} {
    if {$::argc != 5} { error "usage: bit ltx result cable_pattern runs" }
    lassign $::argv bit ltx result pattern runs
    set f [open $result w]
    puts "A3_HW_TOOL [version -short]"
    open_hw
    connect_hw_server
    set targets [get_hw_targets -quiet]
    puts "A3_HW_TARGETS $targets"
    set sel [lsearch -all -inline $targets $pattern]
    if {[llength $sel] != 1} { error "need exactly one target matching $pattern, got: $targets" }
    current_hw_target [lindex $sel 0]
    open_hw_target
    set devs [get_hw_devices -quiet xc7z020*]
    puts "A3_HW_DEVICES [get_hw_devices -quiet]"
    if {[llength $devs] != 1} { error "need exactly one xc7z020 device, got: $devs" }
    set dev [lindex $devs 0]
    current_hw_device $dev
    set_property PROGRAM.FILE $bit $dev
    set_property PROBES.FILE $ltx $dev
    set_property FULL_PROBES.FILE $ltx $dev
    puts "A3_HW_PROGRAM bit=$bit"
    program_hw_devices $dev
    refresh_hw_device $dev
    puts "A3_HW_DONE_PIN [get_property REGISTER.CONFIG_STATUS.BIT14_DONE_PIN $dev]"
    set vios [get_hw_vios -of_objects $dev]
    if {[llength $vios] != 1} { error "need exactly one VIO, got: $vios" }
    set vio [lindex $vios 0]
    foreach p [get_hw_probes -of_objects $vio] {
        puts "A3_HW_PROBE name=$p type=[get_property TYPE $p] port=[get_property PROBE_PORT $p] bits=[get_property PROBE_PORT_BITS $p]"
    }
    after 200
    set line [a3_line [a3_read $vio]]
    puts $line; puts $f $line; flush $f
    foreach item $runs {
        lassign [split $item :] s m
        set before [dict get [a3_read $vio] runs]
        a3_set $vio 1 $s
        a3_set $vio 2 $m
        a3_set $vio 0 1
        a3_set $vio 0 0
        after 200
        set r [a3_read $vio]
        if {[dict get $r runs] != $before + 1} { error "run counter $before -> [dict get $r runs] after start" }
        set line [a3_line $r]
        puts $line; puts $f $line; flush $f
    }
    # leave the board on sample 0 / check_intermediate (LEDs show its result)
    a3_set $vio 1 0
    a3_set $vio 2 1
    a3_set $vio 0 1
    a3_set $vio 0 0
    after 200
    set line [string map {A3_HW_RESULT A3_HW_FINAL} [a3_line [a3_read $vio]]]
    puts $line
    puts $f $line
    close $f
    close_hw_target
    disconnect_hw_server
    close_hw
    puts "A3_HW_SCRIPT_DONE"
}
if {[catch {a3_main} msg opts]} {
    puts "A3_HW_ERROR $msg"
    puts [dict get $opts -errorinfo]
    catch {close_hw_target}
    catch {disconnect_hw_server}
    exit 3
}
exit 0
