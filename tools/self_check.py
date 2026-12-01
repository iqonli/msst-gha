#!/usr/bin/env python3
"""Check repository layout and GitHub Actions configuration without model downloads.

Requires PyYAML (installed by self-check.yml only). Real C++ compilation and
model inference are deliberately separate Actions jobs.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
MODEL_IDS = {"resurrection", "anvuew", "frazer", "leap-xe"}
WORKFLOWS = {"self-check", "build", "models", "separate", "benchmark",
             "separate-kaggle", "kaggle-preflight", "kaggle-collect"}
ALLOWED_URL_PREFIX = "https://github.com/iqonli/MSSTmodelBackup/releases/download/models-2026-11-10/"
HEX_SHA = re.compile(r"^[0-9a-f]{64}$")


def check(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def load_yaml(path: Path) -> dict:
    # BaseLoader uses strings for keys: YAML 1.1 interprets bare `on` as True
    # with SafeLoader, whereas GitHub Actions treats it as the event key.
    data = yaml.load(path.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)
    check(isinstance(data, dict), f"{path}: YAML must be a mapping")
    return data


def check_workflows() -> None:
    current = {p.stem for p in (ROOT / ".github/workflows").glob("*.yml")}
    check(current == WORKFLOWS, f"Unexpected workflows: {current ^ WORKFLOWS}")
    for name in sorted(WORKFLOWS):
        path = ROOT / ".github/workflows" / f"{name}.yml"
        data = load_yaml(path)
        check(bool(data.get("jobs")), f"{name}: no jobs")
        check(bool(data.get("on")), f"{name}: no event trigger")
        check(data.get("permissions", {}).get("contents") == ("write" if name in {"separate", "build", "separate-kaggle", "kaggle-collect"} else "read"),
              f"{name}: unexpected contents permissions")
        for jobid, job in data["jobs"].items():
            check(job.get("runs-on") == "ubuntu-24.04", f"{name}/{jobid}: unexpected runner")
        if name != "build":
            check("workflow_dispatch" in data["on"], f"{name}: missing manual trigger")
    select = load_yaml(ROOT / ".github/workflows/separate.yml")
    inputs = select["on"]["workflow_dispatch"]["inputs"]
    check(inputs["audio_url"].get("required") != "true", "separate: issue.txt mode must be allowed")
    check(inputs["final_format"].get("default") == "flac", "separate: FLAC must be the default")
    check(set(inputs["final_format"]["options"]) == {"flac", "mp3"}, "separate: missing final format options")
    check(len(inputs) <= 10, "separate: GitHub Actions accepts at most 10 inputs")
    expected_labels = [item["menu_label"] for item in json.loads((ROOT / "models.json").read_text(encoding="utf-8")).values()]
    check(inputs["model"]["options"] == expected_labels, "separate: model order/names mismatch")
    check(inputs["model"]["default"] == expected_labels[-1], "separate: default model mismatch")

    kaggle = load_yaml(ROOT / ".github/workflows/separate-kaggle.yml")
    gpu_inputs = kaggle["on"]["workflow_dispatch"]["inputs"]
    check(len(gpu_inputs) == 10, "kaggle: must fit GitHub's ten-input form")
    check(gpu_inputs["model"]["options"] == expected_labels, "kaggle: model choices mismatch")
    check(gpu_inputs["final_format"]["default"] == "flac", "kaggle: default must be FLAC")
    check(gpu_inputs["save_artifact"]["default"] == "true", "kaggle: default Artifact")
    recover = load_yaml(ROOT / ".github/workflows/kaggle-collect.yml")
    check("source_run_id" in recover["on"]["workflow_dispatch"]["inputs"],
          "kaggle recover: missing source GitHub Run ID")

    model_jobs = load_yaml(ROOT / ".github/workflows/models.yml")
    matrix = model_jobs["jobs"]["model-test"]["strategy"]["matrix"]
    check(set(matrix["model"]) == MODEL_IDS, "models: matrix mismatch")
    bench_inputs = load_yaml(ROOT / ".github/workflows/benchmark.yml")
    check(bench_inputs["on"]["workflow_dispatch"]["inputs"]["model"]["options"] == expected_labels,
          "benchmark: model order/names mismatch")
    print("Workflow validation OK: " + ", ".join(sorted(WORKFLOWS)))


def check_models() -> None:
    catalog = json.loads((ROOT / "models.json").read_text(encoding="utf-8"))
    check(set(catalog) == MODEL_IDS, "Model ID list is not the exact four-model set")
    for mid, item in sorted(catalog.items()):
        check(item["menu_label"].startswith("[") and item["menu_label"].endswith(item["checkpoint"]["name"]),
              f"{mid}: invalid model menu label")
        check(item["target_label"] in {"vocals", "instrumental", "karaoke"},
              f"{mid}: unexpected output role")
        for kind in ("checkpoint", "config"):
            spec = item[kind]
            check(spec["url"].startswith(ALLOWED_URL_PREFIX), f"{mid}/{kind}: invalid host")
            check(HEX_SHA.fullmatch(spec["sha256"]) is not None, f"{mid}/{kind}: invalid SHA256")
            check(isinstance(spec["size"], int) and spec["size"] > 500, f"{mid}/{kind}: invalid size")
    print("Model manifest validation OK: exactly four fixed, SHA256-pinned models")


def check_sources() -> None:
    boot = (ROOT / "tools/bootstrap.sh").read_text(encoding="utf-8")
    model_manager = (ROOT / "tools/models.py").read_text(encoding="utf-8")
    source = re.search(r'BSR_SHA="([0-9a-f]{40})"', boot)
    ggml = re.search(r'GGML_SHA="([0-9a-f]{40})"', boot)
    check(source is not None and ggml is not None, "Upstream commits must be pinned to 40-digit SHAs")
    check("BSR_SHA = '" + source.group(1) + "'" in model_manager,
          "Converter cache upstream SHA does not match bootstrap")
    check("weights_only=True" in (ROOT / "tools/patch_vendor.py").read_text(encoding="utf-8"),
          "Missing weights-only loading patch")
    for expected in ("src/main.cpp", "CMakeLists.txt", "LICENSE", "NOTICE.md"):
        check((ROOT / expected).is_file(), f"Missing source: {expected}")
    print(f"Pinned sources OK: BSRoformer.cpp={source.group(1)[:10]}, ggml={ggml.group(1)[:10]}")


def main() -> None:
    check_workflows()
    check_models()
    check_sources()
    print("Self-check passed. Note: no model inference or upstream C++ compilation was run.")


if __name__ == "__main__":
    main()
