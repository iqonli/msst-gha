"""No-network unit tests for Kaggle GPU orchestration; no GPU quota consumed."""
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "kaggle"))

from prepare import prepare_payload
from submit import compose_kernel, make_job_config
from collect import classify_status, extract_bundle


class KaggleLocalTests(unittest.TestCase):
    def test_pack_private_dataset_with_original_names(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            first = root / "周深 浮光.flac"
            first.write_bytes(b"unit-test-only")
            playlist = root / "playlist.json"
            playlist.write_text(json.dumps([{
                "index": 1, "name": first.name, "source": str(first)
            }], ensure_ascii=False), encoding="utf-8")
            meta = prepare_payload(playlist, root / "dataset", "iqonli", "123456789")
            self.assertEqual(meta["dataset_id"], "iqonli/msst-gha-input-123456789")
            self.assertEqual((root / "dataset/0001.flac").read_bytes(), b"unit-test-only")
            rows = json.loads((root / "dataset/playlist.json").read_text())
            self.assertEqual(rows[0]["original_name"], first.name)
            self.assertEqual(json.loads((root / "dataset/dataset-metadata.json").read_text())
                             ["licenses"], [{"name": "copyright-authors"}])

    def test_gpu_kernel_metadata_uses_private_dataset(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            model = json.loads((ROOT / "models.json").read_text())["resurrection"]
            class Args:
                run_id = "123456789"
                model_id = "resurrection"
                overlap = "2"
                chunk_seconds = "auto"
                batch_files = 1
                output_stems = "both"
                final_format = "flac"
                mp3_kbps = 320
            dataset = {"dataset_id": "iqonli/msst-gha-input-123456789",
                       "slug": "msst-gha-input-123456789"}
            cfg = make_job_config({"resurrection": model}, "resurrection", Args(), dataset)
            kernel = compose_kernel(ROOT / "kaggle/runner.py", root, cfg, "iqonli")
            self.assertEqual(kernel, "iqonli/msst-gha-gpu-123456789")
            metadata = json.loads((root / "kernel-metadata.json").read_text())
            self.assertEqual(metadata["machine_shape"], "NvidiaTeslaT4")
            self.assertEqual(metadata["dataset_sources"], [dataset["dataset_id"]])
            self.assertTrue(metadata["is_private"])
            self.assertTrue(metadata["enable_gpu"])
            self.assertTrue(metadata["enable_internet"])
            script = (root / "runner.py").read_text()
            self.assertNotIn("JOB = None  # replaced at submission", script)
            self.assertIn("bs_roformer", script)
            compile(script, "generated-kaggle-runner.py", "exec")

    def test_status_parser(self):
        self.assertEqual(classify_status("Kernel status: complete"), "complete")
        self.assertEqual(classify_status("Kernel status: running"), "pending")
        self.assertEqual(classify_status("Kernel status: queued"), "pending")
        self.assertEqual(classify_status("Kernel status: error"), "failed")
        self.assertEqual(classify_status(""), "unknown")

    def test_collect_manifest_and_file_integrity(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            bundle = root / "bundle.zip"
            manifest = {"run_id": "13", "model": "resurrection", "items": [{
                "index": 1, "outputs": [{"name": "target.flac", "bytes": 4}]
            }]}
            with zipfile.ZipFile(bundle, "w") as archive:
                archive.writestr("results/001_0001/target.flac", b"abcd")
                archive.writestr("results/manifest.json", json.dumps(manifest))
            parsed = extract_bundle(bundle, root / "output")
            self.assertEqual(parsed["model"], "resurrection")
            self.assertEqual((root / "output/001_0001/target.flac").read_bytes(), b"abcd")

    def test_archive_path_traversal_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            bundle = root / "bad.zip"
            with zipfile.ZipFile(bundle, "w") as archive:
                archive.writestr("results/../../bad.txt", b"unsafe")
            with self.assertRaises(RuntimeError):
                extract_bundle(bundle, root / "out")


if __name__ == "__main__":
    unittest.main()
