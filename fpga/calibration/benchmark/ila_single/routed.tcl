set root [file dirname [file normalize [info script]]]
source [file join $root bind.tcl]
lassign [ramcal_single_bind 0] period_a period_c
source [file join $root gate.tcl]
report_cdc -details -file [file join $root routed-cdc.rpt]
if {[file isfile [file join $root marker.tcl]]} {
    set periods [open [file join $root clock-periods.tsv] w]
    puts $periods "tap\tperiod_ns"
    puts $periods "A\t$period_a"
    puts $periods "C\t$period_c"
    close $periods
    source [file join $root marker.tcl]
}
