#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

# Tests may opt out of machine-local configuration. env.sh should preserve defaults.
if [[ "${RUNNER_SKIP_ENV:-0}" != 1 && -f "$REPO_ROOT/env.sh" ]]; then
  set -a
  source "$REPO_ROOT/env.sh"
  set +a
fi




python3 - "$REPO_ROOT" "$@" <<'PY'
import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import socket
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path


def run_cmd(cmd, cwd=None):
    try:
        proc = subprocess.run(
            cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=15
        )
        return proc.returncode, proc.stdout.strip()
    except Exception as exc:
        return -1, str(exc)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def parse_bambu_revision(banner: str):
    m = re.search(r"Revision\s+([0-9a-fA-F]{7,40})(?:[- ]([^\s]+))?", banner)
    if not m:
        return None, None
    return m.group(1), m.group(2)


def find_ramulator_libs(ram_dir: str):
    if not ram_dir:
        return []
    root = Path(ram_dir)
    if not root.exists():
        return []
    libs = []
    for pattern in ("*.so", "*.so.*", "*.dylib"):
        for p in sorted(root.rglob(pattern)):
            if p.is_file() and not p.is_symlink() and "ramulator" in p.name.lower():
                libs.append({"path": str(p.resolve()), "sha256": sha256_file(p)})
    return libs


