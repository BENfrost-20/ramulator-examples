# Run deliberately on a writable build machine, never as a read-only audit.
lassign $argv simulator simulator_bin output
if {$simulator ni {questa vcs}} {error {Select questa or vcs}}
if {[version -short] ne "2022.2"} {error {Vivado 2022.2 required}}
compile_simlib -simulator $simulator -simulator_exec_path $simulator_bin -directory $output -family all -language all -library all -force

set receipt [open [file join $output vivado-release.txt] w]
puts $receipt 2022.2
close $receipt
