set root [file dirname [file normalize [info script]]]
source [file join $root bind.tcl]
ramcal_single_bind 0
source [file join $root gate.tcl]
report_cdc -details -file [file join $root routed-cdc.rpt]
