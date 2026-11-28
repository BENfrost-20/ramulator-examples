import argparse
from collections import deque
import csv
import json
from math import ceil
from pathlib import Path
import re
import resource
import shlex
import shutil
import subprocess
import time

import prepare_integration as vendor
import prepare_probe as single

def temperature_export(run, export, temperature):
    """Replace only the temperature macro in a private simulation-model copy."""
    vendor.verify_export(export)
    script = vendor.locate_script(export, "export-hbm")
    source = script.read_text()
    model_line = re.search(r'(?m)^( +)"([^"\n]*/hbm_model\.sv)"', source)
    if not model_line:
        raise ValueError("Cannot locate the HBM simulation model in the Vivado export")
    original = Path(model_line[2])
    model = run / "model"
    model.mkdir()
    shutil.copyfile(original, model / original.name)
    shutil.copyfile(original.parent / "HBM_vcs.vp", model / "HBM_vcs.vp")
    parameters = original.parent / "hbm_parameter.v"
    replacement, count = re.subn(
        r"(?m)^(`define[ \t]+TEMPERATURE[ \t]+)[0-9]+\b",
        lambda match: match[1] + str(temperature), parameters.read_text(),
    )
    if count != 1:
        raise ValueError("Expected one HBM model TEMPERATURE declaration")
    (model / parameters.name).write_text(replacement)

    start = source.rfind("\n  vlogan ", 0, model_line.start())
    if start < 0:
        raise ValueError("Cannot locate the vlogan command for the HBM model")
    start += len("\n  vlogan ")
    source = (source[:start] + "+incdir+" + shlex.quote(str(model)) + " "
              + source[start:model_line.start(2)] + str(model / original.name)
              + source[model_line.end(2):])
    variant = run / "export"
    shutil.copytree(export / "export-hbm", variant / "export-hbm")
    (variant / "export-bridge").symlink_to(export / "export-bridge", target_is_directory=True)
    (variant / "export.log").symlink_to(export / "export.log")
    vendor.locate_script(variant, "export-hbm").write_text(source)
    return variant, {name: vendor.sha(model / name) for name in (
        original.name, "HBM_vcs.vp", parameters.name,
    )}


