#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"
# Unit tests isolate machine settings; calibrated profiles are repository-owned.
export RUNNER_SKIP_ENV=1


REQUIRE_SUBMODULES=0
if [[ "${1:-}" == "--all-submodules" ]]; then
  REQUIRE_SUBMODULES=1
fi

failed=0
for suite in scripts/tests tools/tests fpga/tests validation/tests analysis/tests; do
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
