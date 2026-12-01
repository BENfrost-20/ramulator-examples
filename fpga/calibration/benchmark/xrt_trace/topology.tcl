# Called with the routed checkpoint open. Record all net segments and peer pins
# so the monitor position can be checked against the real AXI interfaces.
proc ramcal_trace_topology {output {target u55c}} {
    set report [open $output w]
    try {
        puts $report "tap\tsignal\tendpoint\tperiod_ns\tnet_segments\tconnected_pins"
        switch -- $target {
            u55c {set memory {C */hbm_inst AXI_00_%s AXI_00_ACLK}}
            u280-ddr -
            u250-ddr {set memory {C */ddr4_mem00 c0_ddr4_s_axi_%s c0_ddr4_ui_clk}}
            default {error "Unsupported XRT trace topology: $target"}
        }
        foreach {tap path clock signals} [concat {A */fpga_kernel_1 m_axi_0_%s ap_clk} $memory] {
            foreach signal {clock arvalid arready rvalid rready rlast awvalid awready wvalid wready wlast bvalid bready} {
                if {$signal eq "clock"} {
                    set pattern "$path/$signals"
                } else {
                    set suffix [expr {$tap eq "C" && $target eq "u55c" ? [string toupper $signal] : $signal}]
                    set pattern "$path/[format $clock $suffix]"
                }
                set pins [get_pins -quiet -hier -filter "NAME =~ \"$pattern\""]
                if {[llength $pins] != 1} {error "Expected one routed AXI pin for $tap/$signal"}
                set pin [lindex $pins 0]
                set nets [get_nets -quiet -segments -of_objects $pin]
                if {![llength $nets]} {error "Missing routed net for $tap/$signal"}
                set period ""
                if {$signal eq "clock"} {
                    set clocks [get_clocks -quiet -of_objects $pin]
                    if {[llength $clocks] != 1} {error "Expected one AXI clock at $tap"}
                    set period [get_property PERIOD [lindex $clocks 0]]
                    if {$tap eq "A" || $target eq "u55c"} {
                        set expected [expr {$tap eq "A" ? 10.0 : 1000.0/450}]
                        if {abs($period - $expected) > 0.01} {
                            error "Unexpected AXI clock period at $tap: $period ns"
                        }
                    } elseif {$period <= 0} {
                        error "Invalid routed DDR4 UI clock period: $period ns"
                    }
                }
                set peers [get_pins -quiet -of_objects $nets]
                puts $report [join [list $tap $signal [get_property NAME $pin] $period \
                                        [join [get_property NAME $nets] { }] \
                                        [join [get_property NAME $peers] { }]] "\t"]
            }
        }
    } finally {
        close $report
    }
}
