#!/usr/bin/env python3
"""Poll a private Kaggle GPU job, download its result ZIP and verify the files.

Can run in the original Action or in kaggle-collect.yml for manual recovery.
"""
from __future__ import annotations
import argparse
import json
import os
import re
import shutil
import subprocess
import time
import zipfile
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]


def classify_status(output: str) -> str:
    value = output.lower()
    if re.search(r"\b(complete|completed|success|succeeded)\b", value):
        return "complete"
    if re.search(r"\b(error|failed|cancelled|canceled)\b", value):
        return "failed"
    if re.search(r"\b(queued|running|pending|starting|preparing|submitting)\b", value):
        return "pending"
    return "unknown"


def await_job(kernel: str, poll_seconds: int, timeout_seconds: int) -> None:
    until = time.monotonic() + timeout_seconds
    while time.monotonic() < until:
        proc = subprocess.run(["kaggle", "kernels", "status", kernel],
                              capture_output=True, text=True, timeout=100)
        response = (proc.stdout or "") + "\n" + (proc.stderr or "")
        if proc.returncode != 0:
            print("Kaggle status temporarily unavailable: " + response[-250:], flush=True)
        else:
            status = classify_status(response)
            print(f"Kaggle GPU job {kernel}: {status} ({response.strip()[-180:]})", flush=True)
            if status == "complete":
                return
            if status == "failed":
                raise RuntimeError("Kaggle GPU notebook failed: " + response[-900:])
        time.sleep(poll_seconds)
    raise TimeoutError("Kaggle is still running or queued; use kaggle-collect.yml "
                       "with the original GitHub Run ID to recover outputs later.")


def extract_bundle(bundle: Path, output: Path) -> dict:
    output.mkdir(parents=True, exist_ok=True)
    max_total = 14 * 1024**3
    total = 0
    with zipfile.ZipFile(bundle, "r") as archive:
        files = [i for i in archive.infolist() if not i.is_dir()]
        if not 1 <= len(files) <= 1000:
            raise RuntimeError("Unexpected number of Kaggle output files")
        for entry in files:
            item = PurePosixPath(entry.filename)
            if not entry.filename.startswith("results/") or item.is_absolute() or ".." in item.parts:
                raise RuntimeError("Unsafe Kaggle ZIP entry")
            total += entry.file_size
            if total > max_total:
                raise RuntimeError("Kaggle output exceeds 14 GiB")
        for entry in files:
            rel = Path(*PurePosixPath(entry.filename).parts[1:])
            target = output / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(entry) as src, target.open("wb") as dst:
                shutil.copyfileobj(src, dst)
    report_path = output / "manifest.json"
    if not report_path.is_file():
        raise RuntimeError("Kaggle output lacks manifest.json")
    manifest = json.loads(report_path.read_text(encoding="utf-8"))
    items = manifest.get("items", [])
    if not items:
        raise RuntimeError("Kaggle produced no audio items")
    for item in items:
        num = int(item["index"])
        folder = output / f"{num:03d}_{num:04d}"
        for audio in item["outputs"]:
            fname = audio["name"]
            if "/" in fname or "\\" in fname or not (folder / fname).is_file():
                raise RuntimeError(f"Missing Kaggle audio output: {fname}")
            if (folder / fname).stat().st_size != audio["bytes"]:
                raise RuntimeError(f"Incorrect output size: {fname}")
    print(f"Verified {len(items)} GPU-separated audio(s) in {output}", flush=True)
    return manifest


def collect(state_path: Path, target: Path, poll_seconds: int, max_minutes: int) -> dict:
    if not os.environ.get("KAGGLE_API_TOKEN"):
        raise RuntimeError("Missing Secret KAGGLE_API_TOKEN")
    state = json.loads(state_path.read_text(encoding="utf-8"))
    kernel = state["kernel_id"]
    if not re.fullmatch(r"[a-zA-Z0-9_-]+/[a-zA-Z0-9_-]+", kernel):
        raise ValueError("Invalid Kaggle kernel reference")
    await_job(kernel, poll_seconds, max_minutes * 60)
    recv = ROOT / "work/kaggle-output"
    recv.mkdir(parents=True, exist_ok=True)
    for attempt in range(1, 5):
        result = subprocess.run(["kaggle", "kernels", "output", kernel,
                                 "-p", str(recv), "-o",
                                 "--file-pattern", r".*msst-output-bundle\.zip$"], capture_output=True, text=True)
        bundles = list(recv.rglob("msst-output-bundle.zip"))
        if result.returncode == 0 and bundles:
            manifest = extract_bundle(bundles[0], target)
            if str(manifest.get("run_id")) != str(state["run_id"]):
                raise RuntimeError("Mismatched GitHub Run ID in Kaggle output")
            if manifest.get("model") != state["model_id"]:
                raise RuntimeError("Mismatched model ID in Kaggle output")
            if "GITHUB_STEP_SUMMARY" in os.environ:
                with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
                    f.write(f"\n### GPU result: {len(manifest['items'])} track(s) finished\n\n"
                            f"- [Kaggle notebook](https://www.kaggle.com/code/{kernel})\n"
                            f"- Source GitHub Run: {state['run_id']}\n")
            return manifest
        print(f"Kaggle output not ready yet ({attempt}/4): "
              f"{(result.stderr or result.stdout)[-300:]}", flush=True)
        time.sleep(20)
    raise RuntimeError("Notebook is complete but Kaggle output ZIP is unavailable")


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--state", type=Path, default=ROOT / "work/kaggle-job-state.json")
    p.add_argument("--output", type=Path, default=ROOT / "results")
    p.add_argument("--poll-seconds", type=int, default=60)
    p.add_argument("--max-minutes", type=int, default=250)
    a = p.parse_args()
    if not 15 <= a.poll_seconds <= 300:
        p.error("poll interval must be 15–300 seconds")
    if not 1 <= a.max_minutes <= 330:
        p.error("max time must be 1–330 minutes")
    collect(a.state, a.output, a.poll_seconds, a.max_minutes)


if __name__ == "__main__":
    main()
