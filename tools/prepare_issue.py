#!/usr/bin/env python3
"""Download issue.txt links with aria2 and expand all 7-Zip-supported archives.

All URLs download before archive extraction, so multipart volumes need not be adjacent
in issue.txt. Only extracted audio files are submitted for processing. Requires
aria2c, 7z/7zz and ffprobe on the Actions runner.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path, PurePosixPath
from urllib.parse import parse_qs, unquote, urlsplit

ROOT = Path(__file__).resolve().parent.parent
AUDIO_SUFFIXES = {'.wav','.flac','.mp3','.m4a','.mp4','.aac','.aiff','.aif','.ogg','.opus',
                  '.wma','.ape','.wv','.mka','.mkv','.webm','.ac3','.eac3','.caf','.dsf','.dff',
                  '.alac','.mp2','.tak','.tta','.aifc','.3gp','.au'}
MAX_ITEMS = 100
MAX_FILE_BYTES = 5 * 1024 ** 3
MAX_EXTRACTED_FILES = 2000


def load_urls(issue: Path, direct: str = '') -> list[str]:
    rows = issue.read_text(encoding='utf-8-sig').splitlines() if issue.is_file() else []
    urls = [r.strip() for r in rows if r.strip() and not r.lstrip().startswith('#')]
    if direct.strip():
        urls.append(direct.strip())
    if not urls:
        raise ValueError('No input URLs. Add one URL per line to root issue.txt, or supply audio_url.')
    if len(urls) > MAX_ITEMS:
        raise ValueError(f'Maximum {MAX_ITEMS} URLs per run')
    for url in urls:
        u = urlsplit(url)
        if u.scheme not in {'https','http'} or not u.netloc or u.username or u.password:
            raise ValueError(f'Invalid HTTP(S) direct URL: {url[:200]}')
    return urls


def safe_filename(url: str) -> str:
    p = unquote(urlsplit(url).path).replace('\\','/')
    base = p.rsplit('/', 1)[-1].strip()
    # QQ multimedia and similar signed links use a generic /download path;
    # the true filename (including .zip/.flac) is supplied via ?filename=.
    query_names = parse_qs(urlsplit(url).query, keep_blank_values=False).get('filename', [])
    if query_names:
        base = unquote(query_names[0]).strip()
    if not base or base in {'.','..'} or len(base) > 180:
        raise ValueError('Audio/archive URL requires a usable filename in its path: '+url[:160])
    if any(ord(c) < 32 for c in base) or '/' in base or '\\' in base:
        raise ValueError('Unsafe download filename: '+base)
    return base


def run_download(url: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.is_file() and dest.stat().st_size > 0:
        return
    cmd = ['aria2c','--no-conf=true','--continue=true','--max-tries=5','--retry-wait=4',
           '--connect-timeout=20','--timeout=90','--max-connection-per-server=8','--split=8',
           '--min-split-size=5M','--auto-file-renaming=false','--allow-overwrite=true',
           '--summary-interval=5','--console-log-level=warn','--dir='+str(dest.parent),
           '--out='+dest.name,url]
    subprocess.run(cmd,check=True)
    if not dest.is_file() or dest.stat().st_size <= 0 or dest.stat().st_size > MAX_FILE_BYTES:
        raise RuntimeError(f'Empty or oversized download: {dest}')


def seven_zip() -> str:
    for exe in ('7zz','7z','7za'):
        if shutil.which(exe):
            return exe
    raise RuntimeError('7-Zip is missing (install 7zip/p7zip-full)')


def is_continuation(filename: str) -> bool:
    f = filename.lower()
    # 7z / zip / rar split sequences: open only the first volume.
    m = re.search(r'\.(?:7z|zip|rar)\.(\d{3,})$',f)
    if m:
        return int(m.group(1)) > 1
    m = re.search(r'\.part0*(\d+)\.rar$', f)
    if m:
        return int(m.group(1)) > 1
    if re.search(r'\.(?:r\d\d|z\d\d)$', f):
        return True
    return False


def is_audio(p: Path) -> bool:
    if p.suffix.lower() not in AUDIO_SUFFIXES:
        return False
    try:
        z=subprocess.run(['ffprobe','-v','error','-select_streams','a:0',
            '-show_entries','stream=codec_name','-of','default=nw=1:nk=1',str(p)],
            capture_output=True,text=True,timeout=30)
        return z.returncode==0 and bool(z.stdout.strip())
    except (subprocess.TimeoutExpired, FileNotFoundError):
        return False


def check_archive_entries(exe: str, path: Path) -> None:
    # Inspect entry paths before extracting, reducing path traversal risk.
    proc=subprocess.run([exe,'l','-slt','-p-',str(path)],capture_output=True,text=True,timeout=120)
    if proc.returncode != 0:
        raise RuntimeError(f'7-Zip cannot read archive {path.name}: {proc.stderr[-1000:]}')
    data=proc.stdout.replace('\r','')
    parts=data.split('----------')
    entry_section=parts[-1] if len(parts)>1 else ''
    count=0
    for line in entry_section.splitlines():
        if not line.startswith('Path = '):
            continue
        item=line[7:].replace('\\','/')
        p=PurePosixPath(item)
        if p.is_absolute() or '..' in p.parts or re.match(r'^[a-zA-Z]:',item):
            raise RuntimeError(f'Unsafe path in {path.name}: {item}')
        count+=1
        if count>MAX_EXTRACTED_FILES:
            raise RuntimeError(f'Too many entries in archive {path.name}')


def extract(exe: str, archive: Path, dest: Path) -> None:
    check_archive_entries(exe,archive)
    dest.mkdir(parents=True,exist_ok=True)
    proc=subprocess.run([exe,'x','-y','-p-','-aoa','-o'+str(dest),str(archive)],
        text=True,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,timeout=600)
    if proc.returncode != 0:
        raise RuntimeError(f'7-Zip extraction failed for {archive.name}: {proc.stderr[-1500:]}')
    files=[p for p in dest.rglob('*') if p.is_file()]
    if len(files)>MAX_EXTRACTED_FILES or sum(p.stat().st_size for p in files)>6*1024**3:
        raise RuntimeError('Extracted archive exceeds file count / space budget')
    for p in dest.rglob('*'):
        if p.is_symlink():
            raise RuntimeError(f'Symlink in archive is not permitted: {p}')


def prepare(issue: Path, direct: str, root: Path, smoke: bool=False) -> list[dict]:
    stage=root/'downloads'
    stage.mkdir(parents=True,exist_ok=True)
    if smoke:
        sound=stage/'smoke.wav'
        subprocess.run(['ffmpeg','-nostdin','-hide_banner','-loglevel','error','-y','-f','lavfi',
            '-i','sine=frequency=440:sample_rate=44100:duration=3', '-ac','2','-c:a','pcm_s16le',str(sound)],check=True)
        files=[sound]
    else:
        urls=load_urls(issue,direct)
        by_name={}
        for url in urls:
            name=safe_filename(url)
            if name.casefold() in by_name:
                if url != by_name[name.casefold()]:
                    raise ValueError('Different URLs have identical filenames (multipart files need distinct names): '+name)
                continue
            by_name[name.casefold()]=url
        # Important: finish all downloads BEFORE trying any archive.
        for name,url in by_name.items():
            dest=stage/safe_filename(url)
            print(f'::group::aria2 download: {dest.name}',flush=True)
            try: run_download(url,dest)
            finally: print('::endgroup::',flush=True)
        files=sorted(x for x in stage.iterdir() if x.is_file() and not x.name.endswith('.aria2'))
    found=[]
    exe=None
    archive_num=0
    for candidate in files:
        if is_audio(candidate):
            found.append(candidate)
            continue
        if is_continuation(candidate.name):
            print('Deferred multipart volume: '+candidate.name,flush=True)
            continue
        if exe is None: exe=seven_zip()
        archive_num+=1
        extracted=root/'extracted'/f'archive_{archive_num:03}'
        print(f'::group::7-Zip extract: {candidate.name}',flush=True)
        try: extract(exe,candidate,extracted)
        finally: print('::endgroup::',flush=True)
        audios=sorted((x for x in extracted.rglob('*') if x.is_file() and is_audio(x)),key=str)
        if not audios:
            raise RuntimeError(f'Archive {candidate.name} contains no supported audio')
        found.extend(audios)
    if not found:
        raise RuntimeError('No decodable audio discovered (check missing multipart volumes)')
    if len(found)>MAX_ITEMS:
        raise RuntimeError(f'Too many audio tracks ({len(found)}), limit {MAX_ITEMS}')
    items=[{'index':i,'name':p.name,'source':str(p.resolve())} for i,p in enumerate(found,1)]
    root.mkdir(parents=True,exist_ok=True)
    (root/'playlist.json').write_text(json.dumps(items,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(f'Input preparation complete: {len(files)} downloads, {len(items)} audio tracks',flush=True)
    return items


def main():
    p=argparse.ArgumentParser()
    p.add_argument('--issue',type=Path,default=ROOT/'issue.txt')
    p.add_argument('--audio-url',default='')
    p.add_argument('--work-dir',type=Path,default=ROOT/'work')
    p.add_argument('--smoke',action='store_true')
    a=p.parse_args()
    prepare(a.issue,a.audio_url,a.work_dir,a.smoke)

if __name__=='__main__':
    main()
