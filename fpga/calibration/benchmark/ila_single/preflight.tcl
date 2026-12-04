if {[version -short] ne "2022.2" || $argc != 1} {
    error "Single-ILA preflight requires Vivado 2022.2 and a part"
}
set part [lindex $argv 0]
set root [pwd]
if {[file exists [file join $root ip]]} { error "Use a fresh single-ILA directory" }
file mkdir [file join $root ip]
create_project -in_memory -part $part
set core ramcal_single_ila
create_ip -name ila -vendor xilinx.com -library ip -module_name $core -dir [file join $root ip]
set ip [get_ips $core]
set_property -dict {CONFIG.C_NUM_OF_PROBES 5 CONFIG.C_PROBE0_WIDTH 1 CONFIG.C_PROBE1_WIDTH 7
    CONFIG.C_PROBE2_WIDTH 1 CONFIG.C_PROBE3_WIDTH 1 CONFIG.C_PROBE4_WIDTH 1
    CONFIG.C_DATA_DEPTH 1024 CONFIG.C_INPUT_PIPE_STAGES 1} $ip
set xci [file join $root ip $core $core.xci]
set_property GENERATE_SYNTH_CHECKPOINT false [get_files $xci]
generate_target all $ip
close_project

set_param project.vivado.isBlockSynthRun true
create_project -in_memory -part $part
set_property tool_flow SDx [current_project]
set_param project.compositeFile.enableAutoGeneration 0
set_param synth.vivado.isSynthRun true
set_property ip_cache_permissions disable [current_project]
set_property XPM_LIBRARIES {XPM_CDC XPM_FIFO XPM_MEMORY} [current_project]
read_ip $xci
read_verilog [file join [file dirname [file normalize [info script]]] events.v]
set rtl [file join $root single_check.v]
set stream [open $rtl w]
puts $stream {
module single_check(input a_clk, c_clk, resetn, arvalid, arready, rvalid, rready, rlast);
    wire ar, r, bad;
    ramcal_single_events events(c_clk, resetn, a_clk, arvalid, arready, rvalid, rready, rlast, ar, r, bad);
    (* dont_touch = "yes" *) ramcal_single_ila ila (
        .clk(a_clk), .probe0(arvalid), .probe1({resetn, 1'b0, arvalid, arready, rvalid, rready, rlast}),
        .probe2(ar), .probe3(r), .probe4(bad));
endmodule
}
close $stream
read_verilog $rtl
set_property top single_check [current_fileset]
update_compile_order -fileset [current_fileset]
synth_design -top single_check -part $part -mode out_of_context
foreach cell {ila events} {
    set concrete [get_cells -quiet $cell]
    if {[llength $concrete] != 1 || [get_property IS_BLACKBOX $concrete]} {
        error "Single-ILA preflight failed to synthesize $cell"
    }
}
puts "RAMCAL_SINGLE_ILA_PREFLIGHT_OK"
close_project
