#!/usr/bin/env python3
"""Replay booking 101023 with exact U250 RTL and audited Ramulator 2.1."""
import argparse
import importlib.util
import json
import platform
import shlex
import shutil
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
VALIDATION = HERE.parent / "calibrated-sim-20261201"
spec = importlib.util.spec_from_file_location("campaign", VALIDATION / "run_campaign.py")
campaign = importlib.util.module_from_spec(spec)
spec.loader.exec_module(campaign)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prefix", type=Path, required=True)
    parser.add_argument("--verilator", required=True)
    parser.add_argument("--rtl", type=Path, required=True)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--capture", type=Path,
                        default=REPO / ".fpga/hacc-results/booking-101023/u250-ddr")
    args = parser.parse_args()
    work, rtl, prefix = args.work.resolve(), args.rtl.resolve(), args.prefix.resolve()
    work.mkdir(parents=True, exist_ok=True)
    manifests = [json.loads(p.read_text()) for p in (args.capture / "runs").glob("*/results/manifest.json")]
    if len(manifests) != 7 or any(m != manifests[0] for m in manifests):
        raise ValueError("Expected seven identical deployment manifests")
    expected = manifests[0]["prepared_rtl_sha256"]
    files = [rtl / name for name in sorted(expected)]
    if {p.name: campaign.sha(p) for p in files} != expected:
        raise ValueError("U250 RTL differs from the hardware deployment")
    library, receipt = campaign.audited_library(prefix, None, REPO)
    flags = ["-std=c++20", f"-I{VALIDATION}", f"-I{prefix / 'include'}", f"-I{REPO / 'fpga/host'}"]
    if platform.system() == "Darwin":
        flags.append("-fms-extensions")
    obj = work / "obj"
    campaign.command([args.verilator, "--cc", "--exe", "--build", "-j", "4", "--Mdir", obj,
                      "--top-module", "fpga_kernel", "-Wno-fatal", "-CFLAGS", shlex.join(flags),
                      "-LDFLAGS", f"-L{library.parent} -Wl,-rpath,{library.parent} -lramulator",
                      *files, VALIDATION / "bench.cpp"], work / "build.log", work)
    profile = HERE / "u250-ddr"
    hardware = {r["mode"]: r for r in campaign.read_csv(HERE / "evidence/hardware.tsv", "\t")}
    model = json.loads((profile / "bridge.json").read_text())
    read_forward = round(model["read_forward_ns"] * 9000)
    write_forward = round(model["write_forward_ns"] * 9000)
    read_total = round(model["read_transport_ns"] * 9000)
    write_total = round(model["write_transport_ns"] * 9000)
    if not (0 <= read_forward <= read_total and 0 <= write_forward <= write_total):
        raise ValueError("Invalid transport split")
    bridge_values = (model["controller_period_9th_ps"], read_forward, read_total - read_forward,
                     write_forward, write_total - write_forward, model["read_pipeline_c_cycles"],
                     model["posted_b_c_cycles"], model["a_w_gap_cycles"],
                     model["c_aw_w_gap_cycles"], model["controller_data_bytes"])
    (profile / "axi.bridge").write_text(" ".join(map(str, bridge_values)) + "\n")
    for label, bridge in (("baseline", "baseline.bridge"), ("updated", "axi.bridge")):
        result, trace = work / f"{label}-cycles.tsv", work / f"{label}-transactions.tsv"
        campaign.command([obj / "Vfpga_kernel", profile / "ramulator.yaml", profile / bridge,
                          profile / "suite.cases", result, trace, "274877906944"],
                         work / f"{label}.log", work)
        rows = campaign.read_csv(result, "\t")
        if [r["id"] for r in rows] != list(campaign.MODES):
            raise ValueError("Incomplete simulation suite")
        for sim in rows:
            hw = hardware[sim["id"]]
            if (sim["status"], sim["checksum"], sim["reads"], sim["writes"]) != (
                    "pass", hw["checksum"], hw["reads"], hw["writes"]):
                raise ValueError(f"{label}/{sim['id']}: oracle or transaction count mismatch")
        for path in (result, trace):
            shutil.copyfile(path, HERE / "evidence" / path.name)
        print(f"{label}: all seven exact-RTL U250 oracle checks passed")
    provenance = {
        "ramulator": receipt, "verilator": subprocess.check_output([args.verilator, "--version"], text=True).strip(),
        "rtl_exact": True, "rtl_sha256": expected,
        "executable_sha256": campaign.sha(obj / "Vfpga_kernel"),
        "bench_sha256": campaign.sha(VALIDATION / "bench.cpp"),
        "bridge_model_sha256": campaign.sha(VALIDATION / "axi_bridge.hpp"),
        "timing_wrapper_sha256": campaign.sha(REPO / "fpga/host/ramulator_timing.hpp"),
        "bank_base": 274877906944,
        "input_sha256": {name: campaign.sha(profile / name) for name in
                         ("ramulator.yaml", "bridge.json", "baseline.bridge", "axi.bridge", "suite.cases")},
        "capture_archive_sha256": json.loads((args.capture / "VERIFIED.json").read_text())["archive_sha256"],
    }
    (HERE / "evidence/simulation-provenance.json").write_text(json.dumps(provenance, indent=2) + "\n")


if __name__ == "__main__":
    main()
