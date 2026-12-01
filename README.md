# msst-gha

仅在 **GitHub Actions Ubuntu x64 CPU Runner** 上使用的 BS-Roformer 音频分离方案。推理核心为 **C++17 + GGML**；Python/PyTorch 只在首次转换 CKPT → FP32 GGUF 时临时安装。后续使用 Actions 缓存的 GGUF，不需要再次安装 PyTorch。

**验证状态（2026-12-01）：已在 GitHub Actions `ubuntu-24.04` 上完成 C++/GGML 真实构建，四个模型全部通过 SHA-256 下载、FP32 GGUF 转换、5 秒音频推理、双音轨 WAV 完整性验证。`separate.yml` 也通过了独立的 3 秒音频、缓存复用、FLAC 编码与 Artifact 上传端到端测试。** 这尚不等于与 PyTorch 参考实现数值一致，也不能据此承诺完整歌曲耗时。

## 支持模型

| 输入 ID | CKPT 原名 | 用途 | 原始体积 |
|---|---|---|---:|
| `resurrection` | `BS-Roformer-Resurrection-Inst.ckpt` | 伴奏（Resurrection） | 204 MB |
| `anvuew` | `karaoke_bs_roformer_anvuew.ckpt` | Karaoke 目标音轨 | 204 MB |
| `frazer` | `bs_roformer_karaoke_frazer_becruily.ckpt` | Karaoke 目标音轨 | 204 MB |
| `leap-xe` | `bs_leap_xe_voc.ckpt` | 人声 | 268 MB |

所有文件源 URL、原始配置 URL、SHA-256 和大小记录在 `models.json`。不会自动下载其他模型。

## GitHub Actions 实际测试结果（2026-12-01）

