if {[version -short] ne "2022.2" || $argc != 4} {
    error "Usage with Vivado 2022.2: capture.tcl HW_SERVER DEVICE_NAME PROBES_LTX NEW_OUTPUT_DIR"
}
lassign $argv server device_name ltx output
if {![file readable $ltx] || [file exists $output]} {
    error "Expected a readable LTX and a new capture directory"
}
proc require_one {items description} {
    if {[llength $items] != 1} { error "Expected one $description, found: $items" }
    return [lindex $items 0]
}
proc sampler_status {probes} {
    if {[llength $probes] == 1} {
        return [expr 0x[get_property INPUT_VALUE [lindex $probes 0]]]
    }
    set ready {}
    set errors {}
    foreach probe $probes {
        set name [file tail [get_property NAME $probe]]
        set value [expr 0x[get_property INPUT_VALUE $probe]]
        switch -- $name {
            ready_c { set ready $value }
            errors { set errors $value }
            default { error "Unexpected sampler input probe: $name" }
        }
    }
    if {$ready ni {0 1} || $errors eq {} || $errors < 0 || $errors > 7} {
        error "Invalid or missing split sampler status probes"
    }
    return [expr {($ready << 3) | $errors}]
}
open_hw_manager
connect_hw_server -url $server
open_hw_target [require_one [get_hw_targets -quiet] "XVC target"]
set device [require_one [get_hw_devices -quiet $device_name] "device $device_name"]
current_hw_device $device
set_property PROBES.FILE [file normalize $ltx] $device
refresh_hw_device $device
set core [require_one [get_hw_ilas -of_objects $device] "single ILA"]
if {![string match "*/ramcal_single_ila_i" [get_property CELL_NAME $core]]} {
    error "Unexpected ILA instance"
}
set trigger [require_one [get_hw_probes -of_objects $core \
    -filter {NAME =~ "*ramcal_single_trigger"}] "benchmark trigger"]
set_property CONTROL.TRIGGER_MODE BASIC_ONLY $core
set_property CONTROL.TRIGGER_CONDITION AND $core
set_property CONTROL.CAPTURE_MODE ALWAYS $core
set marker [get_hw_probes -quiet -of_objects $core -filter {NAME =~ "*ramcal_c_marker"}]
set suite [get_hw_probes -quiet -of_objects $core -filter {NAME =~ "*ramcal_suite_axi*"}]
set depth [expr {[llength $suite] == 1 ? 2048 : 1024}]
set_property CONTROL.DATA_DEPTH $depth $core
set_property CONTROL.WINDOW_COUNT 1 $core
set position [expr {[llength $marker] == 1 ? 384 : 16}]
set_property CONTROL.TRIGGER_POSITION $position $core
set_property TRIGGER_COMPARE_VALUE {eq1'b1} $trigger
file mkdir $output
# U250 suite VIO creates a clean capture epoch after the host's BO sync.
set arm_vio [get_hw_vios -quiet -of_objects $device -filter {CELL_NAME =~ "*ramcal_single_events_i*control"}]
if {[llength $arm_vio] > 1} { error "Ambiguous sampler control VIO" }
if {[info exists ::env(RAMCAL_REARM_REQUIRED)] && [llength $arm_vio] != 1} {
    error "This acquisition requires the rearmable U250 sampler"
}
if {[llength $arm_vio] == 1} {
    set arm_probe [require_one [get_hw_probes -of_objects $arm_vio -filter {TYPE == vio_output}] "sampler arm"]
    set status_probes [get_hw_probes -of_objects $arm_vio -filter {TYPE == vio_input}]
    if {![llength $status_probes]} { error "Missing sampler input probes" }
    set_property OUTPUT_VALUE 0 $arm_probe
    commit_hw_vio $arm_probe
    after 100
    refresh_hw_vio $arm_vio
    if {[sampler_status $status_probes] != 0} {
        error "Sampler did not clear while disarmed"
    }
    set_property OUTPUT_VALUE 1 $arm_probe
    commit_hw_vio $arm_probe
    set ready 0
    for {set attempt 0} {$attempt < 50} {incr attempt} {
        after 20
        refresh_hw_vio $arm_vio
        set status [sampler_status $status_probes]
        if {$status & 7} { error "Sampler arm failed, error bits: $status" }
        if {$status == 8} { set ready 1; break }
    }
    if {!$ready} { error "Sampler ready timeout" }
    puts "RAMCAL_SAMPLER_READY"
    flush stdout
}
run_hw_ila $core
puts "RAMCAL_SINGLE_ILA_ARMED"
flush stdout
wait_on_hw_ila -timeout 2 $core
if {[llength $arm_vio] == 1} {
    refresh_hw_vio $arm_vio
    set status [sampler_status $status_probes]
    set status_file [open [file join $output sampler-status.txt] w]
    puts $status_file $status
    close $status_file
}
set data [upload_hw_ila_data $core]
write_hw_ila_data -csv_file [file join $output single.csv] $data
if {[llength $marker] == 1} {
    write_hw_ila_data -vcd_file [file join $output single.vcd] $data
}
if {[llength $arm_vio] == 1 && $status != 8} {
    error "Sampler became invalid during acquisition: $status"
}
if {[llength $arm_vio] == 1} {
    set_property OUTPUT_VALUE 0 $arm_probe
    commit_hw_vio $arm_probe
}
close_hw_manager
