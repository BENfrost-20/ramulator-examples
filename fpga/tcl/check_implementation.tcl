if {[version -short] ne "2022.2"} {error {Vivado 2022.2 required}}
# Examine routed target design separately from OOC. Fail timing/unrouted designs.
lassign $argv checkpoint output expected_kernel_ns trace_topology_script trace_target
open_checkpoint $checkpoint
if {$expected_kernel_ns ne ""} {
    set kernel_pin [get_pins -quiet -hier -filter {NAME =~ "*/fpga_kernel_1/ap_clk"}]
    if {[llength $kernel_pin] != 1} {error {Expected one routed kernel ap_clk pin}}
    set kernel_clock [get_clocks -quiet -of_objects $kernel_pin]
    if {[llength $kernel_clock] != 1} {error {Expected one clock on routed kernel ap_clk}}
    set period [get_property PERIOD $kernel_clock]
    if {abs($period - $expected_kernel_ns) > 0.01} {
        error "Routed kernel ap_clk period is $period ns; expected $expected_kernel_ns ns"
    }
    puts "RAMCAL_KERNEL_CLOCK_OK period_ns=$period"
}
report_route_status -file $output/route-status.rpt
report_timing_summary -delay_type min_max -report_unconstrained -file $output/implementation-timing.rpt
report_drc -file $output/implementation-drc.rpt
set paths [get_timing_paths -delay_type max -max_paths 1]
if {![llength $paths]} {error {No constrained timing paths}}
if {[get_property SLACK [lindex $paths 0]] < 0} {error {Target implementation failed setup timing}}
set hold [get_timing_paths -delay_type min -max_paths 1]
if {![llength $hold] || [get_property SLACK [lindex $hold 0]] < 0} {error {Target implementation failed hold timing}}
if {[llength [get_nets -hier -filter {ROUTE_STATUS == UNROUTED}]]} {error {Unrouted nets remain}}
if {$trace_topology_script ne ""} {
    source $trace_topology_script
    ramcal_trace_topology $output/xrt-trace-topology.tsv $trace_target
}
close_design
