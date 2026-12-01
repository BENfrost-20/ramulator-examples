# Give the two repeatedly conflicted dynamic clock nets a clean scoped route.
# Shell-fixed route ownership must remain intact.
if {[version -short] ne "2022.2"} {error "U250 trace requires Vivado 2022.2"}
set ramcal_u250_prefix level0_i/level1/level1_i/ulp
foreach ramcal_u250_suffix {
    ss_ucs/inst/aclk_kernel_00_hierarchy/clock_throttling_aclk_kernel_00/U0/Clk_Int_Cont
    shell_cmp_subsystem_0/inst/user_debug_bridge/inst/bsip/inst/tck
} {
    set ramcal_u250_name "$ramcal_u250_prefix/$ramcal_u250_suffix"
    set ramcal_u250_net [get_nets -quiet -hier -filter "NAME == \"$ramcal_u250_name\""]
    if {[llength $ramcal_u250_net] != 1} {
        puts "RAMCAL_U250_TRACE_ROUTE_SKIP missing=$ramcal_u250_name"
        continue
    }
    set ramcal_u250_fixed [get_property IS_ROUTE_FIXED $ramcal_u250_net]
    if {$ramcal_u250_fixed in {1 true TRUE} || [get_property FIXED_ROUTE $ramcal_u250_net] ne ""} {
        puts "RAMCAL_U250_TRACE_ROUTE_SKIP fixed=$ramcal_u250_name"
        continue
    }
    puts "RAMCAL_U250_TRACE_ROUTE net=$ramcal_u250_name status=[get_property ROUTE_STATUS $ramcal_u250_net]"
    if {[catch {
        route_design -unroute -nets $ramcal_u250_net
        route_design -nets $ramcal_u250_net
    } ramcal_u250_message]} {
        puts "RAMCAL_U250_TRACE_ROUTE_DEFER net=$ramcal_u250_name message=$ramcal_u250_message"
    }
}
