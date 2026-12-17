cat <<'EOF' > scripts/01_local_tests.sh
#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

REQUIRE_SUBMODULES=0
if [[ "${1:-}" == "--all-submodules" ]]; then
  REQUIRE_SUBMODULES=1
fi

failed=0
for suite in tools/tests fpga/tests validation/tests; do
  echo "=== Running $suite ==="
  python3 -B -m unittest discover -s "$suite" -v || failed=1
done

for pair in "machsuite/tests:machsuite/sources" "polybench/tests:polybench/sources"; do
  suite="${pair%%:*}"
  src_dir="${pair##*:}"
  if [[ -d "$src_dir" ]] && [[ -n "$(ls -A "$src_dir" 2>/dev/null)" ]]; then
    echo "=== Running $suite ==="
    python3 -B -m unittest discover -s "$suite" -v || failed=1
  elif [[ "$REQUIRE_SUBMODULES" -eq 1 ]]; then
    echo "ERROR: $src_dir is not initialized (required by --all-submodules)" >&2
    failed=1
  else
    echo "=== Skipping $suite ($src_dir submodule not initialized) ==="
  fi
done

echo "=== Running memory_benchmark C self-test ==="
tmp_dir="$(mktemp -d)"
trap 'rm -rf "$tmp_dir"' EXIT
cc -std=c11 -O2 -Wall -Wextra -Werror -Wno-unknown-pragmas \
  fpga/calibration/benchmark/memory_benchmark.c \
  fpga/calibration/benchmark/test_memory_benchmark.c \
  -o "$tmp_dir/memory-bench"
"$tmp_dir/memory-bench" --self-test || failed=1

if [[ "$failed" -ne 0 ]]; then
  echo "FAIL: local test suite failed" >&2
  exit 1
fi
echo "PASS: all active local tests passed"
EOF
chmod +x scripts/01_local_tests.sh#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

if [[ -f "$REPO_ROOT/env.sh" ]]; then
  # shellcheck disable=SC1091
  source "$REPO_ROOT/env.sh"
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
    parser.add_argument("--strict-pin", action="store_true", help="Fail if installed versions do not match fpga/toolchain.json")
    args = parser.parse_args(sys.argv[2:])

    toolchain_path = repo_root / "fpga" / "toolchain.json"
    toolchain = json.loads(toolchain_path.read_text()) if toolchain_path.exists() else {}
    pinned_bambu = toolchain.get("bambu", {}).get("revision")
    pinned_ramulator = toolchain.get("ramulator2", {}).get("revision")

    _, git_head = run_cmd(["git", "rev-parse", "HEAD"], cwd=repo_root)
    _, git_branch = run_cmd(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=repo_root)
    _, git_porcelain = run_cmd(["git", "status", "--porcelain"], cwd=repo_root)

    bambu_bin = shutil.which("bambu")
    bambu_info = {"found": False, "pinned_revision": pinned_bambu}
    if bambu_bin:
        resolved = Path(bambu_bin).resolve()
        rc, banner = run_cmd([str(resolved), "--version"])
        rev, branch = parse_bambu_revision(banner)
        pin_match = bool(rev and pinned_bambu and pinned_bambu.startswith(rev))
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
    receipt_path = Path(receipt_env) if receipt_env else (Path(ram_dir) / "provenance.json" if ram_dir else None)
    receipt_exists = bool(receipt_path and receipt_path.is_file())

    results_dir = os.environ.get("RESULTS_DIR", "")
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
            "RESULTS_DIR": results_dir,
            "results_dir_exists": bool(results_dir and Path(results_dir).is_dir()),
        },
        "tools": {
            "bambu": bambu_info,
            "verilator": verilator_info,
            "ramulator2": {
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

    errors = []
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

    if errors:
        for err in errors:
            print(f"ERROR: {err}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
PY
