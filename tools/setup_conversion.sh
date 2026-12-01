#!/usr/bin/env bash
set -euo pipefail
# Build-time / model-conversion dependency set. Not installed for cached GGUF.
python -m pip install --disable-pip-version-check 'torch==2.5.1' --index-url https://download.pytorch.org/whl/cpu
python -m pip install --disable-pip-version-check 'numpy==1.26.4' 'PyYAML==6.0.2' 'gguf==0.16.3'