def capture_simulation(work, run, samples, warmup, temperature):
    path = run / f"vcs-{samples}.csv"
    stdout = run / f"vcs-{samples}.stdout.log"
    args = [str(work / "spaced_simv"), "-no_save", "-licqueue",
            f"+samples={samples}", f"+warmup={warmup}", f"+csv={path}"]
    records = []
    tail = deque(maxlen=30)
    start = time.monotonic()
    cpu_before = resource.getrusage(resource.RUSAGE_CHILDREN)
    with stdout.open("wb") as log:
        with subprocess.Popen(args, cwd=work, stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as proc:
            for index, line in enumerate(proc.stdout):
                tail.append(line)
                if line.startswith((b"SPACED_READS_PASS", b"HBM_TEMPERATURE")):
                    records.append(line.decode(errors="replace"))
                    log.write(line)
                elif index < 35:
                    log.write(line)
            proc.wait()
            log.write(b"\n--- Last simulator messages ---\n")
            log.writelines(tail)
    wall = time.monotonic() - start
    cpu_after = resource.getrusage(resource.RUSAGE_CHILDREN)
    if proc.returncode:
        raise ValueError(f"VCS exited {proc.returncode}; inspect {stdout}")

    passed = next((re.fullmatch(r"SPACED_READS_PASS samples=(\d+) simulated_ps=(\d+)\s*", line)
                   for line in records if line.startswith("SPACED_READS_PASS")), None)
    if not passed or int(passed[1]) != samples:
        raise ValueError(f"VCS did not complete {samples} reads; inspect {stdout}")
    with path.open() as stream:
        rows = list(csv.DictReader(stream))
    if len(rows) != samples:
        raise ValueError(f"Expected {samples} CSV rows in {path}")
    for index, row in enumerate(rows, 1):
        ar, valid, r, latency = (int(row[key]) for key in
                                 ("ar_cycle", "rvalid_cycle", "r_cycle", "latency_cycles"))
        if int(row["sample"]) != index or not ar < valid == r or latency != r - ar:
            raise ValueError(f"Invalid AXI timing at sample {index} in {path}")

    status = [record.strip() for record in records if record.startswith("HBM_TEMPERATURE")]
    result = {
        "samples": samples,
        "warmup_cycles": warmup,
        "model_temperature_c": temperature,
        "temperature_status": status,
        "simulation_wall_seconds": round(wall, 6),
        "simulation_cpu_seconds": round((cpu_after.ru_utime - cpu_before.ru_utime)
                                        + (cpu_after.ru_stime - cpu_before.ru_stime), 6),
        "simulated_ps": int(passed[2]),
        "measurement_cycles": int(rows[-1]["r_cycle"]),
        "argv": args,
    }
    (run / "simulation.json").write_text(json.dumps(result, indent=2) + "\n")
    print(f"PASS {samples} reads, simulation wall time {wall:.3f} s", flush=True)
    return path


def main():
    src = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description="Run the fixed-address U55C probe with AMD HBM in VCS.")
    parser.add_argument("--vendor-run", type=Path,
                        default=vendor.ROOT / "integration-runs/run_20261117_191951_121861")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--prepare-only", action="store_true")
    parser.add_argument("--samples", type=int, default=1000)
    parser.add_argument("--warmup", type=int, default=292)
    parser.add_argument("--temperature-c", type=int, default=70,
                        help="AMD model temperature in Celsius (default: 70, within the 3.9 us refresh band)")
    args = parser.parse_args()
    if not 1 <= args.samples <= 1000 or not 0 <= args.warmup < 390 or not 0 <= args.temperature_c <= 95:
        parser.error("Use 1–1000 samples, 0–389 warm-up cycles and 0–95 degrees Celsius.")
    run = args.output.resolve()
    export = args.vendor_run.resolve()
    if run == vendor.ROOT or any(run == p or p in run.parents for p in
                                 (export, vendor.ROOT / "bridge-project", vendor.ROOT / "example")):
        raise SystemExit("Use a separate output directory")
    start = time.monotonic()
    run.mkdir()
    for name in ("fpga_kernel.sv", "control.sv"):
        shutil.copyfile(src / name, run / name)
    single.INPUT = bytes.fromhex("78563412")
    prefix, marker, rest = single.testbench().partition("  // Test sequence appended after")
    if not marker or prefix.count(".DRAM_0_STAT_TEMP()") != 1:
        raise SystemExit("Cannot locate validated testbench wiring")
    prefix = prefix.replace("  wire apb_complete, cattrip;",
                            "  wire apb_complete, cattrip;\n  wire [6:0] hbm_temp;")
    prefix = prefix.replace(".DRAM_0_STAT_TEMP()", ".DRAM_0_STAT_TEMP(hbm_temp)")
    common, marker, _ = ("  // Test sequence appended after" + rest).partition("  task automatic read_counter")
    if not marker:
        raise SystemExit("Cannot locate validated AXI-Lite tasks")
    tb = run / "tb_hbm_probe.sv"
    tb.write_text(prefix + common + (src / "spaced_sequence.sv").read_text() + vendor.TB_LOADER + "endmodule\n")
    print("RESULTS:", run, flush=True)
    if args.prepare_only:
        return

    variant, model_hashes = temperature_export(run, export, args.temperature_c)
    prepare_seconds = time.monotonic() - start
    start = time.monotonic()
    metadata = vendor.compile_vendor(run, variant)
    vendor_seconds = time.monotonic() - start
    work = run / "vcs"
    start = time.monotonic()
    vendor.command(["vlogan", "-full64", "-work", "xil_defaultlib", "-sverilog",
                    "-l", "kernel-compile.log", run / "control.sv", run / "fpga_kernel.sv", tb], work)
    kernel_seconds = time.monotonic() - start
    start = time.monotonic()
    vendor.command(["vcs", "-full64", "-t", "ps", "-licqueue", "-l", "elaborate.log",
                    "xil_defaultlib.tb_hbm_probe", "xil_defaultlib.glbl", "-o", "spaced_simv"], work)
    elaborate_seconds = time.monotonic() - start
    metadata.update(
        prepare_wall_seconds=round(prepare_seconds, 6),
        vendor_compile_wall_seconds=round(vendor_seconds, 6),
        testbench_compile_wall_seconds=round(kernel_seconds, 6),
        elaboration_wall_seconds=round(elaborate_seconds, 6),
        compile_wall_seconds=round(vendor_seconds + kernel_seconds + elaborate_seconds, 6),
        rtl_sha256={name: vendor.sha(run / name) for name in ("fpga_kernel.sv", "control.sv")},
        testbench_sha256=vendor.sha(tb),
        model_sha256=model_hashes,
        model_temperature_c=args.temperature_c,
        vendor_run=str(export),
    )
    (run / "build.json").write_text(json.dumps(metadata, indent=2) + "\n")
    path = capture_simulation(work, run, args.samples, args.warmup, args.temperature_c)
    if args.samples == 1000:
        hw = quantiles(src / "hardware.csv")
        vcs = quantiles(path)
        shift = hw[0] - vcs[0]
        rows = (("hardware", hw), ("vcs", vcs),
                (f"vcs_shifted_{shift:+d}", [value + shift for value in vcs]))
        table = "mode\tp50\tp90\tp95\tp99\tmax\n" + "".join(
            "\t".join(map(str, (label, *values))) + "\n" for label, values in rows
        )
        (run / "comparison.tsv").write_text(table)
        print(table, end="")


def quantiles(path):
    with path.open() as f:
        values = sorted(int(r["latency_cycles"]) for r in csv.DictReader(f))
    if len(values)!=1000:
        raise ValueError(f"Expected 1000 reads in {path}")
    return [values[ceil(len(values)*p)-1] for p in (.5,.90,.95,.99,1.0)]

if __name__ == "__main__":
    main()
