#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
repo="${GITHUB_REPOSITORY:-iqonli/msst-gha}"
tag="${MSST_ENGINE_TAG:-cpu-engine-v1}"
asset='msst-cpu-ubuntu24.04-x86_64.tar.gz'
mkdir -p work/engine build
echo "Downloading CPU engine $tag from $repo"
gh release download "$tag" -R "$repo" -p "$asset" -p "$asset.sha256" -D work/engine --clobber
( cd work/engine && sha256sum --check "$asset.sha256" )
tar -xzf "work/engine/$asset" -C work/engine
( cd work/engine && sha256sum --check SHA256SUMS )
if grep -qw avx512f /proc/cpuinfo && grep -qw avx512bw /proc/cpuinfo && grep -qw avx512dq /proc/cpuinfo && grep -qw avx512vl /proc/cpuinfo && grep -qw avx512_vnni /proc/cpuinfo; then
    variant=avx512
else
    variant=avx2
fi
if [[ "$variant" == avx2 ]] && ! grep -qw avx2 /proc/cpuinfo; then
  echo '::error::CPU lacks AVX2; no supported engine available' >&2; exit 1
fi
install -m 755 "work/engine/msst-cpu-$variant" build/msst-cpu
if ldd build/msst-cpu | grep -q 'not found'; then
  echo '::error::Required runtime library missing in prebuilt CPU engine' >&2
  ldd build/msst-cpu; exit 1
fi
echo "Engine $tag: $variant | $(sha256sum build/msst-cpu | cut -d' ' -f1)"
build/msst-cpu --help >/dev/null
if [[ -n "${GITHUB_STEP_SUMMARY:-}" ]]; then
  echo "### Native inference engine: $tag / $variant" >> "$GITHUB_STEP_SUMMARY"
fi