四模型矩阵测试：[运行 #46559744325](https://github.com/iqonli/msst-gha/actions/runs/46559744325)；独立的一键分离端到端测试：[运行 #46560349897](https://github.com/iqonli/msst-gha/actions/runs/46560349897)。

| 模型 | 5 秒短音频推理耗时 | 推理分块 | 峰值 RSS |
|---|---:|---:|---:|
| `resurrection` | 124.92 s | 749259 | 约 1.37 GiB |
| `anvuew` | 141.35 s | 640000 | 约 1.13 GiB |
| `frazer` | 120.67 s | 882000 | 约 1.39 GiB |
| `leap-xe` | 199.61 s | 881559 | 约 1.91 GiB |

短音频需要补齐到模型推理上下文，因此不能用上述 5 秒耗时直接按比例推算完整歌曲。全部测试均只检查了网络能够执行及 I/O 完整性，未与原始 PyTorch 实现做逐层/波形数值一致性校验。

## 最直接的使用方法

1. 建立一个 GitHub 仓库（建议公开仓库，以获取标准 4-vCPU / 16-GB Runner），把压缩包内容上传到仓库根目录，确保 `.github/workflows` 也在根目录。
2. 打开 **Actions → Build CPU engine → Run workflow**。这是不下载模型的编译烟雾测试，已在上述 GitHub Actions 测试中通过。
3. 打开 **Actions → Convert and test four BS-Roformer models → Run workflow**。四个独立 Job 将分别下载、验证、转换并使用真实模型处理 5 秒测试音频。四个 Job 已在上述运行中全部成功；以后修改底层模型代码时建议重新运行。
4. 打开 **Actions → Separate audio (CPU) → Run workflow**，填写直链 `audio_url`、模型、格式等参数，运行成功后下载 `separated-*` Artifact。模型若已缓存，跳过 PyTorch 安装和转换；否则自动进行首次转换。

结果中的 `target` 为网络预测音轨，`residual` 为原始混音减去 `target`。这样即使 Karaoke 模型的目标定义与通常的 vocals/instrumental 含义不同，也不会错误命名。实际含义以对应模型 YAML 的 `training.target_instrument` 为准。

`results/report.json`：模型、分块参数、推理耗时、RTF、最大驻留内存（Linux）；`results/integrity.json`：声道、时长及 `target + residual ≈ mixture` 的检查结果；`results/system.txt`：Runner CPU、FFmpeg 等信息。

Artifacts 默认保存 3 天。**模型权重没有被发布到 Releases**，Actions 缓存不是永久存储；缓存丢失后会重新转换。

## 工作流

| 文件 | 用途 |
|---|---|
| `build.yml` | 固定版本 BSRoformer.cpp + GGML 构建、C++ CLI 基础测试 |
| `models.yml` | 四模型并行下载、转换、GGUF 校验、真实推理、完整性检测 |
| `separate.yml` | 一键音频直链下载、转换（仅缓存未命中时）、推理、Artifact |
| `benchmark.yml` | 同模型、同音频比较 Linux glibc 内存分配器调优前后耗时 |

**首次模型转换使用较大的 Python 构建时依赖**（CPU PyTorch、NumPy、PyYAML、GGUF），但这些不参与 C++ 推理的运行。FFmpeg 用于解码 MP3/FLAC 和编码 WAV/FLAC。转换缓存及原始 CKPT 会额外占用 Runner 磁盘空间，转换完成后会清理原 CKPT。来源访问失败或模型不兼容时明确失败，不生成假的成功结果。

## 软件结构

- `src/main.cpp`：负责命令行参数、单目标推理、残差音轨、浮点 WAV 及性能报告。
- `tools/models.py`：四个已知模型的 SHA-256 验证、GGUF 转换和缓存完整性验证。缓存验证不依赖 PyTorch。
- `tools/bootstrap.sh`：从 GitHub 拉取两个固定 Git 提交。上游原始源码不被重复打包，而是在 Actions 构建时下载。
- `tools/patch_vendor.py`：为固定上游版本应用最小修改：CPU 线程数、PyTorch 安全权重加载、精简转换依赖和拒绝不支持的线性 Attention。
- `tools/verify_audio.py`：检查两个输出与混音的采样率、长度、无穷值和残差重建误差。
- `tools/bench_report.py`：比较内存分配器调优前后的耗时。该实验仅是 turbo-roformer 的一项可移植优化，不等价于其 AVX-512 BF16 专用内核。

## 为什么不直接集成 turbo-roformer 的 C++ 内核

它的内核使用 PyTorch/ATen Tensor、ATen 线程池和自定义 AVX-512 BF16 算子。直接复制到 GGML 后端会引入 PyTorch C++ 运行库，违背最小依赖目标，而且 GitHub 标准 Runner 不保证 AVX-512 BF16 支持。本版已提供 Linux glibc 大块内存分配优化与原生 GGML CPU 实现，后续要添加独立 AVX2/AVX512 BF16 算子必须先完成模型数值对比。

## 从源码本地调用（仅供调试）

如有网络和 Linux x64 环境，可运行：

```bash
bash tools/setup_build.sh
bash tools/setup_conversion.sh  # 仅首次转换时需要
python3 tools/models.py convert --model resurrection --output models/resurrection.gguf
ffmpeg -i song.flac -ac 2 -ar 44100 -c:a pcm_f32le work/input.wav
BSR_FORCE_CPU=1 MSST_THREADS=4 ./build/msst-cpu \
  --model models/resurrection.gguf --input work/input.wav \
  --output-dir work/raw --model-id resurrection --target-label instrumental \
  --report-json work/raw/report.json
```

如果 `work/` 尚未创建，请先 `mkdir -p work`。此项目未做 Windows、macOS、GPU 或 GUI 兼容，也不保证无 AVX2 的老旧 x64 CPU 可用。

## 质量门槛与限制

- 模型必须通过原始 SHA-256 和 GGUF 缓存文件校验。
- C++ 推理必须用真实权重输出两个可播放音轨，输出长度正确且没有 NaN/Inf。
- `target + residual` 的一致性检查只能说明文件处理链路完整，**不能证明 GGML 的分离结果等价于原始 PyTorch**。
- 本包没有完成 PyTorch 与 GGML 层级激活、波形 SNR 或听感对比；只有后续执行真实参考测试后，才能声称质量一致。
- `models.yml` 先采用 5 秒音频。整首歌曲耗时和内存由 `separate.yml` 的实际运行记录，不预先虚报。
- GGML 的 OpenMP、模型权重 shape、FFmpeg 编码兼容仍需要真实 Runner 验证。
- 如果某个模型需要 GGML 不支持的架构或算子，应拒绝运行并报告，不得绕过权重检查。

许可证、上游固定提交及模型再分发事项见 `NOTICE.md`。此仓库自身采用 MIT，不包含任何预训练权重。

## Repository and Termux publishing

Project destination: **[iqonli/msst-gha](https://github.com/iqonli/msst-gha)**. A complete new-repository upload walkthrough and exact Actions trigger commands are provided in [`TERMUX.md`](TERMUX.md). The included `tools/publish_termux.sh` verifies the GitHub account, creates the public repository, pushes `main`, and refuses to overwrite an existing repository.

### Configuration self-check

`.github/workflows/self-check.yml` is a small, model-free, build-free workflow triggered on push, pull requests and `workflow_dispatch`. It validates the four-model manifest, five workflow configurations, pinned upstream SHAs, Python source and shell syntax. The separate C++ smoke test (`build.yml`) and real model check (`models.yml`) ran successfully on GitHub Actions on 2026-12-01.
