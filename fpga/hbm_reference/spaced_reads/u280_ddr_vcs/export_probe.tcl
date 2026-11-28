if {[version -short] ne "2022.2"} {error {Vivado 2022.2 required}}
lassign $argv example rtl libmap
set release_receipt [file join $libmap vivado-release.txt]
if {![file readable $release_receipt]} {error {Vivado 2022.2 library receipt required}}
set receipt [open $release_receipt r]
set lib_release [string trim [read $receipt]]
close $receipt
if {$lib_release ne "2022.2"} {error {Vivado 2022.2 simulation libraries required}}
set output [pwd]
open_project $example
set original [file join [file dirname $example] imports example_top.sv]
set patched $output/example_top.sv
exec python3 -B $output/patch_example.py $original $patched
remove_files [get_files -all $original]
add_files -fileset sim_1 [list $patched $output/ddr_probe.sv $rtl/control.sv $rtl/fpga_kernel.sv]
set_property target_simulator VCS [current_project]
set_property top sim_tb_top [get_filesets sim_1]
update_compile_order -fileset sim_1
export_simulation -simulator vcs -directory $output/export -force -lib_map_path $libmap
