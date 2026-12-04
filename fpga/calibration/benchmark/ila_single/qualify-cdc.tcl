# Characterize the AR and R observation paths in the original routed design.
if {[version -short] ne "2022.2" || $argc != 2} {
    error "Usage with Vivado 2022.2: qualify-cdc.tcl HW_DIR OUTPUT_DIR"
}
lassign $argv hw output
set checkpoint [file join $hw temp link vivado vpl prj prj.runs impl_1 level0_wrapper_routed.dcp]
open_checkpoint $checkpoint
source [file join $hw ila-single bind.tcl]
ramcal_single_bind 0

set events [ramcal_single_one [get_cells -quiet -hier -filter     {NAME =~ "*/ramcal_single_events_i"}] "controller event sampler"]
set ila [ramcal_single_one [get_cells -quiet -hier -filter     {NAME =~ "*/ramcal_single_ila_i"}] "single ILA"]
proc exact_cell {name} {
    return [ramcal_single_one [get_cells -quiet -hier -filter [format {NAME == "%s"} $name]] $name]
}
proc pin_clock {pin} {
    return [ramcal_single_one [get_clocks -quiet -of_objects $pin] "clock at $pin"]
}
proc timing_to_file {file from to delay extra} {
    set paths [get_timing_paths -from $from -to $to -delay_type $delay -max_paths 1 {*}$extra]
    if {[llength $paths] != 1} { error "Expected one $delay path from $from to $to" }
    report_timing -of_objects $paths -path_type full_clock_expanded -file $file
    puts "RAMCAL_CDC_PATH [file tail $file] datapath_ns=[get_property DATAPATH_DELAY [lindex $paths 0]]"
}

set accelerator_clock [pin_clock [ramcal_single_pin $ila/clk]]
set controller_clock [pin_clock [ramcal_single_pin $events/c_clk]]
foreach domain {A C} clock [list $accelerator_clock $controller_clock] {
    puts "RAMCAL_CDC_CLOCK $domain name=$clock period_ns=[get_property PERIOD $clock] waveform=[get_property WAVEFORM $clock]"
}
report_clocks -file [file join $output clocks.rpt]
report_clock_interaction -file [file join $output clock-interaction.rpt]
foreach channel {ar r} number {2 3} {
    set event [exact_cell $events/${channel}_event_reg]
    set toggle [exact_cell $events/${channel}_toggle_reg]
    set d1 [ramcal_single_pin [format {%s/%s_cross/syncstages_ff_reg[0]/D} $events $channel]]
    set d2 [ramcal_single_pin [format {%s/%s_cross/syncstages_ff_reg[1]/D} $events $channel]]
    set sync1 [ramcal_single_one [get_cells -of_objects $d1] "first $channel synchronizer stage"]
    foreach mode {min max} {
        timing_to_file [file join $output "$channel-event-toggle-$mode.rpt"] $event $toggle $mode {}
        timing_to_file [file join $output "$channel-toggle-sync1-$mode.rpt"] $toggle $d1 $mode {-user_ignored}
        timing_to_file [file join $output "$channel-sync1-sync2-$mode.rpt"] $sync1 $d2 $mode {}
        report_timing -from [get_cells -of_objects $d2] -through [ramcal_single_probe $ila $number] \
            -delay_type $mode -max_paths 1 -path_type full_clock_expanded \
            -file [file join $output "$channel-sync2-ila-$mode.rpt"]
    }
}
puts "RAMCAL_CDC_REPORTS_COMPLETE"
