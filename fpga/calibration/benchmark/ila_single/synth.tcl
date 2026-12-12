# Use the generated ILA only in the kernel OOC run. HMSS synthesizes the CDC.
if {[version -short] ne "2022.2"} { error "Single ILA requires Vivado 2022.2" }
set root [file dirname [file normalize [info script]]]
switch -- [file tail [pwd]] {
    ulp_fpga_kernel_1_0_synth_1 {
        set tap a
        read_ip [file join $root ip ramcal_single_ila ramcal_single_ila.xci]
    }
    ulp_hmss_0_0_synth_1 -
    ulp_memory_subsystem_0_synth_1 {
        set tap c
        foreach source {suite_events.v timestamps.v events.v} {
            set source_file [file join $root $source]
            if {[file isfile $source_file]} { break }
        }
        set vio_xci [file join $root ip ramcal_sampler_control ramcal_sampler_control.xci]
        if {[file isfile $vio_xci]} { read_ip $vio_xci }
        read_verilog $source_file
        set_property XPM_LIBRARIES {XPM_CDC XPM_FIFO XPM_MEMORY} [current_project]
    }
    default { error "Unexpected single-ILA synthesis directory: [pwd]" }
}
exec python3 -B [file join $root instrument.py] $tap $::env(FPGA_BENCHMARK_ILA_LINK) \
    $::env(FPGA_BENCHMARK_ILA_BOARD) $::env(FPGA_BENCHMARK_ILA_MEMORY)
