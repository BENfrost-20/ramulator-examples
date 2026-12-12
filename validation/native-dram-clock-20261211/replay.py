"""Replay archived hardware cases using Bambu's production AXI memory model."""
import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys

from controller_timing import MODULE, PARAMETERS, adapt

HERE = Path(__file__).resolve().parent
PORTS = re.compile(r'\b(input|output) wire\s*(\[\d+:0\])?\s*(\w+)')


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def data(path):
    return list(csv.DictReader(path.open(), delimiter="\t"))


def run(argv, log, **kwargs):
    argv = list(map(str, argv))
    with log.open("w") as stream:
        print(shlex.join(argv), file=stream, flush=True)
        subprocess.run(argv, check=True, stdout=stream, stderr=subprocess.STDOUT, **kwargs)


def generate_top(rtl, models, bridge, target, native_vcd=False, native_delays=None, native_write_gap=0):
    ports = PORTS.findall((rtl / "fpga_kernel.sv").read_text().split(");", 1)[0])
    profile = {}
    params = {"index": 0, "AXI_PORT_ID": 0}
    if native_delays is not None:
        params.update(native_delays)
    elif not native_vcd:
        *timing, _ = bridge
        if len(timing) != len(PARAMETERS):
            raise ValueError(f"Expected {len(PARAMETERS)} controller profile fields, got {len(timing)}")
        profile = dict(zip(PARAMETERS, timing))
        params.update(QUEUE_SIZE=5, **profile)
    params_available = set(re.findall(r"parameter\s+(\w+)",
                                      models.split(MODULE, 1)[1].split(")(", 1)[0]))
    declarations, rtl_pins, mem_pins = [], [], [".clock(ap_clk)", ".reset(!ap_rst_n)"]
    for direction, width, name in ports:
        if name == "ap_clk":
            declarations += ["  logic ap_clk=0;", "  always #5 ap_clk=!ap_clk;"]
        elif name == "ap_rst_n":
            declarations.append("  logic ap_rst_n=0;")
        else:
            driver = "logic" if direction == "input" and name.startswith("s_axi_control_") else "wire"
            initialization = "=0" if driver == "logic" else ""
            declarations.append(f"  {driver} {width} {name}{initialization};")
        rtl_pins.append(f".{name}({name})")
        if not name.startswith("m_axi_0_"):
            continue
        pin = name[len("m_axi_0_"):]
        signal = (f"({name} - bank_base)" if pin in ("araddr", "awaddr")
                  else f"({name} && write_allowed)" if pin == "wvalid"
                  else "memory_wready" if pin == "wready" else name)
        mem_pins.append(f".{pin}({signal})")
        if "BITSIZE_" + pin in params_available:
            params["BITSIZE_" + pin] = int(width[1:].split(":")[0]) + 1 if width else 1
    assert len(ports) > 60
    body = (HERE / "control-body.sv").read_text()
    trace = []
    if native_vcd:
        trace = ['  initial begin $dumpfile("wave.vcd"); $dumpvars(0, tb_replay); end']
    top = ["module tb_replay;", '  import "DPI-C" function int unsigned m_next(input int unsigned state);',
           "  logic [63:0] physical_base, bank_base;", "  wire memory_wready;",
           "  localparam bit MATCH_ARCHIVED_CONTROL = 1;",
           f"  localparam A_W_GAP = {profile.get('A_WRITE_GAP', native_write_gap)};", *declarations,
           "  fpga_kernel kernel (" + ", ".join(rtl_pins) + ");",
           "  TestbenchMEMAXIRamulatorIntegrated #(" + ", ".join(
               f".{key}({value})" for key, value in params.items()) + ") memory (" + ", ".join(mem_pins) + ");",
           *trace, body]
    (target / "tb_replay.sv").write_text("\n".join(top))
    if native_delays is not None:
        receipt = {"native_delays_fs": native_delays}
        if native_write_gap:
            receipt["native_write_gap"] = native_write_gap
    elif native_vcd:
        receipt = {"native_testbench_defaults": True}
    else:
        receipt = {"time_unit": "1/9 ps", "controller_profile": profile, "legacy_bridge": bridge}
    (target / "delays.json").write_text(json.dumps(receipt, indent=2) + "\n")


