#!/usr/bin/env python3
"""Publish a playlist's outputs as uniquely named GitHub Release assets.

GitHub treats the part after a # in "path#label" as an asset *label*, not its
filename. Thus uploading four separate target.flac files that way yields 422
ReleaseAsset.name already exists. Stage unique actual filenames instead.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ASSET_LIMIT = 2 * 1024**3


def stage_assets(results: Path, destination: Path) -> list[Path]:
    """Stage flat files with unique on-disk filenames and a reversible map."""
    sources = [p for p in sorted(results.rglob("*")) if p.is_file()]
    if not sources:
        raise RuntimeError("No outputs to publish")
    destination.mkdir(parents=True, exist_ok=True)
    staged = []
    records = []
    for index, original in enumerate(sources, 1):
        if original.stat().st_size > ASSET_LIMIT:
            raise RuntimeError(f"GitHub Release asset exceeds 2 GiB limit: {original}")
        rel = original.relative_to(results).as_posix()
        basename = re.sub(r"[^A-Za-z0-9._-]", "_", original.name).strip("._-") or "file"
        # Ordinal prevents collisions even when GitHub normalizes filenames.
        prefix = hashlib.sha256(rel.encode("utf-8")).hexdigest()[:10]
        filename = f"{index:04d}-{prefix}-{basename[:100]}"
        dest = destination / filename
        shutil.copyfile(original, dest)
        staged.append(dest)
        records.append({"release_asset": filename, "source_relative_path": rel,
                        "bytes": original.stat().st_size})
    mapping = destination / "release-filenames.json"
    mapping.write_text(json.dumps(records, ensure_ascii=False, indent=2) + "\n",
                       encoding="utf-8")
    staged.append(mapping)
    return staged


def publish_assets(files: list[Path], repo: str, tag: str, title: str, notes: str) -> None:
    exists = subprocess.run(["gh", "release", "view", tag, "--repo", repo],
                            capture_output=True, check=False).returncode == 0
    if not exists:
        subprocess.run(["gh", "release", "create", tag, "--repo", repo,
                        "--title", title, "--notes", notes], check=True)
    # --clobber makes a retry idempotent when assets were only partially uploaded.
    for offset in range(0, len(files), 20):
        subprocess.run(["gh", "release", "upload", tag, "--repo", repo,
                        "--clobber", *map(str, files[offset:offset+20])], check=True)


def main() -> None:
    repo = os.environ["GITHUB_REPOSITORY"]
    run = os.environ["GITHUB_RUN_ID"]
    attempt = os.environ.get("GITHUB_RUN_ATTEMPT", "1")
    tag = f"msst-output-{run}-a{attempt}"
    model = os.environ.get("MODEL_ID", "unknown")
    root = ROOT / "results"
    with tempfile.TemporaryDirectory(prefix="msst-release-assets-") as temp:
        files = stage_assets(root, Path(temp))
        publish_assets(files, repo, tag,
                       f"MSST separation · {model} · run {run}",
                       "Audio separation outputs. The release-filenames.json manifest "
                       "maps flattened asset names to original per-track paths.")
    link = f"https://github.com/{repo}/releases/tag/{tag}"
    print("Release output: " + link, flush=True)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as fp:
            fp.write(f"\n[Download output Release]({link})\n")


if __name__ == "__main__":
    main()
