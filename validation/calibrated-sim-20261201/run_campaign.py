#!/usr/bin/env python3
"""Build a dual-tap Verilator bench using the archived hardware's exact Bambu RTL."""
import argparse
import csv
import hashlib
import json
import os
import platform
import shlex
import subprocess
import tarfile
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
MODES = ("repeat", "chase", "stride", "word-write", "byte-write", "mixed", "read4")
TARGETS = {
    "u280_hbm": ("u280", "u280-hbm", 0),
    "u280_ddr4": ("u280", "u280-ddr", 68719476736),
    "u55c_hbm": ("u55c", "u55c-hbm", 0),
}
BOOKING = "ila-ramcal-99877"
SWEEP = "ramcal-20261130-20261130T083136Z"
PIN = "3fec8f1cbddf75f4005426fd206342096612d100"
CASE_FIELDS = ("words", "operations", "stride_words", "seed", "logical_reads", "logical_writes",
               "buffer_address")
BRIDGE_FIELDS = ("controller_period_9th_ps", "read_transport_ns", "write_transport_ns",
                 "read_pipeline_c_cycles", "posted_b_c_cycles", "a_w_gap_cycles",
                 "c_aw_w_gap_cycles", "controller_data_bytes")


def read_csv(path, delimiter=","):
    with path.open(newline="") as stream:
        return list(csv.DictReader(stream, delimiter=delimiter))


def write_tsv(path, rows):
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]), delimiter="\t", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def audited_library(prefix, receipt, repo):
    sys.path.insert(0, str(repo))
    from tools.ramulator import pinned_ramulator, verify_install

    if platform.system() != "Darwin":
        return verify_install(prefix, receipt=receipt)
    library = prefix / "lib/libramulator.dylib"
    runtime = library.with_name("libramulator.2.dylib")
    receipt = receipt or prefix / "ramulator-receipt.json"
    evidence = json.loads(receipt.read_text())
    pin = pinned_ramulator()
    if (pin["revision"] != PIN or evidence["revision"] != PIN
            or evidence["repository"] != pin["repository"]
            or evidence["version"] != "2.1" or not evidence["build_evidence"]
            or sha(library) != evidence["library_sha256"]
            or sha(runtime) != evidence["library_sha256"]):
        raise ValueError("Ramulator library or runtime alias differs from the pinned receipt")
    return library, evidence


def command(args, log, cwd):
    with log.open("w") as stream:
        stream.write(shlex.join(str(arg) for arg in args) + "\n")
        stream.flush()
        subprocess.run(args, stdout=stream, stderr=subprocess.STDOUT, cwd=cwd, check=True)


def archived_ila_inputs(archive, work):
    captures = archive / "captures/ila-ramcal-99877-20261130T111325Z.tar.gz"
    destination = work / "archived-inputs"
    labels = {label + "-ila" for _, label, _ in TARGETS.values()}
    with tarfile.open(captures) as bundle:
        for member in bundle:
            parts = Path(member.name).parts
            if (not member.isfile() or len(parts) != 4 or parts[0] != BOOKING
                    or parts[1] not in labels or parts[2] == ".."
                    or parts[3] not in ("case.json", "host.csv")):
                continue
            path = destination.joinpath(*parts)
            path.parent.mkdir(parents=True, exist_ok=True)
            with bundle.extractfile(member) as stream:
                path.write_bytes(stream.read())
    return destination


def matrices(hacc, label, sha_inputs, ila_root=None):
    rows = []
    ila_root = ila_root or hacc
    for case_path in sorted((ila_root / BOOKING / (label + "-ila")).glob("*/case.json")):
        case = json.loads(case_path.read_text())
        host_path = case_path.parent / "host.csv"
        host, = read_csv(host_path)
        assert host["status"] == "pass"
        assert int(host["logical_reads"]) == case["expected_reads"]
        assert int(host["logical_writes"]) == case["expected_writes"]
        for host_key, case_key in (("mode", "mode"), ("words", "words"), ("operations", "operations"),
                                   ("stride_words", "stride"), ("seed", "seed")):
            assert host[host_key] == str(case[case_key])
        rows.append(dict(id=case["case"], set="ila", hardware_variant="ila", **host))
        sha_inputs.update({str(path.relative_to(ila_root)): sha(path) for path in (case_path, host_path)})
    if len(rows) != 9:
        raise ValueError(f"{label}: expected nine captures from booking 99877")
    for variant in ("base", "ila"):
        sweep_path = hacc / SWEEP / "runs" / f"{label}-{variant}" / "sweep.csv"
        sweep = read_csv(sweep_path)
        # One U55C sweep host used a hardware-specific column name.
        for row in sweep:
            if "hbm_bank" in row:
                if "memory_bank" in row:
                    raise ValueError(f"{sweep_path}: ambiguous memory-bank columns")
                row["memory_bank"] = row.pop("hbm_bank")
        if len(sweep) != 219 or any(row["status"] != "pass" for row in sweep):
            raise ValueError(f"{label}/{variant}: incomplete hardware sweep")
        rows.extend(dict(id=f"sweep-{variant}-{index:03d}", set="sweep", hardware_variant=variant, **row)
                    for index, row in enumerate(sweep))
        sha_inputs[str(sweep_path.relative_to(hacc))] = sha(sweep_path)
    return rows


