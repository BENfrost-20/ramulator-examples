# Generate both ILAs, then synthesize each in a fresh OOC consumer project.
if {[version -short] ne "2022.2"} { error "ILA requires Vivado 2022.2" }
if {$argc != 4} { error "Expected part, A/C ILA widths and C controller width" }
lassign $argv part width_a width_c controller_width
set ila_root [pwd]
source [file join [file dirname [file normalize [info script]]] ip.tcl]
foreach width [list $width_a $width_c $controller_width] {
    if {![string is integer -strict $width] || $width < 1} {
        error "Invalid ILA probe width: $width"
    }
}
foreach tap {a c} {
    set ip_dir [file join $ila_root ip-$tap]
    if {[file exists $ip_dir]} { error "Use a fresh ILA work directory: $ip_dir exists" }
}

if {$width_c != 5*($controller_width+1)+2} { error "Invalid controller frame width" }

create_project -in_memory -part $part
foreach tap {a c} width [list $width_a $width_c] {
    set core ramcal_${tap}_ila
    set ip_dir [file join $ila_root ip-$tap]
    file mkdir $ip_dir
    create_ip -name ila -vendor xilinx.com -library ip -module_name $core -dir $ip_dir
    set ip [get_ips $core]
    set_property -dict [list CONFIG.C_NUM_OF_PROBES 2 CONFIG.C_PROBE0_WIDTH 1 \
        CONFIG.C_PROBE1_WIDTH $width CONFIG.C_DATA_DEPTH 1024 \
        CONFIG.C_INPUT_PIPE_STAGES 1] $ip
    if {$tap eq "c"} { set_property CONFIG.C_PROBE1_TYPE 1 $ip }
    set_property GENERATE_SYNTH_CHECKPOINT false [get_files [ramcal_ila_xci $ila_root $tap]]
    generate_target all $ip
}
close_project

# Match the key settings in the Vitis 2022.2 block synthesis scripts.
set_param project.vivado.isBlockSynthRun true
foreach tap {a c} width [list $width_a $width_c] {
    create_project -in_memory -part $part
    set_property tool_flow SDx [current_project]
    set_param project.compositeFile.enableAutoGeneration 0
    set_param synth.vivado.isSynthRun true
    set_property ip_cache_permissions disable [current_project]

    set ip [ramcal_read_ila $ila_root $tap]
    set core ramcal_${tap}_ila
    set top ramcal_${tap}_check
    set input_width $width
    set stream_rtl ""
    if {$tap eq "c"} {
        set input_width $controller_width
        read_verilog [file join [file dirname [file normalize [info script]]] trace_cdc.v]
        set_property XPM_LIBRARIES {XPM_CDC XPM_FIFO XPM_MEMORY} [current_project]
        set stream_rtl [format {
    wire [%d:0] frame;
    wire frame_trigger;
    ramcal_trace_cdc #(.WIDTH(%d)) stream (
        .sample_clk(sample_clk), .sample_resetn(resetn), .payload(payload),
        .trigger(trigger), .debug_clk(clk), .frame(frame), .frame_trigger(frame_trigger));
        } [expr {$width - 1}] $controller_width]
        set probe0 frame_trigger
        set probe1 frame
    } else {
        set probe0 trigger
        set probe1 payload
    }
    set rtl [file join $ila_root $top.v]
    set stream [open $rtl w]
    puts $stream [format {
module %s(input clk, input sample_clk, input resetn, input trigger, input [%d:0] payload);
    %s
    (* keep_hierarchy = "yes", dont_touch = "yes" *)
    %s %s_i (.clk(clk), .probe0(%s), .probe1(%s));
endmodule
    } $top [expr {$input_width - 1}] $stream_rtl $core $core $probe0 $probe1]
    close $stream
    read_verilog $rtl
    set_property top $top [current_fileset]
    update_compile_order -fileset [current_fileset]
    puts "RAMCAL_ILA_COMPILE_ORDER tap=$tap\n[join [get_files -all \
        -of_objects $ip -compile_order sources -used_in synthesis] \n]"
    synth_design -top $top -part $part -mode out_of_context
    set cell [get_cells -quiet ${core}_i]
    if {[llength $cell] != 1 || [get_property IS_BLACKBOX $cell]} {
        error "Tap $tap did not synthesize a concrete ILA instance"
    }
    puts "RAMCAL_ILA_PREFLIGHT_OK tap=$tap width=$width"
    close_project
}
