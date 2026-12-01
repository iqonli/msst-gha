#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

# Exact snapshots previously inspected through the GitHub API, Dec 1 2026.
BSR_SHA="a7b9625f0f4146cacf3c46080d1139833cd4d4c2"
GGML_SHA="bb877c0c51f38c52ee2d5e41d58e3d0c20f3fed4"

fetch_commit() {
    local dir="$1" url="$2" sha="$3"
    if [[ -d "$dir/.git" ]]; then
        local actual
        actual="$(git -C "$dir" rev-parse HEAD)"
        if [[ "$actual" == "$sha" ]]; then
            echo "[vendor] $dir already at $sha"
            return
        fi
        echo "Unexpected checkout $dir at $actual instead of $sha" >&2
        exit 1
    fi
    mkdir -p "$(dirname "$dir")"
    git init -q "$dir"
    git -C "$dir" remote add origin "$url"
    # Fetch by reachable commit SHA, rather than assuming an upstream branch stays fixed.
    git -C "$dir" fetch --depth 1 origin "$sha"
    git -C "$dir" checkout -q --detach FETCH_HEAD
    [[ "$(git -C "$dir" rev-parse HEAD)" == "$sha" ]]
}

fetch_commit vendor/bsroformer https://github.com/chenmozhijin/BSRoformer.cpp.git "$BSR_SHA"
fetch_commit vendor/ggml https://github.com/ggml-org/ggml.git "$GGML_SHA"
python3 tools/patch_vendor.py
printf 'Vendor checkouts and patches prepared.\n'
