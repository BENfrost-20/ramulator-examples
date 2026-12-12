#!/usr/bin/env python3
"""Replay booking 100939 with the pinned Ramulator 2.1 library."""
import argparse
import importlib.util
import json
import platform
import shlex
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
VALIDATION = HERE.parent / "calibrated-sim-20261201"
REPO = HERE.parents[1]
spec = importlib.util.spec_from_file_location("campaign", VALIDATION / "run_campaign.py")
campaign = importlib.util.module_from_spec(spec)
spec.loader.exec_module(campaign)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prefix", type=Path, required=True)
    parser.add_argument("--verilator", required=True)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--capture", type=Path, default=REPO / ".fpga/hacc-results/booking-100939")
    parser.add_argument("--u250-rtl", type=Path)
    parser.add_argument("--target", action="append", choices=("u55c-hbm", "u280-hbm", "u280-ddr", "u250-ddr"))
    args = parser.parse_args()
    models = json.loads((HERE / "models.json").read_text())
    prefix, work = args.prefix.resolve(), args.work.resolve()
    work.mkdir(parents=True, exist_ok=True)
    library, receipt = campaign.audited_library(prefix, None, REPO)
    verilator = subprocess.check_output([args.verilator, "--version"], text=True).strip()
    built = {}
    for target in args.target or models:
        model = models[target]
        rtl = VALIDATION / "rtl" / model["rtl"]
        if target == "u250-ddr" and args.u250_rtl:
            rtl = args.u250_rtl.resolve()
        manifest = json.loads((args.capture / target / "results/manifest.json").read_text())
        expected = manifest["prepared_rtl_sha256"]
        files = [rtl / name for name in sorted(expected)]
        hashes = {path.name: campaign.sha(path) for path in files}
        exact = hashes == expected
        if not exact and (target != "u250-ddr" or args.u250_rtl):
            raise ValueError(f"{target}: prepared RTL differs from the hardware manifest")
        name = "u250-exact" if target == "u250-ddr" and args.u250_rtl else model["rtl"]
        obj = work / name
        flags = ["-std=c++20", f"-I{VALIDATION}", f"-I{prefix / 'include'}", f"-I{REPO / 'fpga/host'}"]
        if platform.system() == "Darwin":
            flags.append("-fms-extensions")
        command = [args.verilator, "--cc", "--exe", "--build", "-j", "4", "--Mdir", obj,
                   "--top-module", "fpga_kernel", "-Wno-fatal", "-CFLAGS", shlex.join(flags),
                   "-LDFLAGS", f"-L{library.parent} -Wl,-rpath,{library.parent} -lramulator",
                   *files, VALIDATION / "bench.cpp"]
        if name not in built:
            campaign.command(command, work / f"build-{name}.log", work)
            built[name] = obj / "Vfpga_kernel"
        path = HERE / target
        campaign.command([built[name], path / "ramulator.yaml", path / "axi.bridge",
                          path / "suite.cases", work / f"{target}.tsv",
                          work / f"{target}-transactions.tsv", str(model["bank_base"])],
                         work / f"{target}.log", work)
        raw = args.capture / target / "results"
        simulated = campaign.read_csv(work / f"{target}.tsv", "\t")
        if [row["id"] for row in simulated] != list(campaign.MODES):
            raise ValueError(f"{target}: incomplete simulation matrix")
        for sim in simulated:
            mode = sim["id"]
            host, = campaign.read_csv(raw / mode / f"{mode}.csv")
            if (sim["status"], sim["checksum"], sim["reads"], sim["writes"]) != (
                    host["status"], host["checksum"], host["logical_reads"], host["logical_writes"]):
                raise ValueError(f"{target}/{mode}: hardware oracle mismatch")
        (work / f"{target}-provenance.json").write_text(json.dumps({
            "ramulator": receipt, "verilator": verilator, "rtl_exact": exact, "rtl_sha256": hashes,
            "bank_base": model["bank_base"], "input_sha256": {
                name: campaign.sha(path / name) for name in ("ramulator.yaml", "axi.bridge", "suite.cases")
            }
        }, indent=2) + "\n")
        print(f"{target}: seven oracle checks passed (exact deployment RTL: {exact})")


if __name__ == "__main__":
    main()
