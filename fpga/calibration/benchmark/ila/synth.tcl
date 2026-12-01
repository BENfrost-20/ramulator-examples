# Vitis runs the hook inside the selected OOC synthesis run, before synth_design.
if {[version -short] ne "2022.2"} { error "ILA requires Vivado 2022.2" }
set ila_link [file normalize $::env(FPGA_BENCHMARK_ILA_LINK)]
switch -- [file tail [pwd]] {
    ulp_fpga_kernel_1_0_synth_1 { set tap a }
    ulp_hmss_0_0_synth_1 -
    ulp_memory_subsystem_0_synth_1 { set tap c }
    default { error "Unexpected ILA synthesis directory: [pwd]" }
}
set ila_scripts [file dirname [file normalize [info script]]]
source [file join $ila_scripts ip.tcl]
set ramcal_ip [ramcal_read_ila $ila_scripts $tap]
if {$tap eq "c"} {
    read_verilog [file join $ila_scripts trace_cdc.v]
}
set board $::env(FPGA_BENCHMARK_ILA_BOARD)
set ip_width [get_property CONFIG.C_PROBE1_WIDTH $ramcal_ip]
set width [exec python3 -B [file join $ila_scripts probes.py] patch $tap $ila_link $board \
    $::env(FPGA_BENCHMARK_ILA_MEMORY) $ip_width]
if {$ip_width ne $width} {
    error "ILA IP and RTL probe widths differ for tap $tap: $width"
}
puts "RAMCAL_ILA_SYNTH_INPUT tap=$tap width=$width"
