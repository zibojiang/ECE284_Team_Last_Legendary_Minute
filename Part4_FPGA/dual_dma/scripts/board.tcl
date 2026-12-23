# XSCT side of board.py. hw_server must listen on 127.0.0.1:3121.
#   scan SERIAL                          list the devices, change nothing
#   run  SERIAL BIT HDF INIT ELF OUT WORDS
#        reset, load the PL and the program over JTAG, let it run, save its
#        result record. Everything is volatile, no flash is written.
# XSCT 2018.3 may exit 0 after an error, so board.py checks the marker lines.
set record_base 0x01000000

proc find_board {serial} {
    set cpu {}
    set pl {}
    targets -filter {name =~ "*Cortex-A9*"} -timeout 10
    foreach item [targets -target-properties] {
        if {![dict exists $item jtag_cable_serial] || [dict get $item jtag_cable_serial] ne $serial} {continue}
        if {[dict get $item name] eq "ARM Cortex-A9 MPCore #0"} {lappend cpu [dict get $item target_id]}
        if {[dict get $item name] eq "xc7z020"} {lappend pl [dict get $item target_id]}
    }
    if {[llength $cpu] != 1 || [llength $pl] != 1} {error "No single AX7020 on cable $serial: CPU=$cpu PL=$pl"}
    return [list $cpu $pl]
}
proc scan {serial} {
    puts [jtag targets]
    puts [targets]
    lassign [find_board $serial] cpu pl
    puts "BOARD_FOUND serial=$serial cpu0=$cpu pl=$pl"
}
proc run {serial bit hdf init elf out words} {
    global record_base
    find_board $serial
    targets -set -filter {name =~ "ARM Cortex-A9 MPCore #0"}
    rst -system
    after 3000
    lassign [find_board $serial] cpu pl
    targets -set $cpu
    if {![string match "Stopped*" [state]]} {stop}
    targets -set $pl
    fpga -file $bit
    targets -set $cpu
    uplevel #0 [list source $init]
    ps7_init
    ps7_post_config
    loadhw -hw $hdf
    puts "ACCEL_ID=[format 0x%08x [mrd -value 0x43C00000]]"
    dow $elf
    mwr $record_base 0 4
    con
    # The program needs well under a second. The CPU is stopped only once, after
    # that, so that the debugger cannot disturb the measured runs.
    after 4000
    stop
    puts "RECORD_STATE=[mrd -value [expr {$record_base+4}]]"
    mrd -bin -file $out -size w $record_base $words
    puts "BOARD_RUN_COMPLETED"
}
if {[catch {
    puts "SDK_VERSION=[version]"
    connect -url TCP:127.0.0.1:3121
    [lindex $argv 0] {*}[lrange $argv 1 end]
    disconnect
} message options]} {
    puts "ERROR: board access failed: $message"
    puts [dict get $options -errorinfo]
    catch {disconnect}
    exit 1
}
exit 0
