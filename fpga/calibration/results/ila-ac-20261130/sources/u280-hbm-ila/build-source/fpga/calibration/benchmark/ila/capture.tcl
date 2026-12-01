# The benchmark host loads the xclbin and pauses before starting the kernel.
if {[version -short] ne "2022.2"} { error "Capture requires Vivado 2022.2" }
if {[llength $argv] != 4} {
    error "Usage: capture.tcl HW_SERVER DEVICE_NAME PROBES_LTX NEW_OUTPUT_DIR"
}
lassign $argv server device_name ltx output
if {![file readable $ltx] || [file exists $output]} {
    error "Expected a readable LTX and a new capture directory"
}
file mkdir $output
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
foreach tap {a c} {
    set filter [format {CELL_NAME =~ "*/ramcal_%s_ila_i"} $tap]
    set core($tap) [require_one [get_hw_ilas -of_objects $device -filter $filter] "ILA at tap $tap"]
    set filter [format {NAME =~ "*ramcal_%s_trigger"} $tap]
    set trigger [require_one [get_hw_probes -of_objects $core($tap) -filter $filter] "trigger at tap $tap"]
    set_property CONTROL.TRIGGER_MODE BASIC_ONLY $core($tap)
    set_property CONTROL.TRIGGER_CONDITION AND $core($tap)
    set_property CONTROL.CAPTURE_MODE ALWAYS $core($tap)
    set_property CONTROL.DATA_DEPTH 1024 $core($tap)
    set_property CONTROL.WINDOW_COUNT 1 $core($tap)
    set_property CONTROL.TRIGGER_POSITION 16 $core($tap)
    set_property TRIGGER_COMPARE_VALUE {eq1'b1} $trigger
}
foreach tap {a c} { run_hw_ila $core($tap) }
puts "RAMCAL_ILAS_ARMED"
flush stdout
foreach tap {a c} {
    wait_on_hw_ila -timeout 2 $core($tap)
    set data [upload_hw_ila_data $core($tap)]
    write_hw_ila_data -csv_file [file join $output "${tap}.csv"] $data
}
close_hw_manager
