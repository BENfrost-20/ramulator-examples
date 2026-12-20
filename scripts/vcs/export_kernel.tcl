# Profile values are supplied by the Python emitter above this template.
if {[version -short] ne $release} {error "Vivado $release required"}
create_project -force memory_ip $out/ip_project -part $part
set_property target_simulator VCS [current_project]
if {$ddr_xci ne {}} {
  import_ip -files $ddr_xci
  set ip [get_ips]
  if {[llength $ip] != 1 || [get_property IPDEF $ip] ne $memory_vlnv || [get_property IS_LOCKED $ip]} {
    error {Incompatible DDR4 XCI; no automatic upgrade permitted}
  }
} else {
  lassign [split $memory_vlnv :] vendor library name ipversion
  create_ip -vendor $vendor -library $library -name $name -version $ipversion -module_name $component
  set ip [get_ips $component]
  foreach {key value} $ip_config {
    if {[lsearch -exact [list_property $ip] $key] < 0} {error "Unsupported profile IP property: $key"}
  }
  set_property -dict $ip_config $ip
}
generate_target simulation $ip
if {$backend eq "ddr4"} {
  open_example_project -force -dir $out/example $ip
  set_property target_simulator VCS [current_project]
  set_property top sim_tb_top [get_filesets sim_1]
  update_compile_order -fileset sim_1
  export_simulation -simulator vcs -directory $out/ip_export -lib_map_path $libraries -force
} else {
  export_simulation -simulator vcs -of_objects $ip -directory $out/ip_export -lib_map_path $libraries -force
}
close_project
create_project -force bridge $out/bridge_project -part $part
set_property target_simulator VCS [current_project]
create_bd_design kernel_bridge
set bridge [create_bd_cell -type ip -vlnv $bridge_vlnv fabric]
set_property -dict [list CONFIG.NUM_SI 2 CONFIG.NUM_MI 1 CONFIG.NUM_CLKS 2] $bridge
foreach {label pin mode protocol width addr ident} [list \
  S_DUT S00_AXI Slave AXI4 $slave_width $slave_addr $kernel_id \
  S_LOAD S01_AXI Slave AXI4 $slave_width $slave_addr $kernel_id \
  M_MEM M00_AXI Master $native_protocol $native_width $native_addr $native_id] {
  set port [create_bd_intf_port -mode $mode -vlnv xilinx.com:interface:aximm_rtl:1.0 $label]
  set_property -dict [list CONFIG.PROTOCOL $protocol CONFIG.DATA_WIDTH $width CONFIG.ADDR_WIDTH $addr CONFIG.ID_WIDTH $ident \
    CONFIG.HAS_BURST 1 CONFIG.HAS_LOCK 1 CONFIG.HAS_CACHE 1 CONFIG.HAS_PROT 1 CONFIG.HAS_QOS 1 CONFIG.HAS_REGION 0 \
    CONFIG.SUPPORTS_NARROW_BURST 1 CONFIG.ARUSER_WIDTH 0 CONFIG.AWUSER_WIDTH 0 CONFIG.WUSER_WIDTH 0 CONFIG.RUSER_WIDTH 0 CONFIG.BUSER_WIDTH 0] $port
  connect_bd_intf_net $port [get_bd_intf_pins fabric/$pin]
}
foreach {label freq bus pin} [list kernel_clk $kernel_hz S_DUT:S_LOAD aclk memory_clk $memory_hz M_MEM aclk1] {
  set port [create_bd_port -dir I -type clk -freq_hz $freq $label]
  set_property -dict [list CONFIG.FREQ_HZ $freq CONFIG.ASSOCIATED_BUSIF $bus CONFIG.ASSOCIATED_RESET resetn] $port
  connect_bd_net $port [get_bd_pins fabric/$pin]
}
set reset [create_bd_port -dir I -type rst resetn]
set_property CONFIG.POLARITY ACTIVE_LOW $reset
connect_bd_net $reset [get_bd_pins fabric/aresetn]
# Cover the full native aperture, including the low-address benchmark guards.
set aperture [expr {1 << $native_addr}]
foreach master {S_DUT S_LOAD} {
  assign_bd_address -offset 0x00000000 -range $aperture -target_address_space [get_bd_addr_spaces $master] [get_bd_addr_segs M_MEM/Reg] -force
}
validate_bd_design
save_bd_design
set bd [get_files */kernel_bridge.bd]
generate_target simulation $bd
set wrapper [make_wrapper -files $bd -top]
add_files $wrapper
set_property top kernel_bridge_wrapper [get_filesets sim_1]
update_compile_order -fileset sim_1
export_simulation -simulator vcs -directory $out/bridge_export -lib_map_path $libraries -force
close_project
