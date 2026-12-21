#!/usr/bin/env python3
"""Resolve and validate the AXI signals used by the single-ILA suite."""
import re

CHANNELS = ("ar", "r", "aw", "w", "b")
HANDSHAKES = tuple(ch + flag for ch in CHANNELS for flag in ("valid", "ready"))


def is_ddr(board, memory):
    return memory == "ddr" if memory else board in ("xcu280", "xcu250")


def fields(tap, board="xcu55c", memory=None):
    if tap == "a":
        address, length, strobe = 64, 8, 4
    elif is_ddr(board, memory):
        address, length, strobe = 34, 8, 64
    else:
        address, length, strobe = 33 if board == "xcu280" else 34, 4, 32
    return [("resetn", 1), *((name, 1) for name in HANDSHAKES),
            ("araddr", address), ("arlen", length), ("arsize", 3), ("arid", 1),
            ("awaddr", address), ("awlen", length), ("awsize", 3), ("awid", 1),
            ("rid", 1), ("rlast", 1), ("rresp", 2),
            ("wlast", 1), ("wstrb", strobe), ("bid", 1), ("bresp", 2)]


def suite_a_fields():
    return (*fields("a"), ("wdata", 32), ("drain_done", 1))


def unique(items, label):
    if len(items) != 1:
        raise ValueError(f"Expected one {label}; found {len(items)}")
    return items[0]


def bit_width(text, name):
    declarations = re.findall(r"(?m)^\s*(?:input|output|wire|reg)\s*(?:wire\s+)?"
                              r"(?:\[(\d+)\s*:\s*0\]\s*)?" + re.escape(name) +
                              r"\s*[,;\n]", text)
    widths = {int(n) + 1 if n else 1 for n in declarations}
    if len(widths) != 1:
        raise ValueError(f"Missing or inconsistent width for {name}")
    return widths.pop()


def bindings(tap, body, board="xcu55c", memory=None):
    if tap == "a":
        connections = {name: "m_axi_0_" + name for name, _ in fields(tap)}
        connections["resetn"] = "ap_rst_n"
        clock = "ap_clk"
    elif is_ddr(board, memory):
        instance = unique(re.findall(r"(?s)\bbd_b35e_ddr4_mem00_0\s+ddr4_mem00\s*\((.*?)\);",
                                     body), "DDR4 MEM00 controller instance")
        pins = dict(re.findall(r"\.(c0_ddr4_\w+)\s*\(\s*([^()]*)\s*\)", instance))
        clock = pins.get("c0_ddr4_ui_clk")
        reset = pins.get("c0_ddr4_aresetn")
        if (clock != "ddr4_mem00_c0_ddr4_ui_clk" or
                reset != "psr_ddr4_mem00_interconnect_aresetn"):
            raise ValueError("Unexpected clock/reset at DDR4 MEM00")
        connections = {"resetn": reset}
        for name, _ in fields(tap, board, memory):
            if name in ("resetn", "arid", "awid", "rid", "bid", "arsize", "awsize"):
                continue
            net = "vip_DDR4_MEM00_M_AXI_" + name.upper()
            if pins.get("c0_ddr4_s_axi_" + name) != net:
                raise ValueError(f"Unexpected DDR4 MEM00 connection for {name}")
            connections[name] = net
        for name in ("arid", "awid", "arsize", "awsize"):
            id_field = name.endswith("id")
            expected = "1'b0" if id_field else "{1'b1,1'b1,1'b0}"
            if re.sub(r"\s+", "", pins.get("c0_ddr4_s_axi_" + name, "")) != expected:
                raise ValueError(f"Unexpected DDR4 MEM00 constant for {name}")
            connections[name] = "1'b0" if id_field else "3'd6"
        for name in ("rid", "bid"):
            if pins.get("c0_ddr4_s_axi_" + name, ""):
                raise ValueError(f"Unexpected connected DDR4 MEM00 {name}")
            connections[name] = "1'b0"
    else:
        instance = unique(re.findall(r"(?s)\bbd_85ad_hbm_inst_0\s+hbm_inst\s*\((.*?)\);",
                                     body), "HBM hard-controller instance")
        pins = dict(re.findall(r"\.(AXI_00_\w+)\s*\(\s*([^()]*)\s*\)", instance))
        if (pins.get("AXI_00_ACLK") != "hbm_aclk_1" or
                pins.get("AXI_00_ARESET_N") != "hbm_reset_sync_SLR0_interconnect_aresetn"):
            raise ValueError("Unexpected clock/reset at HBM AXI_00")
        connections = {"resetn": pins["AXI_00_ARESET_N"]}
        for name, _ in fields(tap):
            pin = "AXI_00_" + name.upper()
            if name in ("arid", "awid", "bid", "rid", "arsize", "awsize", "resetn"):
                continue
            net = "vip_S01_M_AXI_" + name.upper()
            if pins.get(pin) != net:
                raise ValueError(f"Unexpected HBM connection for {pin}")
            connections[name] = net
        for name, value in (("arid", "{1'b0,1'b0,1'b0,1'b0,1'b0,1'b0}"),
                            ("awid", "{1'b0,1'b0,1'b0,1'b0,1'b0,1'b0}"),
                            ("arsize", "{1'b1,1'b0,1'b1}"), ("awsize", "{1'b1,1'b0,1'b1}")):
            if re.sub(r"\s+", "", pins.get("AXI_00_" + name.upper(), "")) != value:
                raise ValueError(f"Unexpected HBM AXI_00 constant for {name}")
            connections[name] = "1'b0" if name.endswith("id") else "3'd5"
        for name in ("rid", "bid"):
            if pins.get("AXI_00_" + name.upper(), ""):
                raise ValueError(f"Unexpected connected HBM AXI_00 {name}")
            connections[name] = "1'b0"
        clock = pins["AXI_00_ACLK"]

    if bit_width(body, clock) != 1:
        raise ValueError(f"Expected a single clock bit at tap {tap}")
    for name, width in fields(tap, board, memory):
        net = connections[name]
        if "'" not in net and bit_width(body, net) != width:
            raise ValueError(f"Unexpected width for {tap}.{name}")
    return clock, connections