def transactions(log):
    ar, aw, w, rd, br = ([] for _ in range(5))
    signals = {"AR": ar, "AW": aw, "W": w, "R": rd, "B": br}
    for kind, tick, value in re.findall(r"^EV (AR|AW|W|R|B) (\d+)(?: ([0-9a-fA-F]+))?$", log, re.M):
        signals[kind].append((int(tick), int(value, 16) if value else 0))
    assert len(ar) == len(rd) and len(aw) == len(w) == len(br)
    rows = {}
    for kind, requests, responses in (("read", ar, rd), ("write", aw, br)):
        for i, ((req, addr), (rsp, _)) in enumerate(zip(requests, responses)):
            start, strobe = (req, 0) if kind == "read" else w[i]
            rows[kind, i+1] = (addr, strobe, (rsp - max(req, start)) * 10)
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", choices=("u55c-hbm", "u280-hbm", "u280-ddr", "u250-ddr"))
    parser.add_argument("src", type=Path)
    parser.add_argument("simulation", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--reuse-runs", action="store_true")
    native = parser.add_mutually_exclusive_group()
    native.add_argument("--native-vcd", action="store_true",
                        help="Use the unmodified Bambu AXI model and write one VCD per functional case")
    native.add_argument("--native-delay-ticks", type=int, nargs=4,
                        metavar=("READ_FWD", "READ_RET", "WRITE_FWD", "WRITE_RET"),
                        help="Use the unmodified Bambu AXI model with these DRAM-tick delays")
    parser.add_argument("--native-write-gap", type=int, default=0,
                        help="Apply a measured AW-to-W gap in the top-level harness, in accelerator cycles")
    parser.add_argument("--bridge-profile", type=Path, help="Override the current directional bridge profile")
    parser.add_argument("--controller-trace", action="store_true", help="Log calibrated controller edges")
    args = parser.parse_args()
    native_model = args.native_vcd or args.native_delay_ticks is not None
    if native_model and (args.bridge_profile or args.controller_trace):
        parser.error("Bridge profiles and controller tracing require the calibrated replay")
    if args.native_write_gap < 0 or (args.native_write_gap and args.native_delay_ticks is None):
        parser.error("--native-write-gap requires native delays and a nonnegative gap")
    target, src, sim, output = args.target, args.src, args.simulation, args.output.resolve()
    tck_ps = 1111 if target.endswith("hbm") else 833
    native_delays = None
    if args.native_delay_ticks is not None:
        if any(tick < 0 for tick in args.native_delay_ticks):
            parser.error("DRAM-tick delays must be nonnegative")
        delay_names = ("READ_FORWARD_FS", "READ_RETURN_FS", "WRITE_FORWARD_FS", "WRITE_RETURN_FS")
        native_delays = dict(zip(delay_names, (tick * tck_ps * 1000 for tick in args.native_delay_ticks)))
    output.mkdir(exist_ok=args.reuse_runs)
    folder = HERE / "inputs" / target
    expected = json.loads((folder / "provenance.json").read_text())["rtl_sha256"]
    rtl = folder / "rtl"
    assert {p.name: digest(p) for p in rtl.iterdir()} == expected
    assert subprocess.check_output(["git", "-C", src, "rev-parse", "HEAD"], text=True).strip() == (
        "6103a06d60b10b47a9e398d450a804ba4ffb2b95")
    runtime = sim / "install"
    mdpi = runtime / "share/panda/libmdpi"
    ram = Path((sim / "ramulator-prefix").read_text().strip())
    fixture = src / "panda_regressions/verilog/ramulator"
    models = output / "models.sv"
    env = dict(os.environ, PATH=f"{sim/'compiler-bin'}:{os.environ['PATH']}", CC="gcc", CXX="g++")
    env.pop("LD_LIBRARY_PATH", None)
    bridge = None
    if not native_model:
        profile_path = args.bridge_profile or HERE / "profiles/directional-20261211" / f"{target}.bridge"
        bridge = list(map(int, profile_path.read_text().split()))
    if args.reuse_runs:
        assert (output / "host").is_file() and (output / "obj/Vtb_replay").is_file()
        receipt = json.loads((output / "delays.json").read_text())
        assert bool(receipt.get("native_testbench_defaults")) == args.native_vcd
        assert receipt.get("legacy_bridge") == bridge
        assert receipt.get("native_delays_fs") == native_delays
        assert receipt.get("native_write_gap", 0) == args.native_write_gap
    else:
        upstream_models = models if native_model else output / "upstream-models.sv"
        run([sys.executable, "-B", fixture / "extract.py", upstream_models], output / "extract.log")
        if not native_model:
            models.write_text(adapt(upstream_models.read_text()))
        generate_top(rtl, models.read_text(), bridge, output, args.native_vcd, native_delays,
                     args.native_write_gap)
        verilator = "/opt/verilator/verilator-5.030/bin/verilator"
        dpi = Path(subprocess.check_output([verilator, "-getenv", "VERILATOR_ROOT"], text=True).strip()) / "include/vltstd"
        common = ["-D__M64", "-DVERILATOR", "-D__M_OUT_LVL=4", f"-I{mdpi/'include'}",
                  f"-I{runtime/'include/panda'}", f"-I{dpi}"]
        run(["/usr/bin/g++-13", "-std=c++20", *common, "-DHAVE_RAMULATOR2", f"-I{HERE/'inputs'}",
             f"-I{ram/'include'}", f"-I{ram/'include/ramulator'}", mdpi / "mdpi_driver.cpp", HERE / "host.cpp",
             f"-L{ram/'lib'}", f"-Wl,-rpath,{ram/'lib'}", "-lramulator", "-lpthread", "-o", output / "host"],
            output / "host-build.log")
        run(["/usr/bin/gcc-13", "-c", "-std=c11", "-D_GNU_SOURCE", *common, mdpi / "mdpi.c",
             "-o", output / "mdpi.o"], output / "mdpi-build.log")
        trace_options = ["--trace-vcd"] if args.native_vcd else []
        run([verilator, "--binary", "--timing", "--timescale", "1ns/1fs", "-Wno-fatal", *trace_options,
             "-CFLAGS", "-std=c++20", "-j", "4", "--top-module", "tb_replay",
             "--Mdir", output / "obj", models, output / "tb_replay.sv", *sorted(rtl.iterdir()),
             "-LDFLAGS", output / "mdpi.o"], output / "verilator-build.log", env=env)
    hardware = {r["mode"]: r for r in data(folder / "hardware.tsv")}
    hardware_tx = {} if args.native_vcd else {
        (r["mode"], r["kind"], int(r["index"])): r for r in data(folder / "hardware-transactions.tsv")
    }
    bank_base = int(json.loads((folder / "provenance.json").read_text())["bank_base"])
    results, matched = [], []
    for line in (folder / "suite.cases").read_text().splitlines():
        name, mode, words, ops, stride, seed, reads, writes, base, _ = line.split()
        case = output / name
        case.mkdir(exist_ok=args.reuse_runs)
        row = hardware[name]
        log_path = case / "run.log"
        vcd = case / "wave.vcd"
        trace_exists = not args.native_vcd or (vcd.is_file() and vcd.stat().st_size > 0)
        saved_log = log_path.read_text() if args.reuse_runs and log_path.exists() else ""
        if args.controller_trace:
            trace_exists = "CTRL " in saved_log
        if not (trace_exists and "HOST_ORACLE_PASS" in saved_log):
            launcher = case / "simulate.sh"
            command = [output / "obj/Vtb_replay", f"+mode={mode}", f"+words={words}",
                       f"+operations={ops}", f"+stride={stride}", f"+seed={seed}", f"+base={base}",
                       f"+bank_base={bank_base}", f"+reads={reads}", f"+writes={writes}",
                       f"+checksum={row['checksum']}"]
            if args.controller_trace:
                command.append("+controller_trace")
            launcher.write_text("#!/bin/sh\nexec " + shlex.join(map(str, command)) + "\n")
            launcher.chmod(0o755)
            run([output / "host", words, ops, stride, seed, mode, base, bank_base], log_path, cwd=case,
                env=dict(env, RAMULATOR2_CONFIG=str(folder / "ramulator.yaml"), BAMBU_IPC_SIM_CMD=str(launcher)), timeout=90)
        log = log_path.read_text()
        core, drain, checksum, reads_actual, writes_actual, tck = map(int, re.search(
            r"^RESULT (\d+) (\d+) (\d+) (\d+) (\d+) (\d+)$", log, re.M).groups())
        assert f"HOST_ORACLE_PASS checksum={checksum}" in log
        assert tck == tck_ps
        assert checksum == int(row["checksum"]) and (reads_actual, writes_actual) == (int(reads), int(writes))
        if args.controller_trace:
            for channel, count in (("AR", reads_actual), ("R", reads_actual), ("AW", writes_actual),
                                   ("W", writes_actual), ("B", writes_actual)):
                assert len(re.findall(rf"^CTRL {channel} \d+$", log, re.M)) == count, (name, channel)
        results.append({"mode": name, "core_cycles": core, "drain_cycles": drain,
                        "checksum": checksum, "reads": reads_actual, "writes": writes_actual, "tck_ps": tck})
        measured = transactions(log)
        if args.native_vcd:
            assert len(measured) == reads_actual + writes_actual
            assert vcd.is_file() and vcd.stat().st_size > 0
            print(target, name, core, drain, tck, "PASS", flush=True)
            continue
        references = {}
        ordinals = {"read": 0, "write": 0}
        for (reference_mode, kind, archived_index), reference in hardware_tx.items():
            if reference_mode == name:
                ordinals[kind] += 1
                references[kind, ordinals[kind]] = (archived_index, reference)
        assert set(measured) == references.keys()
        for key, (addr, strobe, latency) in measured.items():
            kind, _ = key
            index, reference = references[key]
            assert (addr, strobe) == (int(reference["a_addr"], 16), int(reference["a_wstrb"], 16)), (
                target, name, kind, index, addr, strobe, reference)
            hw_ns = float(reference.get("a_latency_ns", reference.get("L_A_ns")))
            matched.append({"mode": name, "kind": kind, "index": index,
                            "hardware_a_ns": hw_ns, "simulation_a_ns": latency})
        print(target, name, core, drain, tck, "PASS", flush=True)
    assert len(results) == 7 and len(matched) == len(hardware_tx)
    tables = [("cycles.tsv", results)]
    if not args.native_vcd:
        tables.append(("transactions.tsv", matched))
    for name, rows in tables:
        with (output / name).open("w") as handle:
            writer = csv.DictWriter(handle, rows[0], delimiter="\t")
            writer.writeheader()
            writer.writerows(rows)


if __name__ == "__main__":
    main()