def main():
    repo_root = Path(sys.argv[1])
    parser = argparse.ArgumentParser(description="Inspect environment and emit a provenance manifest.")
    parser.add_argument("--out", help="Write manifest JSON to this path instead of stdout")
    parser.add_argument("--require-sim", action="store_true", help="Fail if bambu, verilator, or ramulator lib is missing")
    parser.add_argument("--strict-pin", action="store_true", help="Fail if either tool does not match the pin")
    parser.add_argument("--pin-file", type=Path, default=repo_root / "fpga/toolchain.json")
    args = parser.parse_args(sys.argv[2:])

    try:
        toolchain = json.loads(args.pin_file.read_text())
    except (OSError, ValueError) as exc:
        parser.error(f"Cannot read pin file {args.pin_file}: {exc}")
    pinned_bambu = toolchain.get("bambu", {}).get("revision")
    pinned_ramulator = toolchain.get("ramulator2", {}).get("revision")

    _, git_head = run_cmd(["git", "rev-parse", "HEAD"], cwd=repo_root)
    _, git_branch = run_cmd(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=repo_root)
    _, git_porcelain = run_cmd(["git", "status", "--porcelain"], cwd=repo_root)

    bambu_bin = shutil.which("bambu")
    bambu_info = {"found": False, "revision": None, "matches_pin": False, "pinned_revision": pinned_bambu}
    if bambu_bin:
        resolved = Path(bambu_bin).resolve()
        rc, banner = run_cmd([str(resolved), "--version"])
        rev, branch = parse_bambu_revision(banner)
        pin_match = bool(rc == 0 and rev and pinned_bambu and pinned_bambu.startswith(rev))
        bambu_info = {
            "found": True,
            "path": str(resolved),
            "sha256": sha256_file(resolved),
            "exit_code": rc,
            "banner": banner,
            "revision": rev,
            "branch": branch,
            "pinned_revision": pinned_bambu,
            "matches_pin": pin_match,
        }

    verilator_bin = shutil.which("verilator")
    verilator_info = {"found": False}
    if verilator_bin:
        resolved = Path(verilator_bin).resolve()
        rc, ver_out = run_cmd([str(resolved), "--version"])
        verilator_info = {
            "found": True,
            "path": str(resolved),
            "exit_code": rc,
            "version": ver_out.splitlines()[0] if ver_out else "",
        }

    ram_dir = os.environ.get("RAMULATOR2_DIR", "")
    ram_libs = find_ramulator_libs(ram_dir)
    receipt_env = os.environ.get("FPGA_RAMULATOR_RECEIPT", "")
    receipt_path = Path(receipt_env) if receipt_env else (Path(ram_dir) / "ramulator-receipt.json" if ram_dir else None)
    receipt_exists = bool(receipt_path and receipt_path.is_file())
    receipt = {}
    receipt_error = None
    try:
        if receipt_path is None:
            raise ValueError("receipt path is missing")
        receipt = json.loads(receipt_path.read_text())
        if not isinstance(receipt, dict) or not receipt.get("revision"):
            raise ValueError("receipt revision is missing")
    except (OSError, ValueError) as exc:
        receipt_error = f"Ramulator receipt missing or unreadable: {receipt_path}: {exc}"
        receipt = {}
    ram_pin = toolchain.get("ramulator2", {})
    prefix = Path(ram_dir)
    libdir = os.environ.get("RAMULATOR2_LIBDIR")
    candidates = ([Path(libdir) / "libramulator.so"] if libdir else
                  [prefix / "lib/libramulator.so", prefix / "lib64/libramulator.so",
                   *sorted((prefix / "lib").glob("*/libramulator.so"))]) if ram_dir or libdir else []
    library = next((p for p in candidates if p.is_file()), None)
    fingerprint = sha256_file(library) if library else None
    ram_match = bool(not receipt_error and library
                     and receipt.get("revision") == pinned_ramulator
                     and receipt.get("repository") == ram_pin.get("repository")
                     and receipt.get("version", "2.1") == ram_pin.get("version")
                     and receipt.get("library_sha256") == fingerprint
                     and receipt.get("build_evidence")
                     and "REPLACE" not in str(receipt["build_evidence"]))
    hash_errors = []
    for name, actual, expected in (
        ("bambu", bambu_info.get("sha256"), toolchain.get("bambu", {}).get("binary_sha256")),
        ("ramulator2", fingerprint, ram_pin.get("library_sha256")),
    ):
        if expected is not None and actual != expected:
            hash_errors.append(f"{name} SHA256 does not match pin")
            if name == "bambu":
                bambu_info["matches_pin"] = False
            else:
                ram_match = False

    thesis_store = str(Path(os.environ.get("THESIS_STORE") or "~/thesis-store").expanduser())
    manifest = {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "host": {
            "hostname": socket.gethostname(),
            "platform": platform.platform(),
            "machine": platform.machine(),
            "python": sys.version.split()[0],
        },
        "repo": {
            "root": str(repo_root),
            "branch": git_branch,
            "commit": git_head,
            "dirty": bool(git_porcelain),
        },
        "env": {
            "BAMBU_HLS": os.environ.get("BAMBU_HLS", ""),
            "RAMULATOR2_DIR": ram_dir,
            "FPGA_RAMULATOR_RECEIPT": receipt_env,
            "THESIS_STORE": thesis_store,
            "thesis_store_exists": Path(thesis_store).is_dir(),
        },
        "tools": {
            "bambu": bambu_info,
            "verilator": verilator_info,
            "ramulator2": {
                "revision": receipt.get("revision"),
                "matches_pin": ram_match,
                "receipt_error": receipt_error,
                "pinned_revision": pinned_ramulator,
                "libraries": ram_libs,
                "receipt_path": str(receipt_path) if receipt_path else "",
                "receipt_exists": receipt_exists,
            },
        },
    }

    payload = json.dumps(manifest, indent=2) + "\n"
    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(payload)
        print(f"Wrote manifest to {out_path}")
    else:
        print(payload, end="")

    errors = list(hash_errors)
    if args.require_sim:
        if not bambu_info["found"]:
            errors.append("bambu not found in PATH")
        if not verilator_info["found"]:
            errors.append("verilator not found in PATH")
        if not ram_libs:
            errors.append("no Ramulator shared library found under RAMULATOR2_DIR")
    if args.strict_pin:
        if not bambu_info.get("matches_pin"):
            errors.append(
                f"bambu revision {bambu_info.get('revision')} does not match pinned {pinned_bambu}"
            )

    if args.strict_pin and not ram_match:
        errors.append(receipt_error or f"Ramulator revision/receipt/library does not match pinned {pinned_ramulator}")
    if errors:
        for err in errors:
            print(f"ERROR: {err}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
PY
