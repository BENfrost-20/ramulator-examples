# Invoked after linking the OOC netlists and before attempting placement/routing.
if {[version -short] ne "2022.2"} { error "ILA requires Vivado 2022.2" }
proc ramcal_unique {values description} {
    if {[llength $values] != 1} { error "Expected one $description, found: $values" }
    return [lindex $values 0]
}
foreach tap {a c} {
    set filter [format {NAME =~ "*/ramcal_%s_ila_i"} $tap]
    set core [ramcal_unique [get_cells -quiet -hier -filter $filter] "tap $tap ILA"]
    if {[get_property IS_BLACKBOX $core]} { error "Tap $tap ILA is a black box" }
    set path [get_property NAME $core]
    set board $::env(FPGA_BENCHMARK_ILA_BOARD)
    set memory $::env(FPGA_BENCHMARK_ILA_MEMORY)
    set region [expr {$board eq "xcu250" ? "level0_i/level1/level1_i/ulp/*" : "level0_i/ulp/*"}]
    if {![string match $region $path]} { error "Tap $tap is outside the dynamic region" }
    set parent [file dirname $path]
    set clock_name [expr {$tap eq "a" ? "ap_clk" : ($memory eq "hbm" ? "aclk1" : "ramcal_debug_clk")}]
    set expected "$parent/$clock_name"
    set expected_pin [ramcal_unique [get_pins -quiet $expected] "clock pin $expected"]
    set clock_pin [ramcal_unique [get_pins -quiet "$path/clk"] "tap $tap ILA clock pin"]
    set wanted [get_nets -quiet -segments -of_objects $expected_pin]
    set found 0
    foreach net [get_nets -quiet -segments -of_objects $clock_pin] {
        if {[lsearch -exact $wanted $net] >= 0} { set found 1 }
    }
    if {!$found} { error "Tap $tap ILA clock differs from $expected" }
    if {$tap eq "c"} {
        set sample [ramcal_unique [get_pins -quiet "$parent/ramcal_c_stream/sample_clk"] "controller sample clock"]
        set source [expr {$memory eq "hbm" ? "$parent/hbm_inst/AXI_00_ACLK" : "$parent/ddr4_mem00/c0_ddr4_ui_clk"}]
        set source_pin [ramcal_unique [get_pins -quiet $source] "controller clock pin"]
        set shared 0
        set source_nets [get_nets -quiet -segments -of_objects $source_pin]
        foreach net [get_nets -quiet -segments -of_objects $sample] {
            if {[lsearch -exact $source_nets $net] >= 0} { set shared 1 }
        }
        if {!$shared} { error "Tap C sampler is disconnected from the controller clock" }
        set debug_period [get_property PERIOD [ramcal_unique [get_clocks -quiet -of_objects $clock_pin] "ILA clock"]]
        set sample_period [get_property PERIOD [ramcal_unique [get_clocks -quiet -of_objects $sample] "sample clock"]]
        if {abs($debug_period - 10.0) > 0.01 || $debug_period >= 5*$sample_period} {
            error "Tap C clock periods exceed the FIFO budget: sample $sample_period ns, debug $debug_period ns"
        }
        puts "RAMCAL_ILA_C_CLOCKS sample_ns=$sample_period debug_ns=$debug_period"
    }
    puts "RAMCAL_ILA_LINKED tap=$tap core=$path"
}
