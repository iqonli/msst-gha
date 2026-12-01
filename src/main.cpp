// MSST-Actions: small CPU-only front-end to BSRoformer.cpp's GGML engine.
// Original engine: https://github.com/chenmozhijin/BSRoformer.cpp (MIT).
#include "bs_roformer/inference.h"
#include "bs_roformer/audio.h"
#include "dr_libs/dr_wav.h"

#include <algorithm>
#include <chrono>
#include <cctype>
#include <cstdlib>
#include <cmath>
#include <cstdint>
#include <filesystem>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <limits>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>
#ifdef __linux__
#include <sys/resource.h>
#endif

namespace fs = std::filesystem;
namespace {
struct Args {
    fs::path model;
    fs::path input;
    fs::path output_dir;
    fs::path report_json;
    std::string model_id = "unknown";
    std::string target_label = "target";
    int chunk_size = -1;
    int overlap = -1;
};

void usage(const char* name) {
    std::cout
        << "MSST-Actions: BS-Roformer CPU source separation (GGML)\n\n"
        << "Usage: " << name << " --model model.gguf --input stereo_44100.wav"
        << " --output-dir results [options]\n\n"
        << "  --model-id NAME       Stable registry name for report\n"
        << "  --target-label NAME   Metadata for target stem (vocals/instrumental/karaoke)\n"
        << "  --chunk-size N        Audio samples per chunk; default from GGUF\n"
        << "  --overlap N           Overlap count; default from GGUF (fallback 2)\n"
        << "  --report-json PATH    Write timing/memory report\n"
        << "  --help                Show this message\n"
        << "Input must be stereo, 44.1 kHz, WAV (float PCM preferred).\n"
        << "FFmpeg conversion is handled by GitHub Actions, outside this binary.\n";
}

int positive_int(const std::string& value, const char* option) {
    try {
        size_t pos = 0;
        long n = std::stol(value, &pos);
        if (pos != value.size() || n < 1 || n > std::numeric_limits<int>::max()) {
            throw std::runtime_error("out of range");
        }
        return static_cast<int>(n);
    } catch (...) {
        throw std::runtime_error(std::string(option) + " must be a positive integer");
    }
}

Args parse(int argc, char** argv) {
    if (argc == 1) {
        throw std::runtime_error("Missing required arguments (use --help)");
    }
    Args a;
    for (int i = 1; i < argc; ++i) {
        std::string key = argv[i];
        if (key == "--help" || key == "-h") {
            usage(argv[0]);
            std::exit(0);
        }
        if (i + 1 >= argc) throw std::runtime_error("Missing value for " + key);
        const std::string value = argv[++i];
        if (key == "--model") a.model = value;
        else if (key == "--input") a.input = value;
        else if (key == "--output-dir") a.output_dir = value;
        else if (key == "--report-json") a.report_json = value;
        else if (key == "--model-id") a.model_id = value;
        else if (key == "--target-label") a.target_label = value;
        else if (key == "--chunk-size") a.chunk_size = positive_int(value, "--chunk-size");
        else if (key == "--overlap") a.overlap = positive_int(value, "--overlap");
        else throw std::runtime_error("Unknown option: " + key);
    }
    if (a.model.empty() || a.input.empty() || a.output_dir.empty()) {
        throw std::runtime_error("--model, --input, and --output-dir are required");
    }
    // JSON report strings are intentionally restricted to simple identifiers.
    for (const auto& s : {a.model_id, a.target_label}) {
        if (!std::all_of(s.begin(), s.end(), [](unsigned char c) {
                return std::isalnum(c) || c == '_' || c == '-';
            })) {
            throw std::runtime_error("--model-id/--target-label must be simple identifiers");
        }
    }
    return a;
}

void store(const fs::path& dest, const std::vector<float>& data, unsigned sample_rate) {
    // Write directly from the existing float vector to avoid copying an entire
    // song into a second buffer (important on 4-vCPU GitHub Runners).
    drwav_data_format fmt{};
    fmt.container = drwav_container_riff;
    fmt.format = DR_WAVE_FORMAT_IEEE_FLOAT;
    fmt.channels = 2;
    fmt.sampleRate = sample_rate;
    fmt.bitsPerSample = 32;
    drwav file{};
    if (!drwav_init_file_write(&file, dest.string().c_str(), &fmt, nullptr))
        throw std::runtime_error("Unable to write WAV: " + dest.string());
    const drwav_uint64 frames = static_cast<drwav_uint64>(data.size() / 2);
    const drwav_uint64 written = drwav_write_pcm_frames(&file, frames, data.data());
    drwav_uninit(&file);
    if (written != frames)
        throw std::runtime_error("Partial WAV output written: " + dest.string());
}

long peak_rss_kib() {
#ifdef __linux__
    struct rusage u{};
    if (getrusage(RUSAGE_SELF, &u) == 0) return u.ru_maxrss;
#endif
    return -1;
}

void save_report(const Args& a, int chunk, int overlap, double seconds, double duration, long rss) {
    if (a.report_json.empty()) return;
    fs::create_directories(a.report_json.parent_path().empty() ? fs::path(".") : a.report_json.parent_path());
    std::ofstream f(a.report_json);
    if (!f) throw std::runtime_error("Cannot write report file: " + a.report_json.string());
    f << std::fixed << std::setprecision(6)
      << "{\n  \"model_id\": \"" << a.model_id << "\",\n"
      << "  \"target_label\": \"" << a.target_label << "\",\n"
      << "  \"chunk_samples\": " << chunk << ",\n"
      << "  \"overlap\": " << overlap << ",\n"
      << "  \"sample_rate\": 44100,\n"
      << "  \"channels\": 2,\n"
      << "  \"audio_seconds\": " << duration << ",\n"
      << "  \"inference_seconds\": " << seconds << ",\n"
      << "  \"rtf\": " << (duration > 0 ? seconds / duration : 0.0) << ",\n"
      << "  \"peak_rss_kib\": " << rss << "\n}\n";
    if (!f) throw std::runtime_error("Could not write complete JSON report");
}
}  // namespace

