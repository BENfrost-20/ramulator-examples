# Load a pre-generated ILA with its managed synthesis and implementation files.
proc ramcal_ila_xci {root tap} {
    set core ramcal_${tap}_ila
    return [file join $root ip-$tap $core $core.xci]
}

proc ramcal_read_ila {root tap} {
    set core ramcal_${tap}_ila
    set xci [ramcal_ila_xci $root $tap]
    set wrapper [file join [file dirname $xci] synth $core.v]
    foreach path [list $xci $wrapper] {
        if {![file isfile $path] || [file size $path] == 0} {
            error "Missing pre-generated ILA synthesis input for tap $tap: $path"
        }
    }
    read_ip $xci
    return [get_ips $core]
}
