if {[version -short] ne "2022.2"} {error {Vivado 2022.2 required}}
lassign $argv board_repo
set output [pwd]
set_param board.repoPaths [list $board_repo]
create_project ddr_probe $output/project -part xcu280-fsvh2892-2L-e
set_property board_part xilinx.com:au280:part0:1.3 [current_project]
read_ip $output/input/bd_b35e_ddr4_mem00_0.xci
set ip [get_ips bd_b35e_ddr4_mem00_0]
if {[llength $ip] != 1 || [get_property IS_LOCKED $ip]} {
    error "The original U280 DDR4 IP could not be loaded"
}
generate_target simulation $ip
open_example_project -force -dir $output/example $ip
