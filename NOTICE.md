# Attribution and distribution

This source package is an original GitHub Actions orchestration/frontend overlay.
The C++ separation implementation and GGML library are *not copied into this archive*;
they are fetched from exact, pinned, upstream commits when the build runs.

* `chenmozhijin/BSRoformer.cpp` (MIT, copyright 2026 沉默の金)
  - https://github.com/chenmozhijin/BSRoformer.cpp
  - pinned commit: `a7b9625f0f4146cacf3c46080d1139833cd4d4c2`
  - source files patched at build-time: `src/model.cpp`, `scripts/convert_to_gguf.py`
* `ggml-org/ggml` (MIT)
  - https://github.com/ggml-org/ggml
  - pinned commit: `bb877c0c51f38c52ee2d5e41d58e3d0c20f3fed4`
* `LoggeL/turbo-roformer` (MIT): optimization research reference. No C++ kernels
  or other source files copied here.
  - https://github.com/LoggeL/turbo-roformer
  - reviewed commit: `eca9115a38325cd852401a7e5c67407fe4d1c066`
* `openmirlab/bs-roformer-infer`: source for model URLs, hash manifests and
  model-specific reference settings. No source code copied here.
  - https://github.com/openmirlab/bs-roformer-infer
* `SUC-DriverOld/MSST-WebUI` (GPL-3.0): consulted for model architecture and
  original inference behavior; no source code copied into this overlay.
  - https://github.com/SUC-DriverOld/MSST-WebUI

The original `.ckpt` models and their derivative GGUF files are not distributed
in this archive or in Releases. Model copyright, licenses, and redistribution
rules remain those of the respective model authors. Each conversion is a
user-initiated step or a temporary cached derivative in GitHub Actions.

This project (iqonli/msst-gha) is not affiliated with the upstream authors, GitHub, or OpenAI.
