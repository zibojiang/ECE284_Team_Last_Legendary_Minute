# Part 5 Quartus Prime 19.1 flow for top = corelet (map, fit, sta, pow in one execute_flow).
# Run only from a package made by fpga/scripts/prepare_course_quartus.py:
#   quartus_sh -t compile.tcl
# The package holds rtl/, corelet.sdc and ports.tcl, all derived from hardware/ (the corelet
# instantiation closure of hardware/filelists/corelet.f and the hardware/rtl/corelet.v port list).
# Nothing in this file names a corelet port: the lists come from ports.tcl.
# Quartus 19.1 behavior this flow relies on:
#  - wildcard targets (bus[*]) on POWER_* assignments are ignored (Critical Warning 136017), so the
#    20% toggle rate is assigned per bit;
#  - per-bit POWER assignments on virtual pins are accepted ("Node assignment" in Signal Activities).
proc course_validate_assignment_names {source_text} {
    set required(global) {}
    set required(instance) {}
    foreach {full kind name} [regexp -all -inline {set_(global|instance)_assignment[ \t]+-name[ \t]+([A-Z0-9_]+)} $source_text] {
        lappend required($kind) $name
    }
    set missing {}
    foreach kind {global instance} {
        set available [get_all_assignment_names -type $kind -family {Cyclone IV GX}]
        foreach name [lsort -unique $required($kind)] {
            if {[lsearch -exact $available $name] < 0} {
                puts stderr "COURSE_ASSIGNMENT_NAME_MISSING=$kind/$name"
                lappend missing "$kind/$name"
            } else {
                puts "COURSE_ASSIGNMENT_NAME_OK=$kind/$name"
            }
        }
    }
    if {[llength $missing] > 0} {error "Unsupported assignment names: [join $missing {, }]"}
}

proc course_apply_setting {args} {
    set failed [catch {uplevel 1 $args} detail]
    if {$failed || [regexp -nocase {not supported in this edition} $detail]} {
        lappend ::course_assignment_errors [list $args $detail]
        puts stderr "COURSE_SETTING_ERROR=$args | $detail"
    }
}

if {[catch {
    load_package project
    load_package device
    load_package flow
    if {![regexp {(^|[^0-9])19\.1([.]|[^0-9]|$)} $quartus(version)]} {
        error "Required Quartus Prime 19.1; actual=$quartus(version)"
    }
    set part EP4CGX150DF31I7AD
    if {[lsearch -exact [get_part_list] $part] < 0} {
        error "Exact course part absent; no suffix substitution allowed: $part"
    }
    set family_info [get_part_info -family $part]
    if {$family_info ne "Cyclone IV GX" &&
        !([llength $family_info] == 1 && [lindex $family_info 0] eq "Cyclone IV GX")} {
        error "Installed family does not match Cyclone IV GX: [list $family_info]"
    }
    set input_dir [file dirname [file normalize [info script]]]
    source [file join $input_dir ports.tcl]
    set input_script [open [file join $input_dir compile.tcl] r]
    set input_text [read $input_script]
    close $input_script
    course_validate_assignment_names $input_text
    set project_dir [file join $input_dir project]
    if {[file exists $project_dir]} {error "Refusing to reuse project directory: $project_dir"}
    file mkdir $project_dir
    cd $project_dir
    project_new course_corelet
    set ::course_assignment_errors {}
    course_apply_setting set_global_assignment -name FAMILY "Cyclone IV GX"
    course_apply_setting set_global_assignment -name DEVICE $part
    course_apply_setting set_global_assignment -name TOP_LEVEL_ENTITY $course_top
    foreach {name value} $course_parameters {
        course_apply_setting set_parameter -name $name $value
    }
    foreach source $course_rtl_files {
        course_apply_setting set_global_assignment -name VERILOG_FILE [file join $input_dir rtl $source]
    }
    course_apply_setting set_global_assignment -name SDC_FILE [file join $input_dir corelet.sdc]
    course_apply_setting set_global_assignment -name PROJECT_OUTPUT_DIRECTORY output_files
    course_apply_setting set_global_assignment -name SEED 1
    # Shared server: at most 4 threads.
    course_apply_setting set_global_assignment -name NUM_PARALLEL_PROCESSORS 4
    course_apply_setting set_global_assignment -name TIMING_ANALYZER_MULTICORNER_ANALYSIS ON
    # corelet's wide SRAM/instruction/status buses (count in ports.tcl) are virtual pins.
    # Only the clock is a physical pin. This is a corelet-only fit, not a board pinout.
    foreach port $course_virtual_ports {
        course_apply_setting set_instance_assignment -name VIRTUAL_PIN ON -to $port
    }
    # 20% input activity = POWER_TOGGLE_RATE_PERCENTAGE 20 = 0.2 transitions per clock period of the
    # SDC clock (10 Mtransitions/s at 50 MHz), not a 20% duty cycle. Static probability 0.5.
    # Internal nodes are vectorless-propagated from these inputs (no simulation input files).
    course_apply_setting set_global_assignment -name FLOW_ENABLE_POWER_ANALYZER ON
    course_apply_setting set_global_assignment -name POWER_USE_INPUT_FILES OFF
    course_apply_setting set_global_assignment -name POWER_USE_PVA ON
    course_apply_setting set_global_assignment -name POWER_DEFAULT_INPUT_IO_TOGGLE_RATE "20%"
    course_apply_setting set_global_assignment -name POWER_REPORT_SIGNAL_ACTIVITY ON
    foreach port $course_toggle_inputs {
        course_apply_setting set_instance_assignment -name POWER_TOGGLE_RATE_PERCENTAGE 20 -to $port
        course_apply_setting set_instance_assignment -name POWER_STATIC_PROBABILITY 0.5 -to $port
    }
    # Active-high synchronous reset stays inactive during the estimated workload.
    foreach port $course_inactive_inputs {
        course_apply_setting set_instance_assignment -name POWER_TOGGLE_RATE 0 -to $port
        course_apply_setting set_instance_assignment -name POWER_STATIC_PROBABILITY 0 -to $port
    }
    if {[llength $::course_assignment_errors] > 0} {
        error "[llength $::course_assignment_errors] setting(s) rejected; compile flow not started"
    }
    course_apply_setting export_assignments
    if {[llength $::course_assignment_errors] > 0} {error "Assignment export rejected; compile flow not started"}
    puts "COURSE_SETTINGS_ACCEPTED target=$part version=$quartus(version)"
    execute_flow -compile
    foreach stage {map fit sta pow} {
        set report [file join output_files course_corelet.$stage.rpt]
        if {![file exists $report] || [file size $report] == 0} {
            error "Required nonempty report absent: $report"
        }
    }
    project_close
    puts "COURSE_CORELET_FLOW_COMPLETE_REPORT_REVIEW_REQUIRED"
} failure]} {
    puts stderr "COURSE_CORELET_ERROR: $failure"
    catch {project_close}
    qexit -error
}
qexit -success
