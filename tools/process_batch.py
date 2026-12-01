#!/usr/bin/env python3
"""Process all prepared audio files with native GGML, preserving raw float WAV stems.

Encoding is a separate last step: FLAC preserves the source integer bit depth
where feasible but NEVER upsamples above the native model output sample rate;
MP3 CBR also respects the source/model sample-rate ceiling.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

ROOT=Path(__file__).resolve().parent.parent
ALLOWED_RATES_MP3=(8000,11025,12000,16000,22050,24000,32000,44100,48000)


def probe_source(src: Path) -> dict:
    cmd=['ffprobe','-v','error','-select_streams','a:0','-show_entries',
         'stream=codec_name,sample_rate,sample_fmt,bits_per_raw_sample,bits_per_sample,channels',
         '-of','json',str(src)]
    data=json.loads(subprocess.check_output(cmd,text=True))
    if not data.get('streams'):
        raise RuntimeError(f'No audio stream in {src}')
    stream=data['streams'][0]
    rate=int(stream['sample_rate'])
    if rate<8000 or rate>384000:
        raise RuntimeError(f'Unsupported source sample rate {rate} for {src}')
    codec=stream.get('codec_name','')
    raw=int(stream.get('bits_per_raw_sample') or 0)
    bits=int(stream.get('bits_per_sample') or 0)
    if codec.startswith('pcm_s16') or codec.startswith('pcm_u16'):
        bits=16
    elif codec.startswith('pcm_s24') or codec.startswith('pcm_u24'):
        bits=24
    elif codec.startswith('pcm_s32'):
        bits=32
    elif codec == 'flac' and raw in (16,24):
        bits=raw
    elif raw in (16,24,32):
        bits=raw
    flac_bits=16 if bits==16 else 24
    # FLAC cannot represent floating-point PCM; use 24-bit integer as high-quality output.
    return {'sample_rate':rate,'input_channels':int(stream.get('channels') or 2),
            'codec':codec,'input_bits':bits or None,'final_flac_bits':flac_bits,
            'bit_depth_note':('integer depth preserved' if bits in (16,24) else
                              'FLAC 24-bit integer used: original is lossy, float or >24-bit')}


def model_output_rate(raw: Path) -> int:
    """Read the unmodified float WAV written by the inference backend.

    Never infer the rate from the source file: all current BS-Roformer models
    output 44.1 kHz, but this works when a future backend outputs 48 kHz.
    """
    data=json.loads(subprocess.check_output([
        'ffprobe','-v','error','-select_streams','a:0',
        '-show_entries','stream=sample_rate','-of','json',str(raw)],text=True))
    streams=data.get('streams') or []
    if not streams or not streams[0].get('sample_rate'):
        raise RuntimeError(f'Cannot determine model output sample rate: {raw}')
    value=int(streams[0]['sample_rate'])
    if value < 8000 or value > 384000:
        raise RuntimeError(f'Unexpected native model output sample rate: {value}')
    return value


def final_sample_rate(source_rate: int, native_model_rate: int, fmt: str) -> int:
    """Never upsample past either the source or the native model output.

    Example: source 96k/model 48k -> 48k. The current model's native
    output is 44.1k, so a 96k source currently produces 44.1k FLAC.
    """
    cap=min(source_rate,native_model_rate)
    if fmt == 'flac':
        return cap
    if fmt == 'mp3':
        valid=[rate for rate in ALLOWED_RATES_MP3 if rate <= cap]
        if not valid:
            raise ValueError(f'MP3 has no supported sample rate at or below {cap} Hz')
        return max(valid)
    raise ValueError('Final format must be flac or mp3')


def encode(raw: Path, dest: Path, fmt: str, bitrate: int, meta: dict) -> dict:
    native_rate=model_output_rate(raw)
    source_rate=int(meta['sample_rate'])
    output_rate=final_sample_rate(source_rate,native_rate,fmt)
    channels=1 if meta['input_channels']==1 else 2
    if fmt=='flac':
        bits=meta['final_flac_bits']
        args=['-c:a','flac','-compression_level','12']
        if bits==16:
            args+=['-sample_fmt','s16']
        else:
            args+=['-sample_fmt','s32','-bits_per_raw_sample','24']
    elif fmt=='mp3':
        if bitrate not in (128,192,256,320):
            raise ValueError('MP3 CBR bitrate must be 128, 192, 256, or 320 kbps')
        if output_rate < 32000 and bitrate > 160:
            raise ValueError(
                f'MP3 CBR {bitrate} kbps is incompatible with {output_rate} Hz; '
                'use FLAC or select a suitable lower bitrate. No upsampling is performed.')
        args=['-c:a','libmp3lame','-b:a',f'{bitrate}k','-compression_level','0']
    else:
        raise ValueError('Final format must be flac or mp3')
    dest.parent.mkdir(parents=True,exist_ok=True)
    cmd=['ffmpeg','-nostdin','-hide_banner','-loglevel','error','-y','-i',str(raw),
         '-map','0:a:0','-vn','-ar',str(output_rate),'-ac',str(channels)]+args+[str(dest)]
    subprocess.run(cmd,check=True)
    return {'file':str(dest.relative_to(ROOT)) if dest.is_relative_to(ROOT) else str(dest),
            'source_sample_rate':source_rate,'native_model_sample_rate':native_rate,
            'sample_rate':output_rate,'output_channels':channels,
            'bits_per_sample':meta['final_flac_bits'] if fmt=='flac' else None,
            'cbr_kbps':bitrate if fmt=='mp3' else None,'bytes':dest.stat().st_size}


def safe_stem(name: str) -> str:
    name=Path(name).stem
    name=re.sub(r'[^\w\- ]+','_',name,flags=re.UNICODE).strip(' _')
    return name[:90] or 'audio'


def process(item: dict, *, model: str, model_id: str, target: str, out_format: str,
            bitrate: int, overlap: str, chunk_seconds: str, output_stems: str,
            threads: int, run_dir: Path) -> dict:
    ix=int(item['index']);src=Path(item['source'])
    folder=run_dir/f'{ix:03d}_{safe_stem(item["name"])}'
    scratch=ROOT/'work'/'tracks'/f'{ix:03d}'
    scratch.mkdir(parents=True,exist_ok=True)
    folder.mkdir(parents=True,exist_ok=True)
    try:
        print(f'::group::[{ix}] {src.name} (decode → GGML CPU → encode)',flush=True)
        meta=probe_source(src)
        input_wav=scratch/'input.wav'
        subprocess.run(['ffmpeg','-nostdin','-hide_banner','-loglevel','error','-y','-i',str(src),
            '-map','0:a:0','-vn','-ac','2','-ar','44100','-c:a','pcm_f32le',str(input_wav)],check=True)
        raw_dir=scratch/'raw';raw_dir.mkdir(exist_ok=True)
        cmd=[str(ROOT/'build/msst-cpu'),'--model',str(ROOT/'models'/f'{model_id}.gguf'),
             '--input',str(input_wav),'--output-dir',str(raw_dir),
             '--model-id',model_id,'--target-label',target,'--report-json',str(raw_dir/'report.json')]
        if overlap!='auto':
            cmd+=['--overlap',overlap]
        if chunk_seconds!='auto':
            cmd+=['--chunk-size',str(int(chunk_seconds)*44100)]
        env=os.environ.copy();env['MSST_THREADS']=str(threads)
        t=time.monotonic()
        subprocess.run(cmd,check=True,env=env)
        # Python uses only stdlib for the integrity check; keep untouched float32 WAV stems.
        subprocess.run(['python3',str(ROOT/'tools/verify_audio.py'),str(input_wav),
            str(raw_dir/'target.wav'),str(raw_dir/'residual.wav'),
            '--report',str(raw_dir/'integrity.json')],check=True)
        info={'index':ix,'name':item['name'],'source':meta,'model':model_id,
              'overlap':overlap,'chunk_seconds':chunk_seconds,
              'raw_format':'PCM float32 WAV, 44100 Hz stereo',
              'final_format':out_format,'final_files':[], 'elapsed_seconds':round(time.monotonic()-t,3)}
        for stem in ('target','residual'):
            if output_stems not in ('both',stem):
                continue
            encoded=encode(raw_dir/(stem+'.wav'),folder/(stem+'.'+out_format),out_format,bitrate,meta)
            encoded['stem']=stem
            info['final_files'].append(encoded)
        shutil.copy2(raw_dir/'report.json',folder/'report.json')
        shutil.copy2(raw_dir/'integrity.json',folder/'integrity.json')
        (folder/'source.json').write_text(json.dumps(info,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        print(f'[{ix}] Finished {item["name"]}: {len(info["final_files"])} {out_format.upper()} output(s)',flush=True)
        return info
    finally:
        print('::endgroup::',flush=True)
        # Avoid accumulating 32-bit raw audio and intermediate files across a batch.
        shutil.rmtree(scratch,ignore_errors=True)


def main():
    p=argparse.ArgumentParser()
    p.add_argument('--playlist',type=Path,default=ROOT/'work/playlist.json')
    p.add_argument('--model-id',required=True)
    p.add_argument('--format',choices=['flac','mp3'],default='flac')
    p.add_argument('--mp3-kbps',type=int,choices=[128,192,256,320],default=320)
    p.add_argument('--overlap',choices=['auto','2','4','6','8'],default='4')
    p.add_argument('--chunk-seconds',choices=['auto','10','15','20'],default='auto')
    p.add_argument('--batch-files',type=int,choices=[1,2],default=1)
    p.add_argument('--output-stems',choices=['both','target','residual'],default='both')
    a=p.parse_args()
    catalog=json.loads((ROOT/'models.json').read_text(encoding='utf-8'))
    if a.model_id not in catalog:
        raise ValueError('Unknown model ID')
    entries=json.loads(a.playlist.read_text(encoding='utf-8'))
    if not entries:
        raise RuntimeError('No audio items')
    root=ROOT/'results';root.mkdir(parents=True,exist_ok=True)
    target=catalog[a.model_id]['target_label']
    items=[]
    failures=[]
    kwargs=dict(model=str(ROOT/'models'/f'{a.model_id}.gguf'),model_id=a.model_id,target=target,
                out_format=a.format,bitrate=a.mp3_kbps,overlap=a.overlap,
                chunk_seconds=a.chunk_seconds,output_stems=a.output_stems,
                threads=max(1,4//a.batch_files),run_dir=root)
    with concurrent.futures.ThreadPoolExecutor(max_workers=a.batch_files) as pool:
        futures={pool.submit(process,item,**kwargs):item for item in entries}
        for future in concurrent.futures.as_completed(futures):
            try:items.append(future.result())
            except Exception as e:
                item=futures[future];failures.append({'name':item['name'],'error':str(e)})
                print(f'::error::Failed audio {item["name"]}: {e}',flush=True)
    items.sort(key=lambda i:i['index'])
    report={'model':a.model_id,'final_format':a.format,'mp3_cbr_kbps':a.mp3_kbps if a.format=='mp3' else None,
            'overlap':a.overlap,'batch_files':a.batch_files,'output_stems':a.output_stems,
            'success_count':len(items),'failure_count':len(failures),'items':items,'failures':failures}
    (root/'manifest.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    summary=os.environ.get('GITHUB_STEP_SUMMARY')
    if summary:
        with open(summary,'a',encoding='utf-8') as f:
            f.write(f'## MSST CPU batch: {len(items)}/{len(entries)} successful\n\n')
            f.write(f'Model: `{a.model_id}` · Format: `{a.format}` · Overlap: `{a.overlap}`\n\n')
            f.write('| Item | Result | Source Hz | Output Hz |\n|---|---|---:|---:|\n')
            for item in items:
                f.write(f'| {item["index"]:03d} {item["name"].replace("|","_")} | success | {item["source"]["sample_rate"]} | {item["final_files"][0]["sample_rate"]} |\n')
            for item in failures:
                f.write(f'| {item["name"].replace("|","_")} | **FAILED** | — | — |\n')
    if failures:
        raise RuntimeError(f'{len(failures)} audio(s) failed. See manifest.json and logs; successful files remain in results/')

if __name__=='__main__':
    main()
