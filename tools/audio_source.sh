#!/usr/bin/env bash
set -euo pipefail
# Safe because AUDIO_URL is supplied via environment, never interpolated into YAML scripts.
: "${AUDIO_URL:?Set AUDIO_URL}"
mkdir -p work
case "$AUDIO_URL" in
  https://*|http://*) ;;
  *) echo "Only HTTP(S) audio URLs are supported." >&2; exit 2 ;;
esac
curl --fail --show-error --silent --location \
  --connect-timeout 20 --max-time 2400 --max-filesize 314572800 \
  --output work/source_audio "$AUDIO_URL"
size=$(stat -c%s work/source_audio)
if (( size < 1024 || size > 314572800 )); then
    echo "Source audio too small/large: $size bytes" >&2; exit 3
fi
# 44.1kHz stereo FLOAT WAV is the one internal audio format accepted by GGML CLI.
ffmpeg -nostdin -hide_banner -loglevel error -y -i work/source_audio \
  -map 0:a:0 -vn -ac 2 -ar 44100 -c:a pcm_f32le work/input.wav
