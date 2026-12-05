#!/usr/bin/env bash

# Usage: bash run_scaling.sh <eBGP|iBGP>
#   eBGP -> generate.py          (one AS per layer,  writes network_layer<k>/)
#   iBGP -> generate_original.py (single AS,         writes network_k<k>/)

set -euo pipefail

if [[ $# -lt 1 ]]; then
    echo "Please pass an argument: eBGP or iBGP" >&2
    echo "usage: $0 <eBGP|iBGP>" >&2
    exit 2
fi

mode="$(printf '%s' "$1" | tr '[:upper:]' '[:lower:]')"
case "$mode" in
    ebgp) GENERATOR="generate.py";          PREFIX="network_layer" ;;
    ibgp) GENERATOR="generate_original.py"; PREFIX="network_k" ;;
    *)    echo "error: unknown argument '$1' (expected eBGP or iBGP)" >&2; exit 2 ;;
esac

K_VALUES=(${K_VALUES:-50 75 100 125 150 175 200 250 300})
SOURCE="../internet2/all/configs"
OUT="../scaling"

[[ -f "$GENERATOR" ]] || { echo "error: $GENERATOR not found in $PWD" >&2; exit 1; }
[[ -d "$SOURCE" ]]    || { echo "error: source directory not found: $SOURCE" >&2; exit 1; }
mkdir -p "$OUT"

for k in "${K_VALUES[@]}"; do
    echo "=== k=$k ($GENERATOR) ==="
    python3 "$GENERATOR" "$k" --source "$SOURCE" --output-dir "$OUT"
done
echo "done: $(printf "${PREFIX}%s " "${K_VALUES[@]}") in $OUT"