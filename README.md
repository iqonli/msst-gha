# msst-gha

**许可证：MIT**。详见 [LICENSE](LICENSE)；第三方源码及模型权重分别遵循原作者的许可。

仅在 **GitHub Actions Ubuntu x64 CPU Runner** 上使用的 BS-Roformer 音频分离方案。推理核心为 **C++17 + GGML**；Python/PyTorch 只在首次转换 CKPT → FP32 GGUF 时临时安装。后续使用 Actions 缓存的 GGUF，不需要再次安装 PyTorch。

**验证状态（2026-12-01）：已在 GitHub Actions `ubuntu-24.04` 上完成 C++/GGML 真实构建，四个模型全部通过 SHA-256 下载、FP32 GGUF 转换、5 秒音频推理、双音轨 WAV 完整性验证。`separate.yml` 也通过了独立的 3 秒音频、缓存复用、FLAC 编码与 Artifact 上传端到端测试。** 这尚不等于与 PyTorch 参考实现数值一致，也不能据此承诺完整歌曲耗时。

## 支持模型

| 内部 ID | 表单模型名称 | 用途 | 原始体积 |
|---|---|---|---:|
| `leap-xe` | `[人声]bs_leap_xe_voc.ckpt` | 人声 | 268 MB |
| `anvuew` | `[和声伴奏]karaoke_bs_roformer_anvuew.ckpt` | 和声伴奏 | 204 MB |
| `frazer` | `[和声伴奏备选]bs_roformer_karaoke_frazer_becruily.ckpt` | 和声伴奏备选 | 204 MB |
| `resurrection` | `[无和声伴奏]BS-Roformer-Resurrection-Inst.ckpt` | 无和声伴奏 | 204 MB |

表单名称按 `MSSTmodelBackup` README「常用模型」的用途和相对顺序排列，仅保留四个已验证模型。`tools/model_selector.py` 将显示名称映射为原模型 ID，避免影响 GGUF 缓存。所有文件源 URL、原始配置 URL、SHA-256 和大小记录在 `models.json`。不会自动下载其他模型。

## GitHub Actions 实际测试结果（2026-12-01）

