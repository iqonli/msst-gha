#!/usr/bin/env python3
"""Create a private Kaggle Dataset and submit one unique GPU script per GH run."""
from __future__ import annotations
import argparse
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

from prepare import ROOT, prepare_payload


def run_checked(args: list[str]) -> str:
    # Never include credentials or signed input URLs in printed arguments.
    cmd = subprocess.run(args, text=True, stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, check=False)
    output = cmd.stdout or ""
    if cmd.returncode or re.search(r"(?:^|\n)\s*(?:error|kernel push error|dataset creation error)\b",
                                    output, re.IGNORECASE):
        raise RuntimeError(f"Kaggle command failed: {' '.join(args[:3])}: {output[-1800:]}")
    print(output[-900:], flush=True)
    return output


def wait_dataset(ref: str, seconds: int = 180) -> None:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        text = run_checked(["kaggle", "datasets", "status", ref]).lower()
        if any(w in text for w in ("ready", "complete", "success")):
            return
        if any(w in text for w in ("error", "failed", "invalid")):
            raise RuntimeError(f"Kaggle dataset failed to become ready: {ref}")
        print("Dataset processing; rechecking...", flush=True)
        time.sleep(12)
    raise TimeoutError(f"Timed out waiting for private Kaggle Dataset: {ref}")


def make_job_config(catalog: dict, model_id: str, args: argparse.Namespace,
                    dataset_info: dict) -> dict:
    if model_id not in catalog:
        raise ValueError("Unrecognized model")
    if args.overlap not in ("auto", "2", "4", "6", "8"):
        raise ValueError("Invalid overlap")
    if args.chunk_seconds not in ("auto", "10", "15", "20"):
        raise ValueError("Invalid chunk size")
    if args.batch_files not in (1, 2):
        raise ValueError("Invalid batch-files")
    if args.output_stems not in ("target", "residual", "both"):
        raise ValueError("Invalid output stems")
    if args.final_format not in ("flac", "mp3"):
        raise ValueError("Invalid format")
    if args.mp3_kbps not in (128, 192, 256, 320):
        raise ValueError("Invalid bitrate")
    return {"run_id": str(args.run_id), "dataset_slug": dataset_info["slug"],
            "dataset_id": dataset_info["dataset_id"], "model_id": model_id,
            "model": catalog[model_id], "overlap": args.overlap,
            "chunk_seconds": args.chunk_seconds, "batch_files": args.batch_files,
            "output_stems": args.output_stems, "final_format": args.final_format,
            "mp3_kbps": args.mp3_kbps}


def compose_kernel(template: Path, out: Path, config: dict, username: str) -> str:
    source = template.read_text(encoding="utf-8")
    needle = "JOB = None  # replaced at submission"
    if source.count(needle) != 1:
        raise RuntimeError("Unexpected GPU runner template")
    serial = json.dumps(config, ensure_ascii=False, separators=(",", ":"))
    source = source.replace(needle, "JOB = json.loads(" + repr(serial) + ")")
    out.mkdir(parents=True, exist_ok=True)
    (out / "runner.py").write_text(source, encoding="utf-8")
    slug = f"msst-gha-gpu-{config['run_id']}"
    meta = {"id": f"{username}/{slug}", "title": slug,
            "code_file": "runner.py", "language": "python",
            "kernel_type": "script", "is_private": True,
            "enable_gpu": True, "enable_internet": True,
            "machine_shape": "NvidiaTeslaT4",
            "dataset_sources": [config["dataset_id"]],
            "competition_sources": [], "kernel_sources": []}
    (out / "kernel-metadata.json").write_text(
        json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    return meta["id"]


def submit(a: argparse.Namespace) -> dict:
    if not os.environ.get("KAGGLE_API_TOKEN"):
        raise RuntimeError("Missing GitHub Secret KAGGLE_API_TOKEN")
    username = a.username.strip()
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", username):
        raise ValueError("Invalid Kaggle username")
    catalog = json.loads((ROOT / "models.json").read_text(encoding="utf-8"))
    # All static checks precede network uploads.
    if a.model_id not in catalog:
        raise ValueError("Unknown model")
    payload_path = a.work_dir / "kaggle-dataset"
    data = prepare_payload(a.playlist, payload_path, username, str(a.run_id))
    cfg = make_job_config(catalog, a.model_id, a, data)
    kernel_path = a.work_dir / "kaggle-kernel"
    kernel_id = compose_kernel(ROOT / "kaggle/runner.py", kernel_path, cfg, username)
    print(f"Creating private Dataset {data['dataset_id']}...", flush=True)
    run_checked(["kaggle", "datasets", "create", "-p", str(payload_path), "-t"])
    wait_dataset(data["dataset_id"])
    print(f"Starting private GPU job {kernel_id}...", flush=True)
    run_checked(["kaggle", "kernels", "push", "-p", str(kernel_path),
                 "--accelerator", "NvidiaTeslaT4"])
    state = {"run_id": str(a.run_id), "kernel_id": kernel_id,
             "dataset_id": data["dataset_id"], "model_id": a.model_id,
             "save_artifact": bool(a.save_artifact), "save_release": bool(a.save_release)}
    state_path = a.work_dir / "kaggle-job-state.json"
    state_path.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
    if "GITHUB_OUTPUT" in os.environ:
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
            f.write(f"kernel_id={kernel_id}\n")
    if "GITHUB_STEP_SUMMARY" in os.environ:
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(f"\n### Kaggle GPU task submitted\n\n"
                    f"- [Private GPU job](https://www.kaggle.com/code/{kernel_id})\n"
                    f"- Private input Dataset: {data['dataset_id']}\n"
                    f"- Model: {a.model_id}; {data['count']} tracks\n\n"
                    "The source audio is stored privately on Kaggle until you delete the Dataset.\n")
    return state


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--playlist", type=Path, default=ROOT / "work/playlist.json")
    p.add_argument("--work-dir", type=Path, default=ROOT / "work")
    p.add_argument("--username", default=os.environ.get("KAGGLE_USERNAME") or "iqonli")
    p.add_argument("--run-id", default=os.environ.get("GITHUB_RUN_ID", ""))
    p.add_argument("--model-id", required=True)
    p.add_argument("--overlap", default="4")
    p.add_argument("--chunk-seconds", default="auto")
    p.add_argument("--batch-files", type=int, default=1)
    p.add_argument("--output-stems", default="both")
    p.add_argument("--final-format", default="flac")
    p.add_argument("--mp3-kbps", type=int, default=320)
    p.add_argument("--save-artifact", action="store_true")
    p.add_argument("--save-release", action="store_true")
    args = p.parse_args()
    if not args.save_artifact and not args.save_release:
        p.error("At least one output destination is required")
    submit(args)


if __name__ == "__main__":
    main()
