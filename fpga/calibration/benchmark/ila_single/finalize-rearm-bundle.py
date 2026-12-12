#!/usr/bin/env python3
"""Add the capture/readback handshake to a verified DDR rearm hardware bundle."""
import argparse
import hashlib
import json
import re
import shutil
import subprocess
import tarfile
import tempfile
from pathlib import Path, PurePosixPath

HERE = Path(__file__).resolve().parent
TARGETS = {
    "xcu250": ("u250-ddr-single-suite", "b77bcd7d6291778d798e929286c23f5825032f11638e2e552a87b726a5401237"),
    "xcu280": ("u280-ddr-single-suite", "7e4e398aeac2ffd76268201b06d4e14656dd5974f836d680131095d38f1a39ed"),
}


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("hardware_bundle", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    if args.output.exists():
        raise FileExistsError(args.output)
    with tempfile.TemporaryDirectory(dir=args.output.parent) as temp:
        payload = Path(temp) / "payload"
        payload.mkdir()
        with tarfile.open(args.hardware_bundle, "r:gz") as archive:
            for member in archive:
                name = PurePosixPath(member.name)
                if name.is_absolute() or ".." in name.parts or member.issym() or member.islnk():
                    raise ValueError(f"Unsafe bundle path: {member.name}")
                if member.isdir():
                    continue
                if not member.isfile():
                    raise ValueError(f"Unsupported bundle entry: {member.name}")
                path = payload / name
                path.parent.mkdir(parents=True, exist_ok=True)
                with archive.extractfile(member) as source, path.open("xb") as target:
                    shutil.copyfileobj(source, target)
        subprocess.run(["sha256sum", "--quiet", "-c", "SHA256SUMS"], cwd=payload, check=True)
        manifest_path = payload / "manifest.json"
        manifest = json.loads(manifest_path.read_text())
        target = TARGETS.get(manifest["board"])
        if (target is None or manifest["memory"] != {"m_axi_0": "DDR[0]"}
                or (manifest["ila_variant"], manifest["tool_release"], manifest["xo_sha256"])
                != (target[0], "2022.2", target[1])):
            raise ValueError("Unexpected DDR hardware bundle provenance")
        expected_xo = target[1]
        ltx = (payload / "fpga_kernel.ltx").read_text()
        if not re.search(r"ramcal_single_events_i[^\n]*control", ltx):
            raise ValueError("Missing rearm sampler VIO in the hardware probe file")
        original = payload / "provenance"
        original.mkdir()
        shutil.copyfile(manifest_path, original / "hardware-manifest.json")
        shutil.copyfile(payload / "SHA256SUMS", original / "hardware-SHA256SUMS")
        header = "oracle/fpga/calibration/benchmark/hacc_host.hpp"
        replacements = {
            header: HERE.parent / "hacc_host.hpp",
            "ila-single/run-suite-hacc.sh": HERE / "run-repeat-hacc.sh",
            "ila-single/capture.tcl": HERE / "capture.tcl",
        }
        receipt = {"hardware_bundle_sha256": sha(args.hardware_bundle),
                   "hardware_xclbin_sha256": sha(payload / "fpga_kernel.xclbin"),
                   "xo_sha256": expected_xo, "host_overrides": {}}
        for relative, source in replacements.items():
            destination = payload / relative
            receipt["host_overrides"][relative] = {
                "original_sha256": sha(destination), "replacement_sha256": sha(source)}
            shutil.copyfile(destination, original / (Path(relative).name + ".original"))
            shutil.copyfile(source, destination)
            if relative in manifest["ila_files_sha256"]:
                manifest["ila_files_sha256"][relative] = sha(destination)
        manifest["capture_protocol"] = "vio-arm-after-prefill; hold-readback-until-capture; vio-disarm"
        manifest["capture_host_sha256"] = sha(payload / header)
        manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
        (payload / "sampler-rearm-provenance.json").write_text(json.dumps(receipt, indent=2) + "\n")
        (payload / "SHA256SUMS").write_text("".join(
            f"{sha(path)}  {path.relative_to(payload)}\n" for path in sorted(payload.rglob("*"))
            if path.is_file() and path != payload / "SHA256SUMS"))
        subprocess.run(["sha256sum", "--quiet", "-c", "SHA256SUMS"], cwd=payload, check=True)
        pending = Path(temp) / "bundle.tar.gz"
        with tarfile.open(pending, "w:gz") as archive:
            for path in sorted(payload.rglob("*")):
                if path.is_file():
                    archive.add(path, arcname=str(path.relative_to(payload)), recursive=False)
        pending.replace(args.output)
    args.output.with_name(args.output.name + ".sha256").write_text(
        f"{sha(args.output)}  {args.output.name}\n")
    print(args.output)


if __name__ == "__main__":
    main()
