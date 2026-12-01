#!/usr/bin/env python3
"""Flatten the already-downloaded audio playlist into a private Kaggle Dataset.

This module does not download sources and does not touch the user's issue.txt.
"""
from __future__ import annotations
import argparse
import json
import os
import re
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MAX_BYTES = 12 * 1024**3


def prepare_payload(playlist_path: Path, target: Path, owner: str, run_id: str) -> dict:
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", owner):
        raise ValueError("Invalid Kaggle username")
    if not re.fullmatch(r"[0-9]+", str(run_id)):
        raise ValueError("Run ID must be numeric")
    items = json.loads(playlist_path.read_text(encoding="utf-8"))
    if not 1 <= len(items) <= 100:
        raise ValueError("Expected 1–100 audio files")
    target.mkdir(parents=True, exist_ok=True)
    payload = []
    total = 0
    for i, row in enumerate(items, 1):
        source = Path(row["source"]).resolve(strict=True)
        if not source.is_file():
            raise ValueError("Input is not a regular file")
        total += source.stat().st_size
        if total > MAX_BYTES:
            raise ValueError("Kaggle input exceeds 12 GiB transfer budget")
        suffix = source.suffix.lower()
        if not re.fullmatch(r"\.[a-z0-9]{1,8}", suffix):
            raise ValueError("Unexpected audio filename extension")
        encoded_name = f"{i:04d}{suffix}"
        shutil.copyfile(source, target / encoded_name)
        payload.append({"index": i, "file": encoded_name,
                        "original_name": str(row["name"])[:250]})
    slug = f"msst-gha-input-{run_id}"
    dataset_id = f"{owner}/{slug}"
    (target / "playlist.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    metadata = {
        "title": f"MSST GHA input {run_id}",
        "id": dataset_id,
        "licenses": [{"name": "copyright-authors"}],
    }
    (target / "dataset-metadata.json").write_text(
        json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    return {"dataset_id": dataset_id, "slug": slug, "count": len(items), "bytes": total}


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--playlist", type=Path, default=ROOT / "work/playlist.json")
    p.add_argument("--output", type=Path, default=ROOT / "work/kaggle-dataset")
    p.add_argument("--username", default=os.environ.get("KAGGLE_USERNAME", "iqonli"))
    p.add_argument("--run-id", default=os.environ.get("GITHUB_RUN_ID", ""))
    a = p.parse_args()
    data = prepare_payload(a.playlist, a.output, a.username, a.run_id)
    print(f"Prepared private Kaggle payload: {data['count']} audio(s), "
          f"{data['bytes']} bytes, dataset {data['dataset_id']}", flush=True)


if __name__ == "__main__":
    main()
