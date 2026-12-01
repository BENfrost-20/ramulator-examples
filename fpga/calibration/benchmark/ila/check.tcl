# Invoked after linking the OOC netlists and before attempting placement/routing.
if {[version -short] ne "2022.2"} { error "ILA requires Vivado 2022.2" }
proc ramcal_unique {values description} {
    if {[llength $values] != 1} { error "Expected one $description, found: $values" }
    return [lindex $values 0]
}
proc ramcal_shared_net {a b} {
    set nets [get_nets -quiet -segments -of_objects $a]
    foreach net [get_nets -quiet -segments -of_objects $b] {
        if {[lsearch -exact $nets $net] >= 0} { return 1 }
    }
    return 0
}
proc ramcal_clock {pin description} {
    return [ramcal_unique [get_clocks -quiet -of_objects $pin] $description]
}
set board $::env(FPGA_BENCHMARK_ILA_BOARD)
set memory $::env(FPGA_BENCHMARK_ILA_MEMORY)
set region [expr {$board eq "xcu250" ? "level0_i/level1/level1_i/ulp/*" : "level0_i/ulp/*"}]
foreach tap {a c} {
    set filter [format {NAME =~ "*/ramcal_%s_ila_i"} $tap]
    set core [ramcal_unique [get_cells -quiet -hier -filter $filter] "tap $tap ILA"]
    if {[get_property IS_BLACKBOX $core]} { error "Tap $tap ILA is a black box" }
    set path [get_property NAME $core]
    if {![string match $region $path]} { error "Tap $tap is outside the dynamic region" }
    set parent [file dirname $path]
    set clock_pin [ramcal_unique [get_pins -quiet "$path/clk"] "tap $tap ILA clock pin"]
    if {$tap eq "a"} {
        set kernel_pin [ramcal_unique [get_pins -quiet "$parent/ap_clk"] "kernel ap_clk pin"]
        if {![ramcal_shared_net $kernel_pin $clock_pin]} { error "Tap A ILA clock differs from kernel ap_clk" }
    } else {
        set debug_clock [ramcal_clock $clock_pin "ILA clock"]
        if {$memory eq "hbm"} {
            set hmss_pin [ramcal_unique [get_pins -quiet "$parent/aclk1"] "HMSS kernel clock port"]
            if {![ramcal_shared_net $hmss_pin $clock_pin]} { error "Tap C ILA clock differs from HMSS aclk1" }
        } elseif {![ramcal_shared_net $kernel_pin $clock_pin] &&
                  $debug_clock ne [ramcal_clock $kernel_pin "kernel clock"]} {
            # Synthesis can drop the internal ramcal_debug_clk port or rebuild its hierarchy.
            error "Tap C DDR4 ILA clock differs from the validated tap A kernel clock"
        }
        set sampler_pin [ramcal_unique [get_pins -quiet "$parent/ramcal_c_stream/debug_clk"] "FIFO read clock"]
        if {![ramcal_shared_net $sampler_pin $clock_pin]} { error "Tap C ILA and FIFO read clocks differ" }
        set sample [ramcal_unique [get_pins -quiet "$parent/ramcal_c_stream/sample_clk"] "controller sample clock"]
        set source [expr {$memory eq "hbm" ? "$parent/hbm_inst/AXI_00_ACLK" : "$parent/ddr4_mem00/c0_ddr4_ui_clk"}]
        set source_pin [ramcal_unique [get_pins -quiet $source] "controller clock pin"]
        if {![ramcal_shared_net $source_pin $sample]} { error "Tap C sampler is disconnected from the controller clock" }
        set debug_period [get_property PERIOD $debug_clock]
        set sample_period [get_property PERIOD [ramcal_clock $sample "sample clock"]]
        if {abs($debug_period - 10.0) > 0.01 || $debug_period >= 5*$sample_period} {
            error "Tap C clock periods exceed the FIFO budget: sample $sample_period ns, debug $debug_period ns"
        }
        puts "RAMCAL_ILA_C_CLOCKS sample_ns=$sample_period debug_ns=$debug_period"
    }
    puts "RAMCAL_ILA_LINKED tap=$tap core=$path"
}

if {$board eq "xcu250"} {
    # Restore the generated AMD ILA v6.2 constraints in each imported core.
    set ramcal_ila_root [file join [file normalize $::env(FPGA_BENCHMARK_ILA_LINK)] ila]
    foreach ramcal_tap {a c} {
        set ramcal_ip_name "ramcal_${ramcal_tap}_ila"
        set ramcal_filter [format {NAME =~ "*/%s_i"} $ramcal_ip_name]
        set ramcal_core [ramcal_unique [get_cells -quiet -hier -filter $ramcal_filter] "tap $ramcal_tap ILA"]
        set ramcal_xdc [file join $ramcal_ila_root ip-$ramcal_tap $ramcal_ip_name ila_v6_2 constraints ila.xdc]
        if {![file readable $ramcal_xdc]} {error "Missing AMD ILA constraints: $ramcal_xdc"}
        read_xdc -cells [get_property NAME $ramcal_core] $ramcal_xdc
        puts "RAMCAL_U250_ILA_VENDOR_XDC tap=$ramcal_tap scope=$ramcal_core"
    }
}
