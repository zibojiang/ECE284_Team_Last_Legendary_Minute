# Supplementary timing view (does not replace the official course_corelet.sta.rpt):
# re-run the Timing Analyzer on the finished post-fit database with every virtual-pin path cut
# (set_false_path from/to all non-clock ports), so the Fmax summary covers only register-to-register
# paths inside corelet. prepare_course_quartus.py copies this file into every package; run it
# inside a finished package:  quartus_sta -t reg2reg_sta.tcl
# Output: reg2reg/<operating condition>.fmax.txt, .setup.txt, .hold.txt
set input_dir [file dirname [file normalize [info script]]]
source [file join $input_dir ports.tcl]
set out_dir [file join $input_dir reg2reg]
file mkdir $out_dir
cd [file join $input_dir project]
project_open course_corelet
create_timing_netlist
read_sdc
set io [get_ports -nowarn $course_virtual_ports]
set_false_path -from $io
set_false_path -to $io
update_timing_netlist
foreach_in_collection oc [get_available_operating_conditions] {
    set name [get_operating_conditions_info $oc -display_name]
    set tag [string map {" " _} $name]
    set_operating_conditions $oc
    update_timing_netlist
    puts "REG2REG_CONDITION=$name"
    report_clock_fmax_summary -file [file join $out_dir $tag.fmax.txt]
    report_timing -setup -npaths 3 -detail summary -file [file join $out_dir $tag.setup.txt]
    report_timing -hold -npaths 3 -detail summary -file [file join $out_dir $tag.hold.txt]
}
delete_timing_netlist
project_close
