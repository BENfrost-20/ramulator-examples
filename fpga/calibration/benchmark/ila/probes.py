#!/usr/bin/env python3
"""Bind U55C ILA probes and convert their Hardware Manager CSV to AXI JSONL."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import re

CHANNELS = ("ar", "r", "aw", "w", "b")
C_FRAME_SAMPLES = 5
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


def probe_width(tap, board, memory=None):
    width = sum(bits for _, bits in fields(tap, board, memory))
    return width if tap == "a" else C_FRAME_SAMPLES * (width + 1) + 2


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


def instrument(tap, text, board="xcu55c", memory=None):
    if tap == "c":
        text, debug_clock = controller_debug_clock(text, board, memory)
    module = "fpga_kernel" if tap == "a" else (
        r"memory_imp_\w+" if is_ddr(board, memory) else "bd_85ad")
    match = unique(list(re.finditer(r"(?ms)^module\s+" + module + r"\b.*?^endmodule\b",
                                   text)), f"{module} RTL module")
    body = re.sub(r"\(\*.*?\*\)", "", match[0], flags=re.S)
    clock, pins = bindings(tap, body, board, memory)
    payload = ", ".join(pins[name] for name, _ in reversed(fields(tap, board, memory)))
    trigger = f"{pins['resetn']} && ({pins['arvalid']} || {pins['awvalid']} || {pins['wvalid']})"
    core = f"ramcal_{tap}_ila"
    width = sum(bits for _, bits in fields(tap, board, memory))
    if tap == "c":
        if bit_width(body, debug_clock) != 1:
            raise ValueError("Expected one kernel debug clock")
        snippet = (
            f'\n  (* keep = "true" *) wire [{probe_width(tap, board, memory)-1}:0] ramcal_c_axi;\n'
            '  (* keep = "true" *) wire ramcal_c_trigger;\n'
            f'  (* keep_hierarchy = "yes" *) ramcal_trace_cdc #(.WIDTH({width})) ramcal_c_stream (\n'
            f'    .sample_clk({clock}), .sample_resetn({pins["resetn"]}),\n'
            f'    .payload({{{payload}}}), .trigger({trigger}), .debug_clk({debug_clock}),\n'
            '    .frame(ramcal_c_axi), .frame_trigger(ramcal_c_trigger));\n'
        )
        clock = debug_clock
    else:
        snippet = (f'\n  (* dont_touch = "true" *) reg [{width-1}:0] ramcal_a_axi;\n'
                   '  (* dont_touch = "true" *) reg ramcal_a_trigger;\n'
                   f'  always @(posedge {clock}) begin\n'
                   f'    ramcal_a_axi <= {{{payload}}};\n'
                   f'    ramcal_a_trigger <= {trigger};\n'
                   '  end\n')
    snippet += (f'  (* keep_hierarchy = "yes" *) {core} {core}_i (\n'
                f'    .clk({clock}), .probe0(ramcal_{tap}_trigger), .probe1(ramcal_{tap}_axi));\n')
    if snippet in match[0]:
        return text
    if f"{core}_i" in match[0]:
        raise ValueError(f"Tap {tap} already has a different ILA")
    end = match.end() - len("endmodule")
    return text[:end] + snippet + text[end:]


def validate_probe_width(tap, text, board, memory, ip_width):
    expected = probe_width(tap, board, memory)
    wrapper = re.sub(r"\(\*.*?\*\)", "", text, flags=re.S)
    wrapper_width = bit_width(wrapper, f"ramcal_{tap}_axi")
    if tap == "c":
        raw = unique(re.findall(r"ramcal_trace_cdc\s*#\(\.WIDTH\((\d+)\)\)\s+ramcal_c_stream",
                                wrapper), "tap C CDC width parameter")
        fifo_width = C_FRAME_SAMPLES * (int(raw) + 1) + 2
    else:
        fifo_width = expected
    if not expected == wrapper_width == fifo_width == ip_width:
        raise ValueError(f"Tap {tap} width mismatch: expected {expected}, wrapper {wrapper_width}, "
                         f"CDC layout {fifo_width}, ILA IP {ip_width}")
    return wrapper_width


def synthesis_source(tap, link, board, memory):
    generated = link / "temp/link/vivado/vpl/prj/prj.gen/my_rm/bd/ulp"
    if tap == "a":
        return unique(list(generated.glob("ipshared/*/src/fpga_kernel.sv")), "imported kernel wrapper")
    if is_ddr(board, memory):
        return generated / "ip/ulp_memory_subsystem_0/bd_0/synth/bd_b35e.v"
    return generated / "ip/ulp_hmss_0_0/bd_0/synth/bd_85ad.v"


def patch(tap, link, board, memory, ip_width):
    path = synthesis_source(tap, link, board, memory)
    original = path.read_text()
    updated = instrument(tap, original, board, memory)
    wrapper_width = validate_probe_width(tap, updated, board, memory, ip_width)
    receipt = link / "ila" / f"tap-{tap}.json"
    def hashed(source):
        return hashlib.sha256(source.encode()).hexdigest()
    if tap == "a" and not receipt.exists():
        prep = json.loads((link / "ila/prepared-manifest.json").read_text())
        if hashed(original) != prep["rtl_sha256"]["fpga_kernel.sv"]:
            raise ValueError("Imported kernel wrapper differs from the prepared sources")
    if updated != original:
        temporary = path.with_suffix(path.suffix + ".ramcal")
        temporary.write_text(updated)
        temporary.replace(path)
    if updated != original or not receipt.is_file():
        receipt.write_text(json.dumps({"tap": tap, "file": str(path.relative_to(link)),
                            "original_sha256": hashed(original), "instrumented_sha256": hashed(updated),
                            "fields_lsb_first": fields(tap, board, memory), "board": board, "memory": memory,
                            "samples_per_frame": C_FRAME_SAMPLES if tap == "c" else 1,
                            "ila_probe_width": wrapper_width},
                            indent=2) + "\n")
    print(wrapper_width)


def number(value, radix):
    prefix = {"HEX": 16, "BINARY": 2, "BIN": 2, "UNSIGNED": 10, "DECIMAL": 10,
              "UNSIGNED DECIMAL": 10}
    return int(value.strip(), prefix[radix.strip().upper()])


def csv_samples(tap, path):
    with path.open(newline="", encoding="utf-8-sig") as stream:
        reader = csv.reader(stream)
        header = next(reader)
        cycle = header.index("Sample in Buffer")
        def index(name):
            return unique([i for i, value in enumerate(header)
                           if re.search(r"(?:^|/)" + name + r"(?:\[\d+:\d+\])?$", value)],
                          f"{name} capture column")
        probe = index(f"ramcal_{tap}_axi")
        trigger = index(f"ramcal_{tap}_trigger")
        radices = next(reader)
        if radices[0].strip().lower() != "radix":
            raise ValueError("Expected the Hardware Manager radix row")
        previous = -1
        for row in reader:
            position = int(row[cycle])
            if position != previous + 1:
                raise ValueError("Expected consecutive samples starting at buffer position zero")
            previous = position
            yield position, number(row[probe], radices[probe]), number(row[trigger], radices[trigger])


def unpack_frames(samples, board, memory=None):
    width = sum(bits for _, bits in fields("c", board, memory))
    lane = width + 1
    bits = C_FRAME_SAMPLES * lane
    cycle = 0
    for _, frame, trigger in samples:
        if frame >> (bits + 1):
            raise ValueError("Controller capture FIFO overflowed or frame width is invalid")
        if not (frame >> bits & 1):
            if trigger:
                raise ValueError("Triggered on an invalid controller frame")
            continue
        has_trigger = any(frame >> (lane * i + width) & 1 for i in range(C_FRAME_SAMPLES))
        if trigger != has_trigger:
            raise ValueError("Controller frame trigger disagrees with the samples")
        for i in range(C_FRAME_SAMPLES):
            value = frame >> (i * lane)
            yield cycle, value & ((1 << width) - 1), value >> width & 1
            cycle += 1


def decode(tap, samples, board="xcu55c", memory=None):
    pending = {"read": 0, "write": 0}
    peaks = dict(pending)
    counts = {ch: 0 for ch in CHANNELS}
    completed_reads = 0
    rows = []
    triggered = False
    prefix_open = False
    for cycle, value, requested in samples:
        unpacked = {}
        for field, width in fields(tap, board, memory):
            unpacked[field] = value & ((1 << width) - 1)
            value >>= width
        if value or requested not in (0, 1):
            raise ValueError("Probe values exceed the captured widths")
        if not unpacked["resetn"]:
            if triggered:
                raise ValueError("Reset during the capture")
            continue
        if not triggered:
            if not requested:
                if any(unpacked[ch + "valid"] for ch in CHANNELS):
                    prefix_open = True
                continue
            if prefix_open:
                raise ValueError("Observed AXI traffic before the trigger; capture is not isolated")
            triggered = True
        event = {"cycle": cycle}
        stalls = []
        for ch in CHANNELS:
            if not unpacked[ch + "valid"]:
                continue
            if not unpacked[ch + "ready"]:
                stalls.append(ch)
                continue
            names = {"ar": ("id", "addr", "len", "size"),
                     "aw": ("id", "addr", "len", "size"),
                     "r": ("id", "last", "resp"),
                     "w": ("last", "strb"), "b": ("id", "resp")}[ch]
            event[ch] = {name: unpacked[ch + name] for name in names}
            counts[ch] += 1
        if stalls:
            event["stalls"] = stalls
        if len(event) > 1:
            rows.append(event)
        last_read = event.get("r", {}).get("last", 0)
        completed_reads += last_read
        pending["read"] += int("ar" in event) - last_read
        pending["write"] += int("aw" in event) - int("b" in event)
        if min(pending.values()) < 0:
            raise ValueError("Capture begins after an AXI address handshake")
        for kind in pending:
            peaks[kind] = max(peaks[kind], pending[kind])
    if not triggered:
        raise ValueError("Capture contains no armed request")
    summary = {"tap": tap, "handshakes": counts, "completed_read_bursts": completed_reads, "peak_outstanding_at_tap": peaks,
               "outstanding_at_window_end": pending, "domain_local_cycles": True}
    return rows, summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    instrument_parser = commands.add_parser("patch")
    instrument_parser.add_argument("tap", choices=("a", "c"))
    instrument_parser.add_argument("link", type=Path)
    instrument_parser.add_argument("board", choices=("xcu55c", "xcu280", "xcu250"))
    instrument_parser.add_argument("memory", choices=("hbm", "ddr"))
    instrument_parser.add_argument("ip_width", type=int)
    decode_parser = commands.add_parser("decode")
    decode_parser.add_argument("tap", choices=("a", "c"))
    decode_parser.add_argument("csv", type=Path)
    decode_parser.add_argument("jsonl", type=Path)
    decode_parser.add_argument("--binding", type=Path, help="Tap binding receipt from the bundle")
    decode_parser.add_argument("--expect-reads", type=int, help="Required completed read bursts")
    decode_parser.add_argument("--expect-writes", type=int, help="Required write responses")
    args = parser.parse_args()
    try:
        if args.command == "patch":
            patch(args.tap, args.link, args.board, args.memory, args.ip_width)
        else:
            samples = csv_samples(args.tap, args.csv)
            binding = args.binding or Path(__file__).with_name(f"tap-{args.tap}.json")
            board = "xcu55c"
            memory = None
            if binding.is_file() or args.binding:
                receipt = json.loads(binding.read_text())
                board = receipt.get("board", board)
                memory = receipt.get("memory")
                if memory not in (None, "hbm", "ddr"):
                    raise ValueError("Unknown tap binding memory type")
                if receipt["tap"] != args.tap or board not in ("xcu55c", "xcu280", "xcu250"):
                    raise ValueError("Tap binding does not match this capture")
                if args.tap == "c" and receipt.get("samples_per_frame", 1) == C_FRAME_SAMPLES:
                    samples = unpack_frames(samples, board, memory)
            rows, summary = decode(args.tap, samples, board, memory)
            for expected, actual, channel, kind in (
                (args.expect_reads, summary["completed_read_bursts"], "read", "read bursts"),
                (args.expect_writes, summary["handshakes"]["b"], "write", "write responses"),
            ):
                if expected is not None and (
                    expected != actual or summary["outstanding_at_window_end"][channel]
                ):
                    raise ValueError(f"Expected {expected} complete {kind}; observed {actual}, "
                                     "or the window ends with an outstanding request")
            with args.jsonl.open("x") as stream:
                for row in rows:
                    stream.write(json.dumps(row) + "\n")
            print(json.dumps(summary, indent=2))
    except (OSError, ValueError, KeyError, StopIteration) as error:
        parser.exit(2, f"ERROR: {error}\n")


if __name__ == "__main__":
    main()