def controller_debug_clock(text, board, memory):
    if not is_ddr(board, memory):
        return text, "aclk1"
    if "ramcal_debug_clk" not in text:
        parent = unique(list(re.finditer(r"(?ms)^module bd_b35e\b.*?^endmodule\b", text)),
                        "DDR4 subsystem module")
        kernel_clock = "aclk4" if board == "xcu250" else "aclk"
        if bit_width(re.sub(r"\(\*.*?\*\)", "", parent[0], flags=re.S), kernel_clock) != 1:
            raise ValueError("Expected one DDR4 subsystem kernel clock")
        instance = unique(list(re.finditer(r"(?m)^  memory_imp_\w+ memory\s*\(", parent[0])),
                          "DDR4 memory hierarchy")
        port = parent.start() + instance.end()
        text = text[:port] + f".ramcal_debug_clk({kernel_clock}),\n        " + text[port:]
        header = unique(list(re.finditer(r"(?ms)^module memory_imp_\w+\s*\(([^;]+)\);", text)),
                        "DDR4 memory port list")
        start = header.start(1)
        text = (text[:start] + "ramcal_debug_clk,\n     " + text[start:header.end()] +
                "\n  input ramcal_debug_clk;" + text[header.end():])
    return text, "ramcal_debug_clk"


def synthesis_source(tap, link, board, memory):
    generated = link / "temp/link/vivado/vpl/prj/prj.gen/my_rm/bd/ulp"
    if tap == "a":
        return unique(list(generated.glob("ipshared/*/src/fpga_kernel.sv")), "imported kernel wrapper")
    if is_ddr(board, memory):
        return generated / "ip/ulp_memory_subsystem_0/bd_0/synth/bd_b35e.v"
    return generated / "ip/ulp_hmss_0_0/bd_0/synth/bd_85ad.v"


def number(value, radix):
    prefix = {"HEX": 16, "BINARY": 2, "BIN": 2, "UNSIGNED": 10, "DECIMAL": 10,
              "UNSIGNED DECIMAL": 10}
    return int(value.strip(), prefix[radix.strip().upper()])
