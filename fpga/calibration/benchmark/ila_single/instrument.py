"""Instrument the two imported U55C synthesis inputs for one kernel-clock ILA."""
import hashlib
import json
from pathlib import Path
import re
import sys

if __package__:
    from ..ila import probes
else:
    import probes


def instrument(tap, text):
    module = {"a": "fpga_kernel", "c": "bd_85ad"}[tap]
    match = probes.unique(list(re.finditer(
        rf"(?ms)^module\s+{module}\b.*?^endmodule\b", text)), module)
    body = re.sub(r"\(\*.*?\*\)", "", match[0], flags=re.S)
    clock, pins = probes.bindings(tap, body, "xcu55c", "hbm")
    if tap == "a":
        snippet = """
  (* keep = "true" *) wire ramcal_single_trigger = ap_rst_n && m_axi_0_arvalid && m_axi_0_arready;
  (* keep = "true" *) wire [6:0] ramcal_single_axi = {
      ap_rst_n, (m_axi_0_awvalid || m_axi_0_wvalid), m_axi_0_arvalid,
      m_axi_0_arready, m_axi_0_rvalid, m_axi_0_rready, m_axi_0_rlast};
  (* keep_hierarchy = "yes", dont_touch = "yes" *)
  ramcal_single_ila ramcal_single_ila_i (
      .clk(ap_clk), .probe0(ramcal_single_trigger), .probe1(ramcal_single_axi),
      .probe2(1'b0), .probe3(1'b0), .probe4(1'b0));
"""
    else:
        if probes.bit_width(body, "aclk1") != 1:
            raise ValueError("Expected the existing HMSS kernel-clock port")
        snippet = f"""
  (* dont_touch = "yes" *) wire ramcal_c_seen_ar, ramcal_c_seen_r, ramcal_c_invalid;
  (* keep_hierarchy = "yes", dont_touch = "yes" *)
  ramcal_single_events ramcal_single_events_i (
      .c_clk({clock}), .c_resetn({pins['resetn']}), .a_clk(aclk1),
      .arvalid({pins['arvalid']}), .arready({pins['arready']}),
      .rvalid({pins['rvalid']}), .rready({pins['rready']}), .rlast({pins['rlast']}),
      .seen_ar(ramcal_c_seen_ar), .seen_r(ramcal_c_seen_r), .invalid(ramcal_c_invalid));
"""
    if snippet in match[0]:
        return text
    if "ramcal_single_" in match[0]:
        raise ValueError(f"{module} already has incompatible single-ILA instrumentation")
    end = match.end() - len("endmodule")
    return text[:end] + snippet + text[end:]


def patch(tap, link):
    generated = link / "temp/link/vivado/vpl/prj/prj.gen/my_rm/bd/ulp"
    path = (probes.unique(list(generated.glob("ipshared/*/src/fpga_kernel.sv")), "kernel wrapper")
            if tap == "a" else generated / "ip/ulp_hmss_0_0/bd_0/synth/bd_85ad.v")
    original = path.read_bytes()
    updated = instrument(tap, original.decode()).encode()
    receipt = link / "ila-single" / f"tap-{tap}.json"

    def digest(contents):
        return hashlib.sha256(contents).hexdigest()

    if receipt.exists():
        if updated != original or json.loads(receipt.read_text())["instrumented_sha256"] != digest(original):
            raise ValueError(f"Synthesis source for tap {tap} changed after instrumentation")
        return
    if updated == original:
        raise ValueError(f"Tap {tap} is already instrumented without provenance")
    if tap == "a":
        manifest = json.loads((receipt.parent / "prepared-manifest.json").read_text())
        if digest(original) != manifest["rtl_sha256"]["fpga_kernel.sv"]:
            raise ValueError("Imported kernel wrapper differs from the verified XO sources")
    temporary = path.with_suffix(path.suffix + ".ramcal")
    temporary.write_bytes(updated)
    temporary.replace(path)
    receipt.write_text(json.dumps({
        "tap": tap, "file": str(path.relative_to(link)),
        "original_sha256": digest(original), "instrumented_sha256": digest(updated),
    }, indent=2) + "\n")


if __name__ == "__main__":
    patch(sys.argv[1], Path(sys.argv[2]))
