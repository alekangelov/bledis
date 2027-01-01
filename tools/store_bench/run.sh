#!/bin/sh
# Builds the key store benchmark with optimization and prints the median of each figure over
# RUNS runs (default 5). The store's sources are copied into a throwaway package, because the
# main package has a single entry point.
set -eu
root=$(cd "$(dirname "$0")/../.." && pwd)
. "$root/tools/env.sh"
runs=${RUNS:-5}
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir -p "$work/src/store"
cp "$root"/src/store/*.blood "$work/src/store/"
rm "$work"/src/store/*_tests.blood
cp "$root/tools/store_bench/main.blood" "$work/src/main.blood"
cat > "$work/package.blood" <<'PKG'
Package {
    name: "storebench"
    version: "0.1.0"
    toolchain: "0.0.30"
    src: "src"
    entry: "storebench.main"
}
PKG
(cd "$work" && blood build storebench.main --release -o "$work/bench" >&2)
i=0
while [ "$i" -lt "$runs" ]; do
    for kind in store secure; do
        for mode in bulk latency; do
            "$work/bench" "$kind" "$mode" | sed "s/^/$kind /" >> "$work/results"
        done
    done
    i=$((i + 1))
done
sort -k1,1 -k2,2 -k3,3n "$work/results" | awk -v runs="$runs" '
    { key = $1 " " $2; n[key]++; if (n[key] == int((runs + 1) / 2)) print key, $3
      if (n[key] == 1) lo[key] = $3; if (n[key] == runs) print key "_range", lo[key] "-" $3 }'
