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
set props {CONFIG.C_NUM_OF_PROBES 5 CONFIG.C_PROBE0_WIDTH 1 CONFIG.C_PROBE1_WIDTH 7
    CONFIG.C_PROBE2_WIDTH 1 CONFIG.C_PROBE3_WIDTH 1 CONFIG.C_PROBE4_WIDTH 1
    CONFIG.C_DATA_DEPTH 1024 CONFIG.C_INPUT_PIPE_STAGES 1}
set scripts [file dirname [file normalize [info script]]]
set suite [file isfile [file join $scripts suite_events.v]]
set timestamps [expr {$suite || [file isfile [file join $scripts timestamps.v]]}]
if {$timestamps} {
    dict set props CONFIG.C_NUM_OF_PROBES 7
    dict set props CONFIG.C_PROBE5_WIDTH 1
    dict set props CONFIG.C_PROBE6_WIDTH 1
}
if {$suite} {
    dict set props CONFIG.C_PROBE1_WIDTH 208
    dict set props CONFIG.C_DATA_DEPTH 2048
}
set_property -dict $props $ip
set xci [file join $root ip $core $core.xci]
set_property GENERATE_SYNTH_CHECKPOINT false [get_files $xci]
generate_target all $ip
set rearm [expr {$suite && ([string match "xcu250-*" $part] || [file isfile [file join $root rearm-enabled]])}]
set vio_xci [file join $root ip ramcal_sampler_control ramcal_sampler_control.xci]
if {$rearm} {
    create_ip -name vio -vendor xilinx.com -library ip -module_name ramcal_sampler_control -dir [file join $root ip]
    set vio [get_ips ramcal_sampler_control]
    set_property -dict {CONFIG.C_NUM_PROBE_IN 1 CONFIG.C_PROBE_IN0_WIDTH 4
        CONFIG.C_NUM_PROBE_OUT 1 CONFIG.C_PROBE_OUT0_WIDTH 1 CONFIG.C_PROBE_OUT0_INIT_VAL 0x0} $vio
    set_property GENERATE_SYNTH_CHECKPOINT false [get_files $vio_xci]
    generate_target all $vio
}
close_project

set_param project.vivado.isBlockSynthRun true
create_project -in_memory -part $part
set_property tool_flow SDx [current_project]
set_param project.compositeFile.enableAutoGeneration 0
set_param synth.vivado.isSynthRun true
set_property ip_cache_permissions disable [current_project]
set_property XPM_LIBRARIES {XPM_CDC XPM_FIFO XPM_MEMORY} [current_project]
read_ip $xci
if {$rearm} { read_ip $vio_xci }
if {$suite} {
    read_verilog [file join $scripts suite_events.v]
} elseif {$timestamps} {
    read_verilog [file join $scripts timestamps.v]
} else {
    read_verilog [file join $scripts events.v]
}
set rtl [file join $root single_check.v]
set stream [open $rtl w]
if {$suite} {
    puts $stream [string map [list @REARM@ $rearm] {
module single_check(input a_clk, c_clk, resetn, input start,
    input arvalid, arready, rvalid, rready, rlast,
    input awvalid, awready, wvalid, wready, wlast, bvalid, bready,
    input [207:0] axi);
    wire marker, frame, data0, data1, bad;
    ramcal_suite_events #(.REARM(@REARM@)) events(c_clk, resetn, a_clk, arvalid, arready, rvalid, rready, rlast,
        awvalid, awready, wvalid, wready, wlast, bvalid, bready,
        marker, frame, data0, data1, bad);
    (* dont_touch = "yes" *) ramcal_single_ila ila (
        .clk(a_clk), .probe0(start), .probe1(axi),
        .probe2(marker), .probe3(frame), .probe4(data0), .probe5(data1), .probe6(bad));
endmodule
    }]
} elseif {$timestamps} {
    puts $stream {
module single_check(input a_clk, c_clk, resetn, arvalid, arready, rvalid, rready, rlast);
    wire marker, frame, data0, data1, bad;
    ramcal_timestamp_events events(c_clk, resetn, a_clk, arvalid, arready, rvalid, rready, rlast,
        marker, frame, data0, data1, bad);
    (* dont_touch = "yes" *) ramcal_single_ila ila (
        .clk(a_clk), .probe0(arvalid), .probe1({resetn, 1'b0, arvalid, arready, rvalid, rready, rlast}),
        .probe2(marker), .probe3(frame), .probe4(data0), .probe5(data1), .probe6(bad));
endmodule
    }
} else {
    puts $stream {
module single_check(input a_clk, c_clk, resetn, arvalid, arready, rvalid, rready, rlast);
    wire ar, r, bad;
    ramcal_single_events events(c_clk, resetn, a_clk, arvalid, arready, rvalid, rready, rlast, ar, r, bad);
    (* dont_touch = "yes" *) ramcal_single_ila ila (
        .clk(a_clk), .probe0(arvalid), .probe1({resetn, 1'b0, arvalid, arready, rvalid, rready, rlast}),
        .probe2(ar), .probe3(r), .probe4(bad));
endmodule
    }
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
