"""Instrument the imported kernel and controller for one kernel-clock ILA."""
import hashlib
import json
from pathlib import Path
import re
import sys

if __package__:
    from ..ila import probes
else:
    import probes


def instrument(tap, text, timestamps=False, board="xcu55c", memory="hbm", suite=False):
    if tap == "c":
        text, debug_clock = probes.controller_debug_clock(text, board, memory)
    module = "fpga_kernel" if tap == "a" else (
        r"memory_imp_\w+" if probes.is_ddr(board, memory) else "bd_85ad")
    match = probes.unique(list(re.finditer(
        rf"(?ms)^module\s+{module}\b.*?^endmodule\b", text)), module)
    body = re.sub(r"\(\*.*?\*\)", "", match[0], flags=re.S)
    clock, pins = probes.bindings(tap, body, board, memory)
    if tap == "a":
        extra_probes = ", .probe5(1'b0), .probe6(1'b0)" if timestamps else ""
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
        snippet = snippet.replace(".probe4(1'b0)", ".probe4(1'b0)" + extra_probes)
        if suite:
            fields = probes.suite_a_fields()
            if not re.search(r"\.start_core\s*\(\s*start_core\s*\)", body):
                raise ValueError("Missing benchmark start signal")
            for name in ("awaddr", "araddr", "wdata", "wstrb"):
                expected = dict(fields)[name]
                if probes.bit_width(body, "m_axi_0_" + name) != expected:
                    raise ValueError(f"Unexpected suite payload width for {name}")
            nets = dict(pins, wdata="m_axi_0_wdata", drain_done="ramcal_suite_drained")
            signals = ",\n      ".join(nets[name] for name, _ in reversed(fields))
            width = sum(bits for _, bits in fields)
            snippet = f"""
  (* keep = "true" *) wire ramcal_suite_drained;
  (* keep = "true" *) wire ramcal_single_trigger = ap_rst_n && start_core;
  (* keep = "true" *) wire [{width - 1}:0] ramcal_suite_axi = {{
      {signals}}};
  (* keep_hierarchy = "yes", dont_touch = "yes" *)
  ramcal_single_ila ramcal_single_ila_i (
      .clk(ap_clk), .probe0(ramcal_single_trigger), .probe1(ramcal_suite_axi),
      .probe2(1'b0), .probe3(1'b0), .probe4(1'b0), .probe5(1'b0), .probe6(1'b0));
"""
    else:
        if probes.bit_width(body, debug_clock) != 1:
            raise ValueError("Expected one controller debug clock")
        if timestamps:
            sampler = "ramcal_suite_events" if suite else "ramcal_timestamp_events"
            outputs = ("marker", "frame", "data0", "data1", "invalid")
        else:
            sampler = "ramcal_single_events"
            outputs = ("seen_ar", "seen_r", "invalid")
        wires = ", ".join(f"ramcal_c_{name}" for name in outputs)
        connections = ", ".join(f".{name}(ramcal_c_{name})" for name in outputs)
        write_ports = ("awvalid", "awready", "wvalid", "wready", "wlast", "bvalid", "bready")
        writes = "".join(f".{port}({pins[port]}),\n      " for port in write_ports) if suite else ""
        parameters = " #(.REARM(1))" if suite and board in ("xcu250", "xcu280") and memory == "ddr" else ""
        snippet = f"""
  (* dont_touch = "yes" *) wire {wires};
  (* keep_hierarchy = "yes", dont_touch = "yes" *)
  {sampler}{parameters} ramcal_single_events_i (
      .c_clk({clock}), .c_resetn({pins['resetn']}), .a_clk({debug_clock}),
      .arvalid({pins['arvalid']}), .arready({pins['arready']}),
      .rvalid({pins['rvalid']}), .rready({pins['rready']}), .rlast({pins['rlast']}),
      {writes}{connections});
"""
    if snippet in match[0]:
        return text
    if "ramcal_single_" in match[0]:
        raise ValueError(f"{module} already has incompatible single-ILA instrumentation")
    end = match.end() - len("endmodule")
    if suite and tap == "a":
        # Connect the unused wrapper output to the probe before inserting the ILA.
        original = probes.unique(list(re.finditer(r"\.drain_done\s*\(\s*\)", match[0])),
                                 "unconnected benchmark drain status")
        first = match.start() + original.start()
        last = match.start() + original.end()
        connection = ".drain_done(ramcal_suite_drained)"
        text = text[:first] + connection + text[last:]
        end += len(connection) - (last - first)
    return text[:end] + snippet + text[end:]


def patch(tap, link, board="xcu55c", memory="hbm"):
    path = probes.synthesis_source(tap, link, board, memory)
    original = path.read_bytes()
    debug = link / "ila-single"
    suite = (debug / "suite_events.v").is_file()
    updated = instrument(tap, original.decode(), suite or (debug / "timestamps.v").is_file(),
                         board, memory, suite).encode()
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
        "tap": tap, "file": str(path.relative_to(link)), "board": board, "memory": memory,
        "original_sha256": digest(original), "instrumented_sha256": digest(updated),
    }, indent=2) + "\n")


if __name__ == "__main__":
    patch(sys.argv[1], Path(sys.argv[2]), *sys.argv[3:])