def bridge(path, cfg, forward_percent, read_forward_ns=None):
    c_period, read_ns, write_ns, pipeline, posted_b, a_gap, c_gap, c_bytes = (
        cfg[field] for field in BRIDGE_FIELDS
    )
    read, write = round(read_ns * 9000), round(write_ns * 9000)
    # Quantize the split once. The two legs always sum to the configured interval.
    read_forward = read * forward_percent // 100 if read_forward_ns is None else read_forward_ns * 9000
    if not 0 <= read_forward <= read:
        raise ValueError(f"Read forward delay is outside the configured transport ({read_ns} ns)")
    write_forward = write * forward_percent // 100
    path.write_text(" ".join(map(str, (c_period, read_forward, read - read_forward,
                                      write_forward, write - write_forward, pipeline, posted_b,
                                      a_gap, c_gap, c_bytes))) + "\n")


def simulate(exe, yaml, cfg, output, label, rows, bank_base, split, read_forward_ns=None):
    cfg_path, cases = output / f"{label}.bridge", output / f"{label}.cases"
    bridge(cfg_path, cfg, split, read_forward_ns)
    cases.write_text("".join(
        "\t".join(map(str, [row["id"], MODES.index(row["mode"]), *[row[k] for k in CASE_FIELDS],
                            int(row["set"] == "ila")])) + "\n" for row in rows
    ))
    results, trace = output / f"{label}.tsv", output / f"{label}-transactions.tsv"
    command([exe, yaml, cfg_path, cases, results, trace, str(bank_base)],
            output / f"{label}.log", output)
    measured = read_csv(results, "\t")
    if len(measured) != len(rows):
        raise ValueError(f"{label}: missing simulation results")
    for hw, sim in zip(rows, measured):
        if (sim["id"] != hw["id"] or sim["status"] != "pass" or sim["checksum"] != hw["checksum"]
                or sim["reads"] != hw["logical_reads"] or sim["writes"] != hw["logical_writes"]):
            raise ValueError(f"{label}: hardware/simulator oracle or AXI counts differ for {hw['id']}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=HERE.parents[1])
    parser.add_argument("--hacc", type=Path, help="Override the archived acquisition inputs")
    parser.add_argument("--prefix", type=Path, required=True)
    parser.add_argument("--receipt", type=Path,
                        help="Override the installed receipt or the repository's verified Linux fingerprint")
    parser.add_argument("--verilator", default=os.environ.get("FPGA_VERILATOR", "verilator"))
    parser.add_argument("--work", type=Path, required=True, help="Empty or existing build directory")
    parser.add_argument("--output", type=Path, required=True, help="New evidence directory")
    parser.add_argument("--target", choices=TARGETS, action="append",
                        help="Restrict a run to these targets; the default is all three")
    parser.add_argument("--short-only", action="store_true", help="Run the 27 matched ILA cases only")
    parser.add_argument("--read-forward-ns", type=int,
                        help="Replay the 50/50 control and a read-only split with this forward delay")
    args = parser.parse_args()
    if args.read_forward_ns is not None and args.read_forward_ns < 0:
        parser.error("--read-forward-ns must be nonnegative")
    repo, prefix = args.repo.resolve(), args.prefix.resolve()
    output, work = args.output.resolve(), args.work.resolve()
    output.mkdir(parents=True, exist_ok=False)
    work.mkdir(parents=True, exist_ok=True)
    library, receipt = audited_library(prefix, args.receipt, repo)
    verilator = subprocess.check_output([args.verilator, "-V"], text=True).splitlines()[0]
    hacc = (args.hacc or repo / "fpga/calibration/results").resolve()
    archive = repo / "fpga/calibration/results/ila-ac-20261130"
    ila_root = hacc if args.hacc else archived_ila_inputs(archive, work)
    config = json.loads((HERE / "bridge.json").read_text())
    provenance = {
        "ramulator": receipt, "verilator": verilator,
        "bambu_hls_revision": "622610fd517e38cd1fb7a47f1dfc3314314a1778",
        "target_rtl": {}, "hacc_input_sha256": {},
        "bridge_sha256": sha(HERE / "bridge.json"),
        **({"read_forward_ns_override": args.read_forward_ns} if args.read_forward_ns is not None else {}),
        "bench_sha256": sha(HERE / "bench.cpp"),
        "bridge_model_sha256": sha(HERE / "axi_bridge.hpp"),
        "ramulator_timing_sha256": sha(repo / "fpga/host/ramulator_timing.hpp"),
    }
    executables = {}
    for target, (family, hw_label, bank_base) in TARGETS.items():
        if args.target and target not in args.target:
            continue
        rtl = HERE / "rtl" / family
        deployment = archive / "sources" / f"{hw_label}-ila" / "deployment/manifest.json"
        expected = json.loads(deployment.read_text())["prepared_rtl_sha256"]
        if {path.name: sha(path) for path in rtl.iterdir()} != expected:
            raise ValueError(f"{target}: Bambu prepared RTL differs from the ILA deployment")
        provenance["target_rtl"][target] = expected
        if family not in executables:
            print(f"Building the Bambu RTL testbench for {target}", flush=True)
            obj = work / family
            flags = ["-std=c++20", f"-I{HERE}", f"-I{prefix / 'include'}",
                     f"-I{repo / 'fpga/host'}"]
            if platform.system() == "Darwin":
                flags.append("-fms-extensions")
            linker = f"-L{library.parent} -Wl,-rpath,{library.parent} -lramulator"
            compiler = os.environ.get("FPGA_VERILATOR_CXX")
            tool_options = ["-MAKEFLAGS", shlex.join([f"CXX={compiler}", f"LINK={compiler}"])] if compiler else []
            command([args.verilator, "--cc", "--exe", "--build", "-j", "6", *tool_options, "--Mdir", obj,
                     "--top-module", "fpga_kernel", "-Wno-fatal",
                     "-CFLAGS", shlex.join(flags), "-LDFLAGS", linker,
                     *sorted(rtl.iterdir()), HERE / "bench.cpp"], output / f"build-{family}.log", work)
            executables[family] = obj / "Vfpga_kernel"

        rows = matrices(hacc, hw_label, provenance["hacc_input_sha256"], ila_root)
        short = [row for row in rows if row["set"] == "ila"]
        selected = short if args.short_only else rows
        write_tsv(output / f"{target}-hardware.tsv", selected)
        yaml = HERE / "profiles" / f"{target}.yaml"
        baseline_yaml = HERE / "profiles" / ("baseline-ddr4.yaml" if bank_base else "baseline-hbm.yaml")
        cfg = config[target]
        baseline = {**cfg, "read_transport_ns": 0, "write_transport_ns": 0,
                    "read_pipeline_c_cycles": 0, "posted_b_c_cycles": 1,
                    "a_w_gap_cycles": 0, "c_aw_w_gap_cycles": 0}
        if args.read_forward_ns is not None:
            for suffix, forward in (("control", None), ("model", args.read_forward_ns)):
                print(f"{target}/{suffix}: replaying {len(selected)} hardware launches", flush=True)
                simulate(executables[family], yaml, cfg, output, f"{target}-{suffix}",
                         selected, bank_base, 50, read_forward_ns=forward)
            continue
        for suffix, profile, params, cases, split in (
            ("model", yaml, cfg, selected, 50),
            ("baseline", baseline_yaml, baseline, selected, 50),
            ("split25", yaml, cfg, short, 25),
            ("split75", yaml, cfg, short, 75),
        ):
            simulate(executables[family], profile, params, output, f"{target}-{suffix}",
                     cases, bank_base, split)
    provenance["profile_sha256"] = {p.name: sha(p) for p in (HERE / "profiles").glob("*.yaml")}
    (output / "provenance.json").write_text(json.dumps(provenance, indent=2) + "\n")


if __name__ == "__main__":
    main()
