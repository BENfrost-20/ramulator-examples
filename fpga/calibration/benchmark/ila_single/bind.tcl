# Join the controller notifications to the three reserved ILA probe pins
# after the independent kernel and HMSS OOC netlists have been linked.
proc ramcal_single_one {objects description} {
    if {[llength $objects] != 1} { error "Expected one $description, found: $objects" }
    return [lindex $objects 0]
}
proc ramcal_single_pin {name} {
    return [ramcal_single_one [get_pins -quiet -hier -filter [format {NAME == "%s"} $name]] $name]
}
proc ramcal_single_probe {ila number} {
    set base $ila/probe$number
    set filter [format {NAME == "%s" || NAME == "%s[0]"} $base $base]
    return [ramcal_single_one [get_pins -quiet -hier -filter $filter] $base]
}
proc ramcal_single_same {a b} {
    set nets [get_nets -quiet -segments -of_objects $a]
    foreach net [get_nets -quiet -segments -of_objects $b] {
        if {[lsearch -exact $nets $net] >= 0} { return 1 }
    }
    return 0
}
proc ramcal_single_assert_net {a b} {
    if {![ramcal_single_same $a $b]} { error "Single-ILA net mismatch: $a and $b" }
}
proc ramcal_single_bind {connect} {
    set ila [ramcal_single_one [get_cells -quiet -hier -filter {NAME =~ "*/ramcal_single_ila_i"}] "single ILA"]
    set events [ramcal_single_one [get_cells -quiet -hier -filter {NAME =~ "*/ramcal_single_events_i"}] "controller event sampler"]
    if {![string match "level0_i/ulp/*" $ila] || ![string match "level0_i/ulp/*" $events]} {
        error "Single-ILA endpoints must remain inside the U55C dynamic region"
    }
    if {[get_property IS_BLACKBOX $ila] || [get_property IS_BLACKBOX $events]} {
        error "Single-ILA design contains an unsynthesized endpoint"
    }
    set kernel [file dirname $ila]
    set hmss [file dirname $events]
    set a_clk [ramcal_single_pin $ila/clk]
    ramcal_single_assert_net $a_clk [ramcal_single_pin $kernel/ap_clk]
    ramcal_single_assert_net $a_clk [ramcal_single_pin $events/a_clk]
    set c_clk [ramcal_single_pin $events/c_clk]
    foreach {event pin} {c_clk ACLK c_resetn ARESET_N arvalid ARVALID arready ARREADY
                         rvalid RVALID rready RREADY rlast RLAST} {
        ramcal_single_assert_net [ramcal_single_pin $events/$event] [ramcal_single_pin $hmss/hbm_inst/AXI_00_$pin]
    }
    foreach pin [list $a_clk $c_clk] expected {10.0 2.222222} {
        set clock [ramcal_single_one [get_clocks -quiet -of_objects $pin] "clock for $pin"]
        set period [get_property PERIOD $clock]
        if {abs($period - $expected) > 0.01} {
            error "Unexpected clock period for $pin: $period ns"
        }
    }
    foreach bit {0 1 2 3 4 6} name {rlast rready rvalid arready arvalid reset} {
        set port m_axi_0_$name
        if {$name eq "reset"} { set port ap_rst_n }
        set probe [ramcal_single_pin [format {%s/probe1[%d]} $ila $bit]]
        ramcal_single_assert_net $probe [ramcal_single_pin $kernel/$port]
    }
    foreach number {2 3 4} port {seen_ar seen_r invalid} {
        set sink [ramcal_single_probe $ila $number]
        set source [ramcal_single_pin $events/$port]
        if {$connect && ![ramcal_single_same $source $sink]} {
            set stub [ramcal_single_one [get_nets -quiet -of_objects $sink] "temporary ILA probe net"]
            set net [ramcal_single_one [get_nets -quiet -of_objects $source] "controller output net"]
            disconnect_net -net $stub -objects $sink
            # Synthesis preserves this output until we can attach its probe.
            set dont_touch [get_property DONT_TOUCH $net]
            if {[string is true -strict $dont_touch]} { reset_property DONT_TOUCH $net }
            set status [catch {
                connect_net -hierarchical -basename ramcal_c_$port -net $net -objects $sink
            } result options]
            if {[string is true -strict $dont_touch]} { set_property DONT_TOUCH $dont_touch $net }
            if {$status} { return -options $options $result }
        }
        ramcal_single_assert_net $source $sink
    }
    puts "RAMCAL_SINGLE_ILA_BINDINGS_OK ila=$ila events=$events A=10ns C=2.222ns"
}
