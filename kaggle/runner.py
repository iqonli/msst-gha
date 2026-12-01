#!/usr/bin/env python3
"""Kaggle T4 GPU worker for native MSST BS-Roformer CKPT+YAML separation.

Uploaded as a private per-run Kaggle Script. Neither the original audio URLs
nor any GitHub/Kaggle API token are embedded in this source.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

JOB = None  # replaced at submission

RUNTIME = Path("/kaggle/working")
RESULTS = RUNTIME / "results"
MP3_RATES = (8000, 11025, 12000, 16000, 22050, 24000, 32000, 44100, 48000)


def run(args: list[str]) -> None:
    subprocess.run(args, check=True)


def ffprobe(path: Path) -> dict:
    data = json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-select_streams", "a:0",
        "-show_entries", "stream=codec_name,sample_rate,bits_per_raw_sample,bits_per_sample,channels",
        "-of", "json", str(path)], text=True))
    if not data.get("streams"):
        raise RuntimeError(f"No audio stream: {path.name}")
    stream = data["streams"][0]
    return {"sample_rate": int(stream["sample_rate"]),
            "channels": int(stream.get("channels", 2)),
            "codec": stream.get("codec_name", ""),
            "bits": int(stream.get("bits_per_raw_sample") or
                        stream.get("bits_per_sample") or 0)}


def encode(raw: Path, output: Path, source: dict, model_rate: int) -> dict:
    cap = min(source["sample_rate"], model_rate)
    fmt = JOB["final_format"]
    if fmt == "mp3":
        valid = [x for x in MP3_RATES if x <= cap]
        if not valid:
            raise RuntimeError(f"No MP3 rate at or below {cap} Hz")
        rate = max(valid)
    else:
        rate = cap
    cmd = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error",
           "-y", "-i", str(raw), "-map", "0:a:0", "-vn",
           "-ar", str(rate), "-ac", str(min(2, source["channels"]))]
    if fmt == "flac":
        source_bits = source["bits"]
        codec = source["codec"]
        bits = 16 if (source_bits == 16 or codec in ("pcm_s16le", "pcm_s16be")) else 24
        cmd += ["-c:a", "flac", "-compression_level", "12"]
        if bits == 16:
            cmd += ["-sample_fmt", "s16"]
        else:
            cmd += ["-sample_fmt", "s32", "-bits_per_raw_sample", "24"]
    else:
        kbps = JOB["mp3_kbps"]
        if rate < 32000 and kbps > 160:
            raise RuntimeError(f"MP3 CBR {kbps} kbps incompatible with {rate} Hz")
        bits = None
        cmd += ["-c:a", "libmp3lame", "-b:a", f"{kbps}k", "-compression_level", "0"]
    output.parent.mkdir(parents=True, exist_ok=True)
    run(cmd + [str(output)])
    result = {"name": output.name, "bytes": output.stat().st_size,
              "sample_rate": rate, "format": fmt}
    if bits:
        result["bits_per_sample"] = bits
    if fmt == "mp3":
        result["cbr_kbps"] = JOB["mp3_kbps"]
    return result


def fetch_verified(url: str, dest: Path, sha256: str) -> None:
    h = hashlib.sha256()
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.is_file():
        with dest.open("rb") as fp:
            for block in iter(lambda: fp.read(1024 * 1024), b""):
                h.update(block)
        if h.hexdigest() == sha256:
            return
        dest.unlink()
    req = urllib.request.Request(url, headers={"User-Agent": "msst-gha-gpu/1"})
    h = hashlib.sha256()
    tmp = dest.with_suffix(dest.suffix + ".partial")
    try:
        with urllib.request.urlopen(req, timeout=100) as incoming, tmp.open("wb") as out:
            for block in iter(lambda: incoming.read(1024 * 1024), b""):
                h.update(block)
                out.write(block)
        if h.hexdigest() != sha256:
            raise RuntimeError(f"SHA-256 mismatch: {dest.name}")
        tmp.replace(dest)
    finally:
        if tmp.is_file():
            tmp.unlink()


def load_model_files() -> tuple[Path, Path]:
    rec = JOB["model"]
    model_dir = RUNTIME / "model"
    source = []
    for key in ("checkpoint", "config"):
        spec = rec[key]
        if not spec["url"].startswith("https://github.com/iqonli/MSSTmodelBackup/releases/download/"):
            raise RuntimeError("Unapproved model download source")
        path = model_dir / spec["name"]
        print(f"Model file: {path.name} (SHA-256 verified)", flush=True)
        fetch_verified(spec["url"], path, spec["sha256"])
        source.append(path)
    return source[0], source[1]


def prepare_config(original: Path) -> Path:
    import yaml
    info = yaml.safe_load(original.read_text(encoding="utf-8"))
    if JOB["overlap"] != "auto":
        if not isinstance(info.get("inference"), dict):
            raise RuntimeError("YAML has no inference section")
        info["inference"]["num_overlap"] = int(JOB["overlap"])
    if JOB["chunk_seconds"] != "auto":
        samples = int(JOB["chunk_seconds"]) * 44100
        audio_cfg = info.get("audio")
        if not isinstance(audio_cfg, dict) or "chunk_size" not in audio_cfg:
            raise RuntimeError("Cannot override chunk_size in this YAML")
        audio_cfg["chunk_size"] = samples
    dest = RUNTIME / "model" / "effective-config.yaml"
    dest.write_text(yaml.safe_dump(info, sort_keys=False), encoding="utf-8")
    return dest


def find_target(stems: dict, expected_role: str):
    if not stems:
        raise RuntimeError("Model returned no stems")
    keys = list(stems)
    exact = [k for k in keys if k.lower() == expected_role]
    if len(exact) == 1:
        return exact[0], stems[exact[0]]
    # Single-stem checkpoints normally return exactly one tensor.
    if len(keys) == 1:
        return keys[0], stems[keys[0]]
    raise RuntimeError(f"Ambiguous stems {keys}; expected role {expected_role}")


def inference_worker(gpu_index: int, records: list[dict], ckpt: Path, config: Path) -> int:
    import numpy as np
    import soundfile as sf
    import torch
    from msst import Separator
    model_type = "bs_roformer"
    if not torch.cuda.is_available() or torch.cuda.device_count() <= gpu_index:
        raise RuntimeError(f"CUDA GPU {gpu_index} unavailable")
    print(f"Worker GPU {gpu_index}: {torch.cuda.get_device_name(gpu_index)}", flush=True)
    base = Path("/kaggle/input") / JOB["dataset_slug"]
    model_time = time.monotonic()
    with Separator(model_type=model_type, config_path=str(config),
                   checkpoint_path=str(ckpt), device_ids=gpu_index) as separator:
        rate = int(separator.sample_rate)
        print(f"Loaded MSST {model_type} on GPU {gpu_index} "
              f"in {time.monotonic()-model_time:.2f}s; rate={rate}", flush=True)
        for row in records:
            ix = int(row["index"])
            original = row["original_name"]
            source = base / row["file"]
            folder = RESULTS / f"{ix:03d}_{ix:04d}"
            folder.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(prefix=f"msst-{ix:04d}-") as tmpdir:
                temporary = Path(tmpdir)
                decoded = temporary / "input-f32.wav"
                source_info = ffprobe(source)
                run(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error",
                     "-y", "-i", str(source), "-map", "0:a:0", "-vn",
                     "-ac", "2", "-ar", str(rate), "-c:a", "pcm_f32le",
                     str(decoded)])
                started = time.monotonic()
                print(f":: MSST [{ix}/{len(records)}] {original} (GPU {gpu_index})", flush=True)
                stems = separator.separate_file(str(decoded))
                label, target = find_target(stems, JOB["model"]["target_label"])
                mixture, native_rate = sf.read(str(decoded), dtype="float32", always_2d=True)
                if native_rate != rate:
                    raise RuntimeError("Model input rate changed unexpectedly")
                predicted = np.asarray(target, dtype=np.float32)
                if predicted.ndim != 2:
                    raise RuntimeError(f"Unexpected stem shape: {predicted.shape}")
                if predicted.shape[0] == 2:
                    predicted = predicted.T
                elif predicted.shape[1] != 2:
                    raise RuntimeError(f"Unexpected channel layout: {predicted.shape}")
                if len(predicted) < len(mixture):
                    predicted = np.pad(predicted, ((0, len(mixture) - len(predicted)), (0, 0)))
                elif len(predicted) > len(mixture):
                    predicted = predicted[:len(mixture)]
                if not np.isfinite(predicted).all():
                    raise RuntimeError("Non-finite model output")
                residual = mixture - predicted
                outputs = []
                for stem_name, signal in (("target", predicted), ("residual", residual)):
                    if JOB["output_stems"] not in ("both", stem_name):
                        continue
                    raw = temporary / (stem_name + "-f32.wav")
                    sf.write(raw, signal, rate, subtype="FLOAT")
                    dest = folder / (stem_name + "." + JOB["final_format"])
                    encoded = encode(raw, dest, source_info, rate)
                    encoded["stem"] = stem_name
                    outputs.append(encoded)
                info = {"index": ix, "source_name": original, "gpu": gpu_index,
                        "selected_stem": label, "model": JOB["model_id"],
                        "native_model_sample_rate": rate,
                        "source_sample_rate": source_info["sample_rate"],
                        "elapsed_seconds": round(time.monotonic() - started, 2),
                        "outputs": outputs}
                (folder / "report.json").write_text(
                    json.dumps(info, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                print(f"Completed [{ix}] in {info['elapsed_seconds']}s: {len(outputs)} audio files",
                      flush=True)
    return 0


def archive_results() -> None:
    manifest = {"gpu": True, "model": JOB["model_id"],
                "run_id": JOB["run_id"], "format": JOB["final_format"],
                "output_stems": JOB["output_stems"],
                "items": []}
    for report in sorted(RESULTS.rglob("report.json")):
        manifest["items"].append(json.loads(report.read_text(encoding="utf-8")))
    (RESULTS / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if not manifest["items"]:
        raise RuntimeError("No audio reports produced")
    bundle = RUNTIME / "msst-output-bundle.zip"
    with zipfile.ZipFile(bundle, "w", compression=zipfile.ZIP_STORED,
                         allowZip64=True) as archive:
        for file in RESULTS.rglob("*"):
            if file.is_file():
                archive.write(file, "results/" + str(file.relative_to(RESULTS)))
    print(f"Output archive: {bundle.stat().st_size} bytes, "
          f"{len(manifest['items'])} processed audio(s)", flush=True)


def main() -> None:
    if JOB is None:
        raise RuntimeError("This is a template; submit it with kaggle/submit.py")
    if len(sys.argv) == 4 and sys.argv[1] == "--worker":
        gpu = int(sys.argv[2])
        rows = json.loads(Path(sys.argv[3]).read_text(encoding="utf-8"))
        ckpt = RUNTIME / "model" / JOB["model"]["checkpoint"]["name"]
        config = RUNTIME / "model" / "effective-config.yaml"
        inference_worker(gpu, rows, ckpt, config)
        return
    import torch
    if not torch.cuda.is_available():
        raise RuntimeError("Kaggle GPU unavailable; enable T4x2 and retry")
    requested = JOB["batch_files"]
    if torch.cuda.device_count() < requested:
        raise RuntimeError(f"Requested {requested} parallel GPUs but only "
                           f"{torch.cuda.device_count()} available")
    print("NVIDIA GPUs:", [torch.cuda.get_device_name(i)
                           for i in range(torch.cuda.device_count())], flush=True)
    print("Installing upstream MSST BS-Roformer runtime...", flush=True)
    # Respect Kaggle's preinstalled CUDA-compatible Torch instead of replacing it.
    run([sys.executable, "-m", "pip", "install", "-q",
         "--disable-pip-version-check", "msst[bs_roformer]"])
    ckpt, config_file = load_model_files()
    prepare_config(config_file)
    playlist = json.loads((Path("/kaggle/input") / JOB["dataset_slug"] /
                           "playlist.json").read_text(encoding="utf-8"))
    if not playlist:
        raise RuntimeError("No input files mounted in Kaggle Dataset")
    RESULTS.mkdir(parents=True, exist_ok=True)
    if requested == 1:
        inference_worker(0, playlist, ckpt, RUNTIME / "model/effective-config.yaml")
    else:
        workers = []
        for gpu in range(requested):
            subset = [row for i, row in enumerate(playlist) if i % requested == gpu]
            if not subset:
                continue
            task_file = RUNTIME / f"worker-{gpu}.json"
            task_file.write_text(json.dumps(subset), encoding="utf-8")
            workers.append(subprocess.Popen(
                [sys.executable, str(Path(__file__).resolve()),
                 "--worker", str(gpu), str(task_file)]))
        codes = [worker.wait() for worker in workers]
        if any(code != 0 for code in codes):
            raise RuntimeError(f"Parallel MSST workers failed: {codes}")
    archive_results()


if __name__ == "__main__":
    main()
