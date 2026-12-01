#!/usr/bin/env python3
"""Write comparison report (does not claim a turbo kernel exists)."""
import json
import sys
from pathlib import Path

def main():
    if len(sys.argv) != 4:
        raise SystemExit('Usage: bench_report.py base.json optimized.json result.json')
    base, tuned = [json.loads(Path(x).read_text()) for x in sys.argv[1:3]]
    for key in ('model_id','chunk_samples','overlap','audio_seconds'):
        if base[key] != tuned[key]:
            raise ValueError(f'Benchmark comparison mismatch for {key}')
    report = {
        'model_id': base['model_id'],
        'optimization': 'glibc allocator tuning only; no AVX512 turbo kernels',
        'baseline_seconds': base['inference_seconds'],
        'tuned_seconds': tuned['inference_seconds'],
        'speedup_ratio': base['inference_seconds'] / tuned['inference_seconds'],
        'baseline_peak_rss_kib': base['peak_rss_kib'],
        'tuned_peak_rss_kib': tuned['peak_rss_kib'],
        'note': 'Two sequential runs on one shared GitHub Runner; not a statistically rigorous benchmark.'
    }
    Path(sys.argv[3]).write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report, indent=2))

if __name__ == '__main__':
    main()
