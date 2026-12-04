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
    -filter {NAME =~ "*ramcal_single_trigger"}] "accepted AR trigger"]
set_property CONTROL.TRIGGER_MODE BASIC_ONLY $core
set_property CONTROL.TRIGGER_CONDITION AND $core
set_property CONTROL.CAPTURE_MODE ALWAYS $core
set_property CONTROL.DATA_DEPTH 1024 $core
set_property CONTROL.WINDOW_COUNT 1 $core
set_property CONTROL.TRIGGER_POSITION 16 $core
set_property TRIGGER_COMPARE_VALUE {eq1'b1} $trigger
file mkdir $output
run_hw_ila $core
puts "RAMCAL_SINGLE_ILA_ARMED"
flush stdout
wait_on_hw_ila -timeout 2 $core
set data [upload_hw_ila_data $core]
write_hw_ila_data -csv_file [file join $output single.csv] $data
close_hw_manager
