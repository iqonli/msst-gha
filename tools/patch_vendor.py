#!/usr/bin/env python3
"""Apply small, deterministic build-time changes to PINNED upstream sources.

No custom C++ kernels are copied from turbo-roformer: its current AVX512 BF16
kernels use PyTorch/ATen, so they cannot link directly into GGML.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONVERTER = ROOT / 'vendor/bsroformer/scripts/convert_to_gguf.py'
MODEL = ROOT / 'vendor/bsroformer/src/model.cpp'


def replace_once(source: str, before: str, after: str, label: str) -> str:
    if after in source:
        return source
    n = source.count(before)
    if n != 1:
        raise RuntimeError(f'{label}: expected exactly one occurrence of {before!r}, got {n}')
    return source.replace(before, after)


def patch_converter() -> None:
    src = CONVERTER.read_text(encoding='utf-8')
    # The source was authored before torch.load(weights_only=True) became default.
    src = replace_once(
        src, 'torch.load(ckpt_path, map_location="cpu")',
        'torch.load(ckpt_path, map_location="cpu", weights_only=True)',
        'safe PyTorch weight loading',
    )
    # Both are only needed by the Mel-Band branch, which this fork never calls.
    src = src.replace('import librosa\n', '')
    src = src.replace('from einops import repeat, reduce, rearrange\n', '')
    CONVERTER.write_text(src, encoding='utf-8')


def patch_cpu_threads() -> None:
    src = MODEL.read_text(encoding='utf-8')
    src = replace_once(src, '#include <ggml-backend.h>',
                       '#include <ggml-backend.h>\n#include <ggml-cpu.h>',
                       'ggml-cpu header')
    sentinel = '    std::cout << "Using backend: " << ggml_backend_name(backend_) << std::endl;'
    addition = '''    // GitHub Actions supplies MSST_THREADS (usually four physical vCPUs).
    // This extension is CPU-only; the upstream GPU build is not used here.
    if (const char* env_threads = std::getenv("MSST_THREADS")) {
        char* end = nullptr;
        const long n = std::strtol(env_threads, &end, 10);
        if (end != env_threads && *end == '\\0' && n >= 1 && n <= 256) {
            ggml_backend_cpu_set_n_threads(backend_, static_cast<int>(n));
        } else {
            std::cerr << "Invalid MSST_THREADS value: " << env_threads << std::endl;
            throw std::runtime_error("MSST_THREADS must be between 1 and 256");
        }
    }
'''
    src = replace_once(src, sentinel, addition + sentinel, 'CPU thread control')
    # Unsupported architectures must fail instead of producing corrupt audio.
    warning = 'std::cerr << "\\n[WARNING] Model uses Linear Attention (depth=" << lin_depth '
    if warning in src:
        begin = src.index('        if (lin_depth > 0) {', src.index('"linear_transformer_depth"'))
        end = src.index('\n        }', begin) + len('\n        }')
        src = src[:begin] + '''        if (lin_depth > 0) {
            throw std::runtime_error("linear_transformer_depth > 0 is not implemented in GGML backend");
        }''' + src[end:]
    else:
        raise RuntimeError('Upstream linear-attention safeguard pattern changed')
    MODEL.write_text(src, encoding='utf-8')


if __name__ == '__main__':
    patch_converter()
    patch_cpu_threads()
    print('Pinned upstream patched: weights_only, reduced conversion dependencies, CPU threads, unsupported model rejection.')
