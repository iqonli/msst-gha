#!/usr/bin/env python3
"""Compare identical FP32 GGML model work on AVX2 and AVX-512 CPU variants."""
import json
import sys
from pathlib import Path

def main():
    if len(sys.argv) != 5:
        raise SystemExit("Usage: bench_report.py avx2t4.json avx512t4.json avx512t2.json output.json")
    labels = ["AVX2/4 threads", "AVX512/4 threads", "AVX512/2 threads"]
    rows = [json.loads(Path(p).read_text()) for p in sys.argv[1:4]]
    for x in rows[1:]:
        for key in ("model_id", "chunk_samples", "overlap", "audio_seconds"):
            if x[key] != rows[0][key]:
                raise ValueError(f"Different {key} across variants")
    base = rows[0]["inference_seconds"]
    measurements = {label: {"seconds": row["inference_seconds"],
                            "speedup_vs_avx2_4t": base / row["inference_seconds"],
                            "peak_rss_kib": row["peak_rss_kib"]}
                    for label, row in zip(labels, rows)}
    best = min(labels, key=lambda name: measurements[name]["seconds"])
    report = {"model_id": rows[0]["model_id"], "clip_seconds": rows[0]["audio_seconds"],
              "overlap": rows[0]["overlap"], "dtype": "FP32",
              "measurements": measurements, "fastest_in_this_run": best,
              "caveat": "One trial per variant on a GitHub-hosted Runner; hardware may differ."}
    Path(sys.argv[4]).write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(report, ensure_ascii=False, indent=2), flush=True)

if __name__ == "__main__":
    main()
