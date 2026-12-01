#!/usr/bin/env bash
set -euo pipefail

fail() { printf '%s\n' "$*" >&2; exit 1; }

here=$(cd -- "$(dirname -- "$0")" && pwd)
campaign=${HACC_CAMPAIGN:-ramcal-20261130}
account=${HACC_USER:-}
downloads=${HACC_BUNDLES:-"$HOME/Downloads/ferrandi-hacc-bundles"}
results=${HACC_RESULTS_DIR:-"$HOME/Downloads/hacc-ramcal-results"}
build="$account@hacc-build-01.inf.ethz.ch"
remote_dir="hacc-ramcal/$campaign"
ssh_config=(-o ConnectTimeout=12)
[[ "$campaign" =~ ^[[:alnum:]][[:alnum:]_-]*$ ]] || fail "Invalid HACC_CAMPAIGN."

archives=(
    hacc-memory-benchmark-u280-hbm.29hJpCc2.tar.gz
    hacc-memory-benchmark-u280-hbm-ila-ac.39pGcIbW.tar.gz
    hacc-memory-benchmark-u280-ddr.c05n9rTo.tar.gz
    hacc-memory-benchmark-u280-ddr-ila-ac.NhH6UBOA.tar.gz
    hacc-memory-benchmark.GpiLzCNJ.tar.gz
    hacc-memory-benchmark-u55c-ila-ac.xTLxY64w.tar.gz
)

target_node() {
    case "$1" in
        u280-hbm-base|u280-hbm-ila|u280-ddr-base|u280-ddr-ila) printf 'hacc-legacy-01\n' ;;
        u55c-hbm-base|u55c-hbm-ila) printf 'hacc-u55c-01\n' ;;
        *) fail "Unknown target: $1" ;;
    esac
}

on_node() {
    local node=$1 command
    shift
    printf -v command '%q ' "$@"
    ssh "${ssh_config[@]}" -tt "$account@$node.inf.ethz.ch" \
        "runner='$remote_dir/hacc-node-auto-bdf.sh'; if [ ! -f \"\$runner\" ]; then runner='$remote_dir/hacc-node.sh'; fi; exec bash -l \"\$runner\" $command"
}

action=${1:-help}
if [[ "$#" -gt 0 ]]; then shift; fi
case "$action" in
    stage|refresh|inventory|run|trace|ila|collect)
        [[ "$account" =~ ^[[:alnum:]_][[:alnum:]_-]*$ ]] || fail "Set HACC_USER to your ETH username."
        ;;
esac
case "$action" in
    stage)
        files=()
        for archive in "${archives[@]}"; do
            [[ -s "$downloads/$archive" ]] || fail "Missing bundle: $downloads/$archive"
            files+=("$downloads/$archive")
        done
        sums=$(mktemp)
        trap 'rm -f "$sums"' EXIT
        (cd "$downloads" && shasum -a 256 "${archives[@]}") > "$sums"
        sha=$(shasum -a 256 "$here/hacc-node.sh")
        printf '%s  hacc-node.sh\n' "${sha%% *}" >> "$sums"
        incoming=$(ssh "${ssh_config[@]}" "$build" \
            "mkdir -p '$remote_dir/bundles' && mktemp -d '$remote_dir/incoming.XXXXXXXX'")
        [[ "$incoming" == "$remote_dir/incoming."* ]] || fail "Unexpected HACC staging path."
        scp "${ssh_config[@]}" "${files[@]}" "$here/hacc-node.sh" "$build:$incoming/"
        scp "${ssh_config[@]}" "$sums" "$build:$incoming/SHA256SUMS"
        ssh "${ssh_config[@]}" "$build" bash -s -- "$incoming" "$remote_dir" <<'REMOTE'
set -euo pipefail
incoming=$1 root=$2
(cd "$incoming" && sha256sum -c SHA256SUMS)
for src in "$incoming"/*.tar.gz "$incoming/hacc-node.sh" "$incoming/SHA256SUMS"; do
    name=${src##*/}
    case "$name" in
        *.tar.gz) dest="$root/bundles/$name" ;;
        *) dest="$root/$name" ;;
    esac
    if ! ln -- "$src" "$dest" 2>/dev/null; then cmp -- "$src" "$dest"; fi
    rm -- "$src"
done
rmdir "$incoming"
printf 'Staged: %s/%s\n' "$HOME" "$root"
REMOTE
        ;;
    refresh)
        incoming=$(ssh "${ssh_config[@]}" "$build" \
            "test -d '$remote_dir/bundles' && mktemp -d '$remote_dir/incoming.XXXXXXXX'")
        [[ "$incoming" == "$remote_dir/incoming."* ]] || fail "Unexpected HACC staging path."
        name=hacc-node-auto-bdf.sh
        sha=$(shasum -a 256 "$here/hacc-node.sh")
        scp "${ssh_config[@]}" "$here/hacc-node.sh" "$build:$incoming/$name"
        ssh "${ssh_config[@]}" "$build" bash -s -- "$incoming" "$remote_dir" "$name" "${sha%% *}" <<'REMOTE'