int main(int argc, char** argv) {
    try {
        Args a = parse(argc, argv);
        if (!fs::is_regular_file(a.model)) throw std::runtime_error("Model file missing: " + a.model.string());
        if (!fs::is_regular_file(a.input)) throw std::runtime_error("Audio file missing: " + a.input.string());
        fs::create_directories(a.output_dir);
        std::cerr << "Loading GGUF model: " << a.model << "\n";
        Inference engine(a.model.string());
        if (engine.GetSampleRate() != 44100)
            throw std::runtime_error("This build requires a 44100 Hz BS-Roformer model");
        if (engine.GetNumStems() != 1)
            throw std::runtime_error("Only single-target BS-Roformer checkpoints are supported");
        const int chunk = (a.chunk_size > 0) ? a.chunk_size : engine.GetDefaultChunkSize();
        const int configured_overlap = engine.GetDefaultNumOverlap();
        const int overlap = (a.overlap > 0) ? a.overlap :
                            (configured_overlap > 0 ? configured_overlap : 2);
        if (chunk <= 2048 || overlap < 1 || overlap > chunk)
            throw std::runtime_error("Invalid chunk_size or overlap in GGUF/CLI");

        AudioBuffer original = AudioFile::Load(a.input.string());
        if (original.sampleRate != 44100 || original.channels != 2)
            throw std::runtime_error("Input must be stereo 44100 Hz WAV; use FFmpeg preprocessing");
        if (original.data.empty() || original.data.size() % 2 != 0)
            throw std::runtime_error("Empty or malformed interleaved WAV input");
        if (!std::all_of(original.data.begin(), original.data.end(), [](float x) { return std::isfinite(x); }))
            throw std::runtime_error("Input contains NaN or infinity");

        const double duration = (static_cast<double>(original.data.size()) / 2) / 44100.0;
        std::cerr << "Model " << a.model_id << ": " << duration << " s, chunk=" << chunk
                  << ", overlap=" << overlap << "\n";
        const auto start = std::chrono::steady_clock::now();
        int last_progress = -1;
        auto progress = [&last_progress](float p) {
            const int percentage = static_cast<int>(p * 100.0f);
            if (percentage >= last_progress + 5 || percentage == 100) {
                std::cerr << "Processing: " << percentage << "%\n";
                last_progress = percentage;
            }
        };
        auto stems = engine.Process(original.data, chunk, overlap, progress);
        const double seconds = std::chrono::duration<double>(std::chrono::steady_clock::now() - start).count();
        if (stems.size() != 1) throw std::runtime_error("Unexpected number of target stems");
        std::vector<float>& target = stems.front();
        if (target.size() != original.data.size()) {
            // Tolerate at most one interleaved sample frame of STFT edge rounding.
            const auto delta = static_cast<std::int64_t>(target.size()) -
                               static_cast<std::int64_t>(original.data.size());
            if (delta < -2 || delta > 2)
                throw std::runtime_error("Output duration mismatch after overlap-add");
            target.resize(original.data.size(), 0.0f);
        }
        if (!std::all_of(target.begin(), target.end(), [](float x) { return std::isfinite(x); }))
            throw std::runtime_error("Model produced NaN or infinity");

        // Save the model-predicted target. The complementary stem is mixture - target.
        // Keep float32 PCM until FFmpeg encoding to avoid clipping and additional loss.
        store(a.output_dir / "target.wav", target, 44100);
        for (size_t i = 0; i < original.data.size(); ++i)
            original.data[i] -= target[i];
        store(a.output_dir / "residual.wav", original.data, 44100);
        const long rss = peak_rss_kib();
        save_report(a, chunk, overlap, seconds, duration, rss);
        std::cerr << "Complete: " << seconds << " seconds; RTF="
                  << (seconds / duration) << "; peak RSS=" << rss << " KiB\n";
        return 0;
    } catch (const std::exception& e) {
        std::cerr << "MSST-Actions error: " << e.what() << "\n";
        return 1;
    }
}
