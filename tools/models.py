#!/usr/bin/env python3
"""Verify/download known checkpoints and convert CKPT+YAML to GGUF.

Dependencies for CONVERT only: torch-cpu, numpy, gguf, PyYAML.
VERIFY uses only the Python standard library (no torch).
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = json.loads((ROOT / 'models.json').read_text(encoding='utf-8'))
BSR_SHA = 'a7b9625f0f4146cacf3c46080d1139833cd4d4c2'
CONVERTER_VERSION = 'msst-actions-bs-fp32-v1'


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as f:
        for piece in iter(lambda: f.read(1 << 20), b''):
            h.update(piece)
    return h.hexdigest()


def verify_download(path: Path, spec: dict) -> None:
    if path.stat().st_size != spec['size']:
        raise RuntimeError(f'Unexpected size for {path.name}: got {path.stat().st_size}, want {spec["size"]}')
    actual = sha256_file(path)
    if actual != spec['sha256']:
        raise RuntimeError(f'SHA-256 mismatch for {path.name}: got {actual}, expected {spec["sha256"]}')


def download(spec: dict, parent: Path) -> Path:
    url = spec['url']
    if not url.startswith('https://huggingface.co/'):
        raise RuntimeError('Unexpected model source: ' + url)
    parent.mkdir(parents=True, exist_ok=True)
    dest = parent / spec['name']
    if dest.exists():
        verify_download(dest, spec)
        return dest
    tmp = dest.with_name(dest.name + '.part')
    tmp.unlink(missing_ok=True)
    headers = {'User-Agent': 'MSST-Actions/0.1 (verified model downloader)'}
    if os.environ.get('HF_TOKEN'):
        headers['Authorization'] = 'Bearer ' + os.environ['HF_TOKEN']
    print(f'Downloading {dest.name} ({spec["size"] / 1e6:.1f} MB) from {url}', flush=True)
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=120) as response, tmp.open('wb') as f:
            digest = hashlib.sha256()
            count = 0
            while piece := response.read(1 << 20):
                count += len(piece)
                if count > spec['size']:
                    raise RuntimeError('Download exceeds expected model size')
                f.write(piece)
                digest.update(piece)
            if count != spec['size'] or digest.hexdigest() != spec['sha256']:
                raise RuntimeError(f'Checksum/length mismatch: {dest.name}: {count} bytes {digest.hexdigest()}')
        tmp.replace(dest)
    except urllib.error.HTTPError as e:
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f'Failed to download {dest.name}: HTTP {e.code}. Try setting HF_TOKEN if access is restricted.') from e
    except Exception:
        tmp.unlink(missing_ok=True)
        raise
    return dest


def meta_path(out: Path) -> Path:
    return out.with_suffix(out.suffix + '.json')


def verify(model: str, out: Path) -> dict:
    meta = json.loads(meta_path(out).read_text(encoding='utf-8'))
    if (meta['model_id'] != model or meta['converter_version'] != CONVERTER_VERSION
            or meta['upstream_sha'] != BSR_SHA
            or meta['original_checkpoint_sha256'] != MANIFEST[model]['checkpoint']['sha256']):
        raise RuntimeError('Cached GGUF metadata does not match pinned model or converter version')
    with out.open('rb') as f:
        if f.read(4) != b'GGUF':
            raise RuntimeError('File does not begin with GGUF magic')
    if out.stat().st_size != meta['gguf_size'] or sha256_file(out) != meta['gguf_sha256']:
        raise RuntimeError('GGUF file size/hash mismatch: ' + str(out))
    print('Verified GGUF:', model, out, 'SHA-256:', meta['gguf_sha256'], flush=True)
    return meta


def convert(model: str, out: Path) -> None:
    src = ROOT / 'vendor/bsroformer/scripts/convert_to_gguf.py'
    if not src.is_file():
        raise RuntimeError('Missing pinned upstream converter; run tools/bootstrap.sh')
    if out.exists() and meta_path(out).exists():
        verify(model, out)
        return
    record = MANIFEST[model]
    stage = out.parent / ('_source_' + model)
    stage.mkdir(parents=True, exist_ok=True)
    ckpt = download(record['checkpoint'], stage)
    yaml = download(record['config'], stage)
    out.parent.mkdir(parents=True, exist_ok=True)
    partial = out.with_suffix(out.suffix + '.part')
    partial.unlink(missing_ok=True)
    try:
        cmd = [sys.executable, str(src), '--ckpt', str(ckpt), '--config', str(yaml),
               '--out', str(partial), '--dtype', 'fp32', '--arch', 'bs']
        print('Converting known BS-Roformer weights to FP32 GGUF ...', flush=True)
        subprocess.run(cmd, cwd=str(ROOT), check=True)
        with partial.open('rb') as f:
            if f.read(4) != b'GGUF':
                raise RuntimeError('Converter produced an invalid GGUF header')
        # Also verify that the Python GGUF reader can inspect every tensor.
        import gguf
        reader = gguf.GGUFReader(str(partial))
        tensor_count = len(reader.tensors)
        if tensor_count < 30:
            raise RuntimeError(f'Conversion created suspiciously few tensors: {tensor_count}')
        del reader
        partial.replace(out)
        md = {
            'model_id': model,
            'display_name': record['display_name'],
            'target_label': record['target_label'],
            'original_checkpoint_sha256': record['checkpoint']['sha256'],
            'original_config_sha256': record['config']['sha256'],
            'upstream_sha': BSR_SHA,
            'converter_version': CONVERTER_VERSION,
            'dtype': 'fp32',
            'gguf_size': out.stat().st_size,
            'gguf_sha256': sha256_file(out),
            'tensor_count': tensor_count,
        }
        meta_path(out).write_text(json.dumps(md, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        verify(model, out)
    finally:
        partial.unlink(missing_ok=True)
        # The original CKPT is never needed after the GGUF has been created.
        if out.is_file():
            shutil.rmtree(stage, ignore_errors=True)


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('mode', choices=('convert', 'verify'))
    p.add_argument('--model', choices=sorted(MANIFEST), required=True)
    p.add_argument('--output', type=Path, required=True)
    a = p.parse_args()
    if a.mode == 'convert':
        convert(a.model, a.output)
    else:
        verify(a.model, a.output)


if __name__ == '__main__':
    main()
