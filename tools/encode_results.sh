#!/usr/bin/env bash
set -euo pipefail
format="${1:-flac}"
mkdir -p results
for name in target residual; do
  in_file="work/raw/${name}.wav"
  if [[ "$format" == "wav" ]]; then
    cp "$in_file" "results/${name}.wav"
  elif [[ "$format" == "flac" ]]; then
    ffmpeg -nostdin -hide_banner -loglevel error -y -i "$in_file" \
      -c:a flac -sample_fmt s32 -bits_per_raw_sample 24 \
      "results/${name}.flac"
  else
    echo "Unsupported format: $format" >&2
    exit 2
  fi
done
cp work/raw/report.json results/report.json
cp work/raw/integrity.json results/integrity.json
ffmpeg -version | head -n 1 > results/system.txt
uname -a >> results/system.txt
lscpu >> results/system.txt
