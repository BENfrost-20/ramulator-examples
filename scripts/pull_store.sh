#!/usr/bin/env bash
# Pull external experiment artifacts without changing the source store.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

fail() { echo "ERROR: $*" >&2; exit 1; }
usage() {
  cat <<'HELP'
Usage: pull_store.sh [options]
  --remotes-env PATH   Trusted Bash config (default scripts/remotes.env)
  --remote-ssh SPEC    Override FERRANDI_SSH (user@host or SSH alias)
  --remote-store PATH Override FERRANDI_STORE
  --local-store PATH  Override THESIS_STORE (default ~/thesis-store)
  --ledger-dir PATH   Catalog ledger output (default <repo>/ledger)
  --local-source DIR  Read a local store instead of SSH; no network needed
  --meta-only         Pull lightweight metadata from all categories (default)
  --entry KIND/ID     Select one entry
  --kind KIND         Select a category
  --all               Select all four categories
  --full              Pull all files; requires --entry, --kind, or --all
  --dry-run           Print commands and run rsync -n; no local changes
  --no-sync           Skip catalog rebuild and ledger export
  --verify            Verify selected local entries after transfer
  --help              Show this help
Kinds: builds, hw_runs, sim_runs, vendor_sims.
Do not pull into entries being written by active runs. No source files are deleted.
HELP
}

# Parse locations first, then source config, then apply CLI overrides.
remotes_env="$REPO_ROOT/scripts/remotes.env"
explicit_env=0
remote_ssh_override= local_store_override= remote_store_override=
local_source= ledger_dir="$REPO_ROOT/ledger"
selection= entry= selected_kind= full=0 meta_explicit=0 dry_run=0 no_sync=0 verify=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --help|-h) usage; exit 0 ;;
    --remotes-env|--remote-ssh|--remote-store|--local-store|--ledger-dir|--local-source|--entry|--kind)
      [[ $# -ge 2 && -n "$2" && "$2" != --* ]] || fail "Missing value for $1"
      case "$1" in
        --remotes-env) remotes_env="$2"; explicit_env=1 ;;
        --remote-ssh) remote_ssh_override="$2" ;;
        --remote-store) remote_store_override="$2" ;;
        --local-store) local_store_override="$2" ;;
        --ledger-dir) ledger_dir="$2" ;;
        --local-source) local_source="$2" ;;
        --entry|--kind)
          [[ -z "$selection" ]] || fail "Use only one of --entry, --kind, --all"
          selection="${1#--}"
          if [[ "$selection" == entry ]]; then entry="$2"; else selected_kind="$2"; fi ;;
      esac
      shift 2 ;;
    --all)
      [[ -z "$selection" ]] || fail "Use only one of --entry, --kind, --all"
      selection=all; shift ;;
    --full) full=1; shift ;;
    --meta-only) meta_explicit=1; shift ;;
    --dry-run) dry_run=1; shift ;;
    --no-sync) no_sync=1; shift ;;
    --verify) verify=1; shift ;;
    *) fail "Unknown option: $1 (see --help)" ;;
  esac
done
if [[ -f "$remotes_env" ]]; then
  # shellcheck disable=SC1090
  source "$remotes_env"
elif [[ "$explicit_env" -eq 1 ]]; then
  fail "Remote configuration not found: $remotes_env"
fi
remote_ssh="${remote_ssh_override:-${FERRANDI_SSH:-}}"
remote_store="${remote_store_override:-${FERRANDI_STORE:-}}"
local_store="${local_store_override:-${THESIS_STORE:-$HOME/thesis-store}}"
[[ "$full" -eq 0 || "$meta_explicit" -eq 0 ]] || fail "--full and --meta-only conflict"
[[ "$full" -eq 0 || -n "$selection" ]] || fail "--full requires --entry, --kind, or --all"
[[ -z "$selection" || "$full" -eq 1 ]] || fail "--entry, --kind, and --all require --full"

valid_kind() {
  case "$1" in builds|hw_runs|sim_runs|vendor_sims) return 0 ;; *) return 1 ;; esac
}
if [[ "$selection" == entry ]]; then
  selected_kind="${entry%%/*}"
  entry_id="${entry#*/}"
  valid_kind "$selected_kind" || fail "Invalid --entry kind: $selected_kind"
  [[ "$entry" == */* && -n "$entry_id" && "$entry_id" != */* && "$entry_id" != . && "$entry_id" != .. && "$entry_id" != -* ]] || fail "Invalid --entry: expected KIND/ID"
  verify=1
