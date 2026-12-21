# Save the implemented path to the first marker synchronizer. These are STA
# estimates; the decoder still needs the total marker observation interval.
set marker_regs [get_cells -quiet -hier -filter {NAME =~ "*/ramcal_single_events_i/marker_reg"}]
set marker_d [get_pins -quiet -hier -filter {NAME =~ "*/ramcal_single_events_i/marker_sync_reg*/D" && DIRECTION == IN}]
set first_stage {}
foreach pin $marker_d {
    if {[string match {*marker_sync_reg\[0\]/D} $pin]} { lappend first_stage $pin }
}
set launch [ramcal_single_one $marker_regs "marker launch register"]
set receive [ramcal_single_one $first_stage "first marker synchronizer input"]
set stream [open [file join $root marker-path.tsv] w]
puts $stream "corner\tdatapath_ns"
foreach corner {min max} {
    set args [list -from $launch -to $receive -delay_type $corner -max_paths 1]
    set paths [get_timing_paths {*}$args]
    if {![llength $paths]} { set paths [get_timing_paths {*}$args -user_ignored] }
    set path [ramcal_single_one $paths "$corner marker timing path"]
    report_timing -of_objects $path -path_type full_clock_expanded -file [file join $root marker-$corner.rpt]
    puts $stream "$corner\t[get_property DATAPATH_DELAY $path]"
}
close $stream
