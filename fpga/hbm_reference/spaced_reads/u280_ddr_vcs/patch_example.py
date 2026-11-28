"""Replace the example's AXI traffic generator, preserving the DDR4 IP and DIMM."""
from pathlib import Path
import re
import sys

source, output = map(Path, sys.argv[1:])
text = source.read_text()
start = re.search(r"(?m)^ddr4_v2_2_\d+_axi_tg_top\s*#\(", text)
if not start:
    raise ValueError("Cannot find the Vivado DDR4 AXI traffic generator")
end = text.index("\n  );", start.end()) + len("\n  );")
wires = "awvalid wvalid bready awready wready bvalid bid bresp arvalid rready arready rvalid rlast rid rresp rdata".split()
constants = {
    "awid": "'0", "awaddr": "34'h100", "awlen": "'0", "awsize": "3'd6",
    "awburst": "2'b01", "awcache": "'0", "awprot": "'0",
    "wdata": "{480'b0, 32'h12345678}", "wstrb": "'1", "wlast": "1'b1",
    "arid": "'0", "araddr": "34'h100", "arlen": "'0", "arsize": "3'd6",
    "arburst": "2'b01", "arcache": "'0",
}
connections = ",\n".join(f"    .{name}(c0_ddr4_s_axi_{name})" for name in wires)
assignments = "\n".join(f"  assign c0_ddr4_s_axi_{name} = {value};" for name, value in constants.items())
replacement = f"""  u280_ddr_probe probe (
    .ui_clk(c0_ddr4_clk), .resetn(c0_ddr4_aresetn),
    .calibrated(c0_init_calib_complete), .done(prbs_mode_done),
{connections}
  );
{assignments}
  assign c0_ddr4_data_msmatch_err = 0;
  assign c0_ddr4_write_err = 0;
  assign c0_ddr4_read_err = 0;
"""
output.write_text(text[:start.start()] + replacement + text[end:])