四模型矩阵测试：[运行 #46559744325](https://github.com/iqonli/msst-gha/actions/runs/46559744325)；独立的一键分离端到端测试：[运行 #46560349897](https://github.com/iqonli/msst-gha/actions/runs/46560349897)。

| 模型 | 5 秒短音频推理耗时 | 推理分块 | 峰值 RSS |
|---|---:|---:|---:|
| `resurrection` | 124.92 s | 749259 | 约 1.37 GiB |
| `anvuew` | 141.35 s | 640000 | 约 1.13 GiB |
| `frazer` | 120.67 s | 882000 | 约 1.39 GiB |
| `leap-xe` | 199.61 s | 881559 | 约 1.91 GiB |

短音频需要补齐到模型推理上下文，因此不能用上述 5 秒耗时直接按比例推算完整歌曲。全部测试均只检查了网络能够执行及 I/O 完整性，未与原始 PyTorch 实现做逐层/波形数值一致性校验。

## 使用方法：issue.txt 批量分离

仓库已固定为 [`iqonli/msst-gha`](https://github.com/iqonli/msst-gha)。源模型统一从 [`iqonli/MSSTmodelBackup` 的 `models-2026-11-10` Release](https://github.com/iqonli/MSSTmodelBackup/releases/tag/models-2026-11-10) 获取；8 个 CKPT/YAML 下载链接、大小、SHA-256 集中编辑 [`models.json`](models.json)，不再依赖 Hugging Face。

在仓库根目录 [`issue.txt`](issue.txt) 中每行填写一个 HTTP(S) 直链，可以是直接音频文件，也可以是 7-Zip 能读取的压缩包或分卷文件。可有空行和 `#` 注释；分卷 URL 不必相邻。运行时先用 aria2 下载全部 URL，再使用 7-Zip 检查和解压（不提前处理 `.002`、`.part02.rar`、`.z01` 等后续卷），遍历解压目录中所有可用音频。为安全和 GitHub Runner 磁盘容量考虑，有文件数、单文件体积、解压体积限制；加密归档需要密码，当前版本不支持。

然后打开 [**Actions → Separate audio (CPU) · issue.txt batch → Run workflow**](https://github.com/iqonli/msst-gha/actions/workflows/separate.yml)：

| 表单项 | 推荐默认 | 说明 |
|---|---|---|
| Audio URL | 留空 | 可额外添加一个直链，与 `issue.txt` 合并处理 |
| Model | `[无和声伴奏]BS-Roformer-Resurrection-Inst.ckpt` | 四款模型按备份 README 的相对顺序显示，内部 ID 不变 |
| Overlap | **4** | 音质与 CPU 时间的折中；6/8 更慢，未保证必定更好 |
| Chunk seconds | `auto` | 使用模型的原始推荐分块 |
| Batch files | `1` | 并行音频文件数；**模型内部 batch 仍固定为 1** |
| Output stems | `both` | 最终保留 target/residual/两个；原始推理永远输出两轨 |
| Final format | **`flac`** | 最大压缩等级 12，源整数 16/24 bit 位深尽量匹配；采样率不超过源和模型原始输出 |
| MP3 kbps | `320` | 仅选 MP3 时生效，实际 CBR，可选 128/192/256/320 |
| Save Artifact | 开启 | 成功结果保存到 Actions Artifacts（7 天） |
| Save Release | 关闭 | 开启后在当前仓库创建 `msst-output-<run id>-a<attempt>` Release |

分离引擎始终把输入转成 **44.1 kHz stereo PCM float32**，两条模型输出音轨为未压缩 float WAV。只在输出封装步骤转换成 FLAC/MP3。最终封装采样率为 `min(源采样率, 模型原始输出采样率)`，**不进行向上采样以伪装高采样率**。例如源为 96 kHz、模型原始输出为 48 kHz 时最多封装为 48 kHz；当前四个模型的原始输出为 44.1 kHz，因而 96 kHz 源最终封装为 44.1 kHz。FLAC 不能保留浮点 PCM 原样位深：源为整数 PCM 16/24-bit 时保持位深，其余（含有损音频和 32-bit float）统一使用 24-bit 整数。MP3 仅支持部分采样率，选择不高于该上限的最高兼容采样率；不会为匹配高码率而上采样。对于低采样率与指定 CBR 码率不兼容的组合会明确报错。

分离后产生 `results/001_原文件名/target.flac` 和 `results/001_原文件名/residual.flac` 等文件，同时保存源文件音频参数、完整性检查和计时报告。GitHub Release 不支持目录层级，因此 Release 附件以 `001_原文件名__target.flac` 形式保留逻辑目录名。

**GitHub Actions 运行明细**：下载、模型准备、分离、保存为易辨认的步骤；每个音频各有日志折叠组，推理输出 `MSST [########--------] 40% elapsed ...` 风格进度条。`issue.txt` 和独立音频 URL 可以一起使用。无论最终输出 FLAC 还是 MP3，内存和中间 WAV 都不会进行有损编码。

## 工作流

| 文件 | 用途 |
|---|---|
| `build.yml` | 固定版本 BSRoformer.cpp + GGML 构建、C++ CLI 基础测试 |
| `models.yml` | 四模型并行下载、转换、GGUF 校验、真实推理、完整性检测 |
| `separate.yml` | issue.txt / 额外直链、aria2/7z、批处理、FP32 推理、FLAC/MP3、Artifact/Releases |
| `benchmark.yml` | 同模型、同音频比较 Linux glibc 内存分配器调优前后耗时 |

**首次模型转换使用较大的 Python 构建时依赖**（CPU PyTorch、NumPy、PyYAML、GGUF），但这些不参与 C++ 推理的运行。FFmpeg 用于音频解码，以及最终 FLAC / MP3 CBR 封装。转换缓存及原始 CKPT 会额外占用 Runner 磁盘空间，转换完成后会清理原 CKPT。来源访问失败或模型不兼容时明确失败，不生成假的成功结果。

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

## 预编译 CPU 引擎（免重复编译）

`build.yml` 将固定源码编译成 AVX2 和 AVX-512 两个 Linux x64 版本，首次成功后发布不可覆盖的 [`cpu-engine-v1`](https://github.com/iqonli/msst-gha/releases/tag/cpu-engine-v1)。`separate.yml` 从 Release 下载 SHA-256 校验的引擎压缩包，按 Runner 指令集选择版本。以后改动核心必须更新引擎版本号，不能静默替换既有 Release。AVX-512 对 FP32 实际提速程度需单独基准测试，切换 Overlap=2 会减少 Chunk 数，但不改变分离精度设置之外的参数。

### 预编译引擎的实际验证与性能

- [双版本 Release：cpu-engine-v1](https://github.com/iqonli/msst-gha/releases/tag/cpu-engine-v1) 包含 AVX2、AVX-512 可执行文件和 SHA-256；分离工作流已改为下载此压缩包，而非每次运行 CMake。
- [四模型真实权重推理 #46571455923](https://github.com/iqonli/msst-gha/actions/runs/46571455923)：四个模型全部通过预编译引擎真实推理和输出完整性检查。GGUF 缓存缺失时才拉取固定版本转换器源码。
- [完整分离烟雾测试 #46571754482](https://github.com/iqonli/msst-gha/actions/runs/46571754482)：预编译引擎、Resurrection 缓存、原始浮点 WAV、FLAC 封装、Artifact 上传均成功。烟雾测试使用合成短音频，完成后已恢复手动触发。
- [SIMD 基准 #46571318830](https://github.com/iqonli/msst-gha/actions/runs/46571318830)：5 秒片段在同一 Runner 上 AVX2/4 线程 126.91 秒、AVX-512/4 线程 111.14 秒、AVX-512/2 线程 142.02 秒。
- [复核基准 #46571455969](https://github.com/iqonli/msst-gha/actions/runs/46571455969)：三者分别为 100.01 秒、89.86 秒、108.56 秒。两次 A/B 都支持优先选用 AVX-512 四线程，实际提速约 11%–14%；跨 Runner 的耗时不能直接作为严格性能对照。

tools/prepare_issue.py 能识别 https://multimedia.qfile.qq.com/download?...&filename=ABDM.zip 这类查询参数携带文件名的链接；不会在公开 Git 历史中保存用户的临时签名下载 URL。若下载时失效，必须重新获取新 URL。当前不保证整首歌曲运行时间，实际以每次 Actions 报告为准.

## Kaggle T4 GPU backend

免费 GPU 工作流已经在 [KAGGLE.md](KAGGLE.md) 中说明；[Separate audio (Kaggle GPU)](https://github.com/iqonli/msst-gha/actions/workflows/separate-kaggle.yml) 与现有 CPU 表单保持四模型、音轨输出和封装配置一致。Kaggle API 认证已在 GitHub Actions 上验证，但首次真实 CUDA 推理尚待运行验证；不要将静态自检成功理解为 GPU 分离已经验收。
