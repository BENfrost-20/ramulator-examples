# Join the controller instrumentation to the reserved ILA probe pins
# after the independent kernel and controller OOC netlists have been linked.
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
proc ramcal_single_assert_bready {probe port} {
    if {[ramcal_single_same $probe $port]} { return }
    # OOC synthesis can merge RREADY and BREADY and buffer the duplicate ILA bit.
    set nets [get_nets -quiet -segments -of_objects $probe]
    set driver [get_pins -quiet -leaf -of_objects $nets -filter {DIRECTION == OUT}]
    if {[llength $driver] == 1} {
        set cell [get_cells -quiet -of_objects $driver]
        if {[get_property REF_NAME $cell] eq "LUT1" && [get_property INIT $cell] eq "2'h2"} {
            set input [get_pins -quiet -of_objects $cell -filter {REF_PIN_NAME == I0}]
            ramcal_single_assert_net [ramcal_single_one $input "BREADY buffer input"] $port
            puts "RAMCAL_SINGLE_ILA_BREADY_BUFFER_OK $cell"
            return
        }
    }
    error "Single-ILA net mismatch: $probe and $port"
}
proc ramcal_single_constrain_ddr_marker {events period_c} {
    set launch_pin [ramcal_single_pin $events/marker_reg/Q]
    set launch [ramcal_single_one [get_cells -of_objects $launch_pin] "DDR marker launch register"]
    set first_d [ramcal_single_pin [format {%s/marker_sync_reg[0]/D} $events]]
    set second_d [ramcal_single_pin [format {%s/marker_sync_reg[1]/D} $events]]
    foreach input [list $first_d $second_d] {
        set stage [ramcal_single_one [get_cells -of_objects $input] "DDR marker synchronizer stage"]
        if {![string is true -strict [get_property ASYNC_REG $stage]]} {
            error "Missing ASYNC_REG on DDR marker stage: $stage"
        }
    }
    ramcal_single_assert_net $launch_pin $first_d
    ramcal_single_assert_net [ramcal_single_pin [format {%s/marker_sync_reg[0]/Q} $events]] $second_d
    # Bound only the asynchronous input. The synchronizer stages are timed normally.
    set_max_delay $period_c -datapath_only -from $launch -to $first_d
    puts "RAMCAL_SINGLE_ILA_DDR_MARKER_BOUND ${period_c}ns $launch -> $first_d"
}
proc ramcal_single_vio_constraints {events} {
    set vio [ramcal_single_one [get_cells -quiet $events/rearm_control.control] "DDR sampler control VIO"]
    set root [file join [file normalize $::env(FPGA_BENCHMARK_ILA_LINK)] ila-single]
    set xdc [file join $root ip ramcal_sampler_control ramcal_sampler_control.xdc]
    if {![file readable $xdc]} { error "Missing AMD sampler VIO constraints: $xdc" }
    # The VIO is added inside the controller OOC netlist. Reapply its scoped
    # vendor CDC constraints after assembly, as for the U250 ILA constraints.
    foreach suffix {inst/DECODER_INST/Hold_probe_in_reg inst/PROBE_IN_INST/probe_in_reg_reg*
                    inst/PROBE_IN_INST/data_int_sync1_reg*} {
        set registers [get_cells -quiet -hier -filter [format {NAME =~ "%s/%s" && IS_SEQUENTIAL} $vio $suffix]]
        if {![llength $registers]} { error "Missing expected VIO CDC registers: $suffix" }
    }
    read_xdc -cells [get_property NAME $vio] $xdc
    puts "RAMCAL_SINGLE_VIO_VENDOR_CONSTRAINTS_OK $vio"
}
proc ramcal_single_bind {connect} {
    # Default to the original topology for standalone audits of old checkpoints.
    set board xcu55c
    set memory hbm
    if {[info exists ::env(FPGA_BENCHMARK_ILA_BOARD)]} {
        set board $::env(FPGA_BENCHMARK_ILA_BOARD)
        set memory $::env(FPGA_BENCHMARK_ILA_MEMORY)
    }
    set region [expr {$board eq "xcu250" ? "level0_i/level1/level1_i/ulp/*" : "level0_i/ulp/*"}]
    set ila [ramcal_single_one [get_cells -quiet -hier -filter {NAME =~ "*/ramcal_single_ila_i"}] "single ILA"]
    set events [ramcal_single_one [get_cells -quiet -hier -filter {NAME =~ "*/ramcal_single_events_i"}] "controller event sampler"]
    if {![string match $region $ila] || ![string match $region $events]} {
        error "Single-ILA endpoints must remain inside the $board dynamic region"
    }
    if {[get_property IS_BLACKBOX $ila] || [get_property IS_BLACKBOX $events]} {
        error "Single-ILA design contains an unsynthesized endpoint"
    }
    set kernel [file dirname $ila]
    set controller [file dirname $events]
    set suite [expr {[llength [get_pins -quiet -hier -filter [format {NAME == "%s/bvalid"} $events]]] == 1}]
    set a_clk [ramcal_single_pin $ila/clk]
    ramcal_single_assert_net $a_clk [ramcal_single_pin $kernel/ap_clk]
    set debug_pin [ramcal_single_pin $events/a_clk]
    set a_clock [ramcal_single_one [get_clocks -quiet -of_objects $a_clk] "kernel clock"]
    set c_clk [ramcal_single_pin $events/c_clk]
    set c_clock [ramcal_single_one [get_clocks -quiet -of_objects $c_clk] "controller clock"]
    if {$memory eq "ddr"} {
        set debug_clock [ramcal_single_one [get_clocks -quiet -of_objects $debug_pin] "debug clock"]
        if {![ramcal_single_same $a_clk $debug_pin] && $a_clock ne $debug_clock} {
            error "DDR timestamp read clock differs from kernel ap_clk"
        }
        set prefix $controller/ddr4_mem00/c0_ddr4_
        set endpoint_pins {ui_clk aresetn s_axi_arvalid s_axi_arready s_axi_rvalid s_axi_rready s_axi_rlast}
        set expected_c 3.333
    } else {
        ramcal_single_assert_net $a_clk $debug_pin
        set prefix $controller/hbm_inst/AXI_00_
        set endpoint_pins {ACLK ARESET_N ARVALID ARREADY RVALID RREADY RLAST}
        set expected_c 2.222222
    }
    set event_ports {c_clk c_resetn arvalid arready rvalid rready rlast}
    if {$suite} {
        set write_ports {awvalid awready wvalid wready wlast bvalid bready}
        foreach port $write_ports {
            lappend event_ports $port
            lappend endpoint_pins [expr {$memory eq "ddr" ? "s_axi_$port" : [string toupper $port]}]
        }
    }
    foreach event $event_ports pin $endpoint_pins {
        set sampler [ramcal_single_pin $events/$event]
        set endpoint [ramcal_single_pin $prefix$pin]
        if {!$connect && $suite && $memory eq "ddr" && $event eq "wlast" &&
                ![llength [get_nets -quiet -segments -of_objects $endpoint]]} {
            # Implementation can remove the unused MIG branch of the WLAST net.
            # Check the preserved signal at the VIP output that fed DDR4 MEM00.
            set endpoint [ramcal_single_pin $controller/vip_DDR4_MEM00/m_axi_wlast]
            ramcal_single_assert_net $sampler $endpoint
            puts "RAMCAL_SINGLE_ILA_DDR_WLAST_VIP_OK $endpoint"
        } else {
            ramcal_single_assert_net $sampler $endpoint
        }
    }
    set period_a [get_property PERIOD $a_clock]
    set period_c [get_property PERIOD $c_clock]
    if {abs($period_a - 10.0) > 0.01 || abs($period_c - $expected_c) > 0.01} {
        error "Unexpected clock periods for $board $memory: A=$period_a ns C=$period_c ns"
    }
    set a_bits {0 1 2 3 4 6}
    set a_ports {rlast rready rvalid arready arvalid reset}
    if {$suite} {
        set a_bits {0 1 2 3 4 5 6 7 8 9 10}
        set a_ports {reset arvalid arready rvalid rready awvalid awready wvalid wready bvalid bready}
    }
    foreach bit $a_bits name $a_ports {
        set port m_axi_0_$name
        if {$name eq "reset"} { set port ap_rst_n }
        set probe [ramcal_single_pin [format {%s/probe1[%d]} $ila $bit]]
        set endpoint [ramcal_single_pin $kernel/$port]
        if {$suite && $name eq "bready"} {
            ramcal_single_assert_bready $probe $endpoint
        } else {
            ramcal_single_assert_net $probe $endpoint
        }
    }
    set inputs {seen_ar seen_r invalid}
    if {[llength [get_pins -quiet -hier -filter [format {NAME == "%s/marker"} $events]]]} {
        set inputs {marker frame data0 data1 invalid}
    }
    set number 2
    foreach port $inputs {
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
        incr number
    }
    if {$connect && $board eq "xcu250"} {
        set xdc [file join [file normalize $::env(FPGA_BENCHMARK_ILA_LINK)] \
            ila-single ip ramcal_single_ila ila_v6_2 constraints ila.xdc]
        if {![file readable $xdc]} { error "Missing AMD single ILA constraints: $xdc" }
        read_xdc -cells [get_property NAME $ila] $xdc
    }
    if {$suite && $memory eq "ddr"} {
        set vio_xdc [file join [file normalize $::env(FPGA_BENCHMARK_ILA_LINK)] \
            ila-single ip ramcal_sampler_control ramcal_sampler_control.xdc]
        if {[file isfile $vio_xdc]} { ramcal_single_vio_constraints $events }
    }
    if {$connect && $suite && $memory eq "ddr"} {
        ramcal_single_constrain_ddr_marker $events $period_c
    }
    puts "RAMCAL_SINGLE_ILA_BINDINGS_OK ila=$ila events=$events A=${period_a}ns C=${period_c}ns"
    return [list $period_a $period_c]
}
