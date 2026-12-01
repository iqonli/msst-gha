#!/usr/bin/env python3
"""Check WAV output length/format and verify that target + residual = mixture.

Only Python standard library and system FFmpeg/ffprobe are used.  Operates in
bounded memory even on a long song.  This is an I/O integrity test, not a test
of model separation quality or PyTorch/GGML numerical parity.
"""
import argparse
import json
import math
import struct
import subprocess
from pathlib import Path


def probe(path: Path) -> dict:
    raw = subprocess.check_output([
        'ffprobe', '-v', 'error', '-show_entries',
        'stream=codec_name,sample_rate,channels,duration:format=duration',
        '-of', 'json', str(path)
    ], text=True)
    data = json.loads(raw)
    if not data.get('streams'):
        raise RuntimeError(f'No audio stream in {path}')
    stream = data['streams'][0]
    rate = int(stream['sample_rate'])
    channels = int(stream['channels'])
    if rate != 44100 or channels != 2:
        raise RuntimeError(f'Unexpected sample rate/channels for {path}: {rate}/{channels}')
    duration = float(stream.get('duration') or data['format']['duration'])
    if not math.isfinite(duration) or duration <= 0:
        raise RuntimeError(f'Bad duration for {path}')
    return {'seconds': duration, 'sample_rate': rate, 'channels': channels}


def reader(path: Path):
    return subprocess.Popen([
        'ffmpeg', '-hide_banner', '-loglevel', 'error', '-i', str(path),
        '-map', '0:a:0', '-ac', '2', '-ar', '44100', '-f', 'f32le', 'pipe:1'
    ], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)


def check(mix: Path, target: Path, residual: Path):
    info = [probe(p) for p in (mix, target, residual)]
    if max(v['seconds'] for v in info) - min(v['seconds'] for v in info) > 0.03:
        raise RuntimeError(f'Duration mismatch: {info}')
    processes = [reader(path) for path in (mix, target, residual)]
    sample_count = 0
    max_err = 0.0
    sum_err = 0.0
    target_energy = 0.0
    residual_energy = 0.0
    try:
        while True:
            chunks = [p.stdout.read(65536) for p in processes]
            if not any(chunks):
                break
            if len({len(c) for c in chunks}) != 1:
                raise RuntimeError('Audio streams ended at different sample lengths')
            if len(chunks[0]) % 4:
                raise RuntimeError('Misaligned floating-point samples')
            for a, b, c in zip(*(struct.iter_unpack('<f', x) for x in chunks)):
                m, t, r = a[0], b[0], c[0]
                if not all(map(math.isfinite, (m, t, r))):
                    raise RuntimeError('Detected NaN or infinity in output')
                err = abs(m - (t + r))
                max_err = max(max_err, err)
                sum_err += err
                sample_count += 1
                target_energy += t*t
                residual_energy += r*r
        for p in processes:
            if p.wait() != 0:
                raise RuntimeError('FFmpeg decoder failed while verifying WAV')
    finally:
        for p in processes:
            if p.poll() is None:
                p.kill()
                p.wait()
    if sample_count < 2 or max_err > 2e-5:
        raise RuntimeError(f'Waveform integrity check failed (samples={sample_count}, max_error={max_err:.7g})')
    report = {
        'samples_interleaved': sample_count,
        'audio_seconds': info[0]['seconds'],
        'max_abs_mixture_reconstruction_error': max_err,
        'mean_abs_mixture_reconstruction_error': sum_err / sample_count,
        'target_rms': math.sqrt(target_energy / sample_count),
        'residual_rms': math.sqrt(residual_energy / sample_count),
        'scope': 'I/O integrity only; NOT a reference-model parity verification'
    }
    return report


def main():
    p = argparse.ArgumentParser()
    p.add_argument('mix', type=Path)
    p.add_argument('target', type=Path)
    p.add_argument('residual', type=Path)
    p.add_argument('--report', type=Path)
    args = p.parse_args()
    data = check(args.mix, args.target, args.residual)
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(data, indent=2)+'\n', encoding='utf-8')
    print(json.dumps(data, indent=2))


if __name__ == '__main__':
    main()