elif [[ "$selection" == kind ]]; then
  valid_kind "$selected_kind" || fail "Invalid --kind: $selected_kind"
fi
if [[ -n "$local_source" ]]; then
  [[ -d "$local_source" ]] || fail "Local source directory not found: $local_source"
  local_source="$(cd "$local_source" && pwd -P)"
else
  [[ -n "$remote_ssh" && "$remote_ssh" != user@ferrandi-host && "$remote_ssh" != -* ]] || fail "Set FERRANDI_SSH or --remote-ssh; placeholder values are not usable"
  [[ -n "$remote_store" && "$remote_store" != /path/to/* && "$remote_store" != -* ]] || fail "Set FERRANDI_STORE or --remote-store; placeholder values are not usable"
fi
command -v rsync >/dev/null || fail "rsync is required"

# Canonicalize without creating directories, including in dry-run mode.
local_store="$(python3 -c 'from pathlib import Path; import sys; print(Path(sys.argv[1]).expanduser().resolve())' "$local_store")"
case "$local_store/" in "$REPO_ROOT/"*) fail "Local store must be outside the repository" ;; esac
if [[ -n "$local_source" ]]; then
  case "$local_store/" in "$local_source/"*) fail "Local destination must not be inside the source store" ;; esac
  case "$local_source/" in "$local_store/"*) fail "Local source must not be inside the destination store" ;; esac
fi

run() {
  printf 'Running:'
  printf ' %q' "$@"
  printf '\n'
  "$@"
}
rsync_args=(-rltvz --partial --progress)
if [[ "$dry_run" -eq 1 ]]; then rsync_args+=( -n ); fi
if [[ "$full" -eq 0 ]]; then
  # First-match filters: traverse directories, allow metadata, reject everything else.
  rsync_args+=( '--include=*/' '--exclude=*.xclbin' '--exclude=*.xo'
    '--exclude=*.vcd' '--exclude=*.vcd.zst' '--exclude=*.fst' '--exclude=*.dcp'
    '--exclude=*.tar.gz' '--include=manifest.json' '--include=artifacts.tsv'
    '--include=*.tsv' '--include=*.csv' '--include=*.json' '--include=*.txt'
    '--include=*.log' '--include=*.rpt' '--include=*.md' '--exclude=*' )
fi
categories=(builds hw_runs sim_runs vendor_sims)
if [[ -n "$selected_kind" ]]; then categories=("$selected_kind"); fi
for kind in "${categories[@]}"; do
  relative="$kind"
  if [[ "$selection" == entry ]]; then relative="$entry"; fi
  destination="$local_store/$relative"
  if [[ -n "$local_source" ]]; then
    source_path="$local_source/$relative"
    if [[ ! -d "$source_path" ]]; then
      [[ "$selection" != entry ]] || fail "Local entry not found: $source_path"
      continue
    fi
    source_arg="$source_path/"
  else
    # rsync 2.6.9 passes this path through the remote shell; quote it explicitly.
    remote_path="${remote_store%/}/$relative/"
    quoted_path="'${remote_path//\'/\'\\\'\'}'"
    source_arg="$remote_ssh:$quoted_path"
  fi
  if [[ "$dry_run" -eq 0 ]]; then
    mkdir -p "$destination"
  else
    echo "Dry run destination: $destination/"
    # Old rsync requires an existing parent even with -n. Simulate the leaf
    # under its nearest existing ancestor without creating a directory.
    while [[ ! -d "$(dirname "$destination")" ]]; do destination="$(dirname "$destination")"; done
  fi
  run rsync "${rsync_args[@]}" -- "$source_arg" "$destination/"
done
[[ "$dry_run" -eq 0 ]] || exit 0

verify_entries() {
  for kind in "${categories[@]}"; do
    if [[ "$selection" == entry ]]; then
      run python3 "$REPO_ROOT/scripts/catalog.py" verify "$local_store/$entry"
    else
      for manifest in "$local_store/$kind/"*/manifest.json; do
        [[ -f "$manifest" ]] || continue
        run python3 "$REPO_ROOT/scripts/catalog.py" verify "$(dirname "$manifest")"
      done
    fi
  done
}
# Full transfers retain authoritative inventories for a pre-reindex hash check.
if [[ "$verify" -eq 1 && "$full" -eq 1 ]]; then verify_entries; fi
if [[ "$no_sync" -eq 0 ]]; then
  run python3 "$REPO_ROOT/scripts/catalog.py" --store "$local_store" --ledger-dir "$ledger_dir" sync
fi
if [[ "$verify" -eq 1 ]]; then verify_entries; fi
