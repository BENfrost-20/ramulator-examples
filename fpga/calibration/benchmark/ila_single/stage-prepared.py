"""Stage a verified packaged benchmark for an Alveo timestamp build."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys


def sha(path):
    with path.open("rb") as stream:
        digest = hashlib.sha256()
        for data in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(data)
    return digest.hexdigest()


def candidates(roots):
    excluded = {".cache", ".git", ".local", ".Xil", "ip-cache", "temp", "reports", "logs", "node_modules"}
    for root in roots:
        for directory, children, files in os.walk(root):
            current = Path(directory)
            depth = len(current.relative_to(root).parts)
            children[:] = [name for name in children if depth < 12 and name not in excluded]
            if {"manifest.json", "package.json", "fpga_kernel.xo"} <= set(files):
                yield current


def main():
    repo, destination = map(Path, sys.argv[1:3])
    target, override = sys.argv[3:5]
    board = "xc" + target.split("-", 1)[0]
    home = Path.home()
    known = {
        "u55c": home / "ramcal-u55c-timestamps.F34UlVyz/prepared",
        "u280-hbm": None,
        "u280-ddr": home / "u280-ddr-suite.JketD91s/src/.fpga/hacc-memory-benchmark-u280-ddr.c05n9rTo/prepared",
        "u250-ddr": home / ("u55c-hacc-ila.gBHhMs1s/src/.fpga/ramcal-night.WfCpydb6/src/"
                            ".fpga/hacc-memory-benchmark-u250-ddr.ldaUoJ6w/prepared"),
    }
    host = "fpga/calibration/benchmark/hacc_host.hpp"
    expected_host = sha(repo / host)
    reference = {}
    if target.startswith("u280-"):
        manifest = (repo / "fpga/calibration/results/ila-ac-20261130/sources" /
                    f"{target}-ila/deployment/manifest.json")
        reference = json.loads(manifest.read_text())

    def verified(path):
        try:
            manifest = path / "manifest.json"
            manifest_sha = sha(manifest)
            info = json.loads(manifest.read_text())
            generation = info["generation"]
            if (generation["board"], generation["case"], generation["period_ns"]) != (
                    board, "memory_benchmark", 10):
                return None
            if info["host_sha256"]["oracle/" + host] != expected_host:
                return None
            if reference and reference["prepared_rtl_sha256"] != info["rtl_sha256"]:
                return None
            receipt = json.loads((path / "package.json").read_text())
            if receipt["manifest_sha256"] != manifest_sha or receipt["xo_sha256"] != sha(path / "fpga_kernel.xo"):
                return None
            return info, (manifest_sha == reference.get("prepared_manifest_sha256"))
        except (OSError, ValueError, KeyError):
            return None

    prepared = None
    info = None
    if override:
        prepared = Path(override).expanduser().resolve()
        match = verified(prepared)
        if match:
            info = match[0]
    else:
        if known[target] is not None:
            match = verified(known[target])
            if match:
                prepared, info = known[target], match[0]
        if info is None or reference:
            for candidate in candidates([home]):
                match = verified(candidate)
                if match is None:
                    continue
                if info is None or match[1]:
                    prepared, info = candidate, match[0]
                if match[1] or not reference:
                    break
    if info is None:
        raise SystemExit(f"No verified prepared XO for {target}. Set RAMCAL_{target.upper().replace('-', '_')}_PREPARED.")
    print(f"{target}: prepared XO from {prepared}", flush=True)
    print(f"XO SHA-256: {sha(prepared / 'fpga_kernel.xo')}", flush=True)
    files = ("abi.hpp", "manifest.json", "package.json", "fpga_kernel.xo",
             *info["host_sha256"], *(f"rtl/{name}" for name in info["rtl_sha256"]))
    destination.mkdir()
    for name in files:
        target_path = destination / name
        target_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(prepared / name, target_path)


if __name__ == "__main__":
    main()