set -euo pipefail
incoming=$1 root=$2 name=$3 sha=$4
(
    cd "$incoming"
    printf '%s  %s\n' "$sha" "$name" > "$name.sha256"
    sha256sum -c "$name.sha256"
)
for file in "$name.sha256" "$name"; do
    if ! ln -- "$incoming/$file" "$root/$file" 2>/dev/null; then
        cmp -- "$incoming/$file" "$root/$file"
    fi
    rm -- "$incoming/$file"
done
rmdir "$incoming"
printf 'Updated: %s/%s/%s\n' "$HOME" "$root" "$name"
REMOTE
        ;;
    inventory)
        node=${1:?Expected experiment node}
        case "$node" in
            hacc-legacy-01|hacc-u55c-01) on_node "$node" inventory "$node" ;;
            *) fail "Unknown node: $node" ;;
        esac
        ;;
    run)
        target=${1:?Expected target}
        bdf=${2:-auto}
        node=$(target_node "$target")
        on_node "$node" run "$node" "$target" "$bdf" "${HACC_BOOKING:-unspecified}"
        ;;
    trace)
        target=${1:?Expected ILA target}
        node=$(target_node "$target")
        on_node "$node" trace "$node" "$target" "${2:-read4-256k}" "${3:-65536}"
        ;;
    ila)
        target=${1:?Expected ILA target}
        node=$(target_node "$target")
        on_node "$node" ila "$node" "$target" "${2:-read4-256k}" \
            "${HACC_HW_SERVER:?Set the Vivado hardware server for the reserved card}" \
            "${HACC_HW_DEVICE:?Set the Vivado device name for the reserved card}" \
            "${HACC_VIVADO:-vivado}"
        ;;
    collect)
        mkdir -p "$results"
        stamp=$(date -u +%Y%m%dT%H%M%SZ)
        archive="$results/$campaign-$stamp.tar.gz"
        tmp=$(mktemp "$results/.collect.XXXXXXXX")
        trap 'rm -f "$tmp"' EXIT
        ssh "${ssh_config[@]}" "$build" bash -s -- "$remote_dir" > "$tmp" <<'REMOTE'
set -euo pipefail
cd "$1"
test -d runs
files=(runs hacc-node.sh SHA256SUMS)
if [[ -f hacc-node-xrt.sh ]]; then files+=(hacc-node-xrt.sh hacc-node-xrt.sh.sha256); fi
if [[ -f hacc-node-auto-bdf.sh ]]; then files+=(hacc-node-auto-bdf.sh hacc-node-auto-bdf.sh.sha256); fi
tar -czf - "${files[@]}"
REMOTE
        tar -tzf "$tmp" > /dev/null
        ln "$tmp" "$archive"
        (cd "$results" && shasum -a 256 "${archive##*/}" > "${archive##*/}.sha256")
        printf '%s\n' "$archive"
        ;;
    send-ferrandi)
        archive=${1:?Expected a .tar.gz produced by collect}
        name=${archive##*/}
        [[ "$name" =~ ^[[:alnum:]_-]+\.tar\.gz$ && -s "$archive" && -s "$archive.sha256" ]] ||
            fail "Expected a collected archive and its checksum."
        (cd "$(dirname -- "$archive")" && shasum -a 256 -c "$name.sha256")
        ferrandi=${HACC_FERRANDI_SSH:?Set HACC_FERRANDI_SSH to your Ferrandi SSH destination}
        destination="hacc-ramcal-results/$campaign"
        incoming=$(ssh "${ssh_config[@]}" "$ferrandi" \
            "mkdir -p '$destination' && mktemp -d '$destination/incoming.XXXXXXXX'")
        [[ "$incoming" == "$destination/incoming."* ]] || fail "Unexpected Ferrandi staging path."
        scp "${ssh_config[@]}" "$archive" "$archive.sha256" "$ferrandi:$incoming/"
        ssh "${ssh_config[@]}" "$ferrandi" bash -s -- "$incoming" "$destination" "$name" <<'REMOTE'
set -euo pipefail
incoming=$1 destination=$2 name=$3
(cd "$incoming" && sha256sum -c "$name.sha256")
for file in "$name" "$name.sha256"; do
    if ! ln -- "$incoming/$file" "$destination/$file" 2>/dev/null; then
        cmp -- "$incoming/$file" "$destination/$file"
    fi
    rm -- "$incoming/$file"
done
rmdir "$incoming"
printf '%s/%s/%s\n' "$HOME" "$destination" "$name"
REMOTE
        ;;
    help)
        cat <<'HELP'
Usage: bash hacc-mac.sh COMMAND
  stage
  refresh
  inventory NODE
  run TARGET [BDF]
  trace ILA_TARGET [LABEL] [4096|65536]
  ila ILA_TARGET [LABEL]
  collect
  send-ferrandi PATH_TO_COLLECTED_TAR_GZ
HELP
        ;;
    *) fail "Unknown command: $action" ;;
esac
