#!/usr/bin/env python3
"""Upload separated results as assets of a per-run GitHub Release.

Release assets are flat on GitHub; preserve directory identity in asset filenames.
"""
from __future__ import annotations
import os
import subprocess
from pathlib import Path

ROOT=Path(__file__).resolve().parent.parent

def main():
    repo=os.environ['GITHUB_REPOSITORY']
    run=os.environ['GITHUB_RUN_ID']
    attempt=os.environ.get('GITHUB_RUN_ATTEMPT','1')
    tag=f'msst-output-{run}-a{attempt}'
    model=os.environ.get('MODEL_ID','unknown')
    root=ROOT/'results'
    assets=[p for p in sorted(root.rglob('*')) if p.is_file()]
    if not assets:
        raise RuntimeError('No outputs to publish')
    files=[]
    for path in assets:
        if path.stat().st_size>2*1024**3:
            raise RuntimeError(f'GitHub Release asset exceeds 2 GiB limit: {path}')
        # Asset labels preserve a logical folder name without flattening collisions.
        name='__'.join(path.relative_to(root).parts)
        files.append(f'{path}#{name}')
    subprocess.run(['gh','release','create',tag,'--repo',repo,
        '--title',f'MSST separation · {model} · run {run}',
        '--notes',f'Audio separation results for Actions run {run}, attempt {attempt}. Files use double underscores to mark their logical folder.'],check=True)
    # Upload in chunks for large playlists.
    for i in range(0,len(files),20):
        subprocess.run(['gh','release','upload',tag,'--repo',repo,*files[i:i+20]],check=True)
    link=f'https://github.com/{repo}/releases/tag/{tag}'
    print('Release output: '+link,flush=True)
    if os.environ.get('GITHUB_STEP_SUMMARY'):
        with open(os.environ['GITHUB_STEP_SUMMARY'],'a') as f:
            f.write(f'\n[Download output Release]({link})\n')

if __name__=='__main__':
    main()
