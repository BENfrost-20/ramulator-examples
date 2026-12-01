# Skip bitstream generation if the routed debug variant failed timing.
foreach delay {max min} {
    set worst [get_timing_paths -quiet -delay_type $delay -max_paths 1]
    if {[llength $worst] != 1 || [get_property SLACK $worst] < 0} {
        error "RAMCAL_ILA_TIMING_FAILED delay_type=$delay; inspect the routed timing report"
    }
}
puts "RAMCAL_ILA_ROUTED_TIMING_OK"
