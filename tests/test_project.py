"""Pure-standard-library repository validation; no downloaded models needed."""
import importlib.util
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class ManifestTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.items = json.loads((ROOT / 'models.json').read_text(encoding='utf-8'))

    def test_exact_supported_models(self):
        self.assertEqual(set(self.items), {'resurrection', 'anvuew', 'frazer', 'leap-xe'})

    def test_sources_are_pinned_by_checksum(self):
        for model, meta in self.items.items():
            with self.subTest(model=model):
                self.assertRegex(meta['target_label'], r'^[a-z_-]+$')
                for group in ['checkpoint','config']:
                    entry=meta[group]
                    self.assertTrue(entry['url'].startswith('https://github.com/iqonli/MSSTmodelBackup/releases/download/'))
                    self.assertEqual(len(entry['sha256']), 64)
                    int(entry['sha256'], 16)
                    self.assertGreater(entry['size'], 100)

    def test_final_encode_and_issue_batch_scripts_exist(self):
        self.assertTrue((ROOT / 'tools/prepare_issue.py').is_file())
        self.assertTrue((ROOT / 'tools/process_batch.py').is_file())
        self.assertTrue((ROOT / 'tools/release_outputs.py').is_file())
        self.assertTrue((ROOT / 'issue.txt').is_file())

    def test_workflow_scripts_exist(self):
        for name in ['self-check', 'build', 'models', 'separate', 'benchmark']:
            with self.subTest(name=name):
                self.assertTrue((ROOT / '.github/workflows' / f'{name}.yml').is_file())

    def test_new_repository_publishing_files(self):
        self.assertTrue((ROOT / 'TERMUX.md').is_file())
        self.assertTrue((ROOT / 'tools/publish_termux.sh').is_file())
        text = (ROOT / 'tools/publish_termux.sh').read_text(encoding='utf-8')
        self.assertIn('iqonli/msst-gha', text)
        self.assertIn('gh repo create', text)

    def test_upstream_revisions_and_converter_version_are_pinned(self):
        text=(ROOT / 'tools/bootstrap.sh').read_text(encoding='utf-8')
        self.assertRegex(text, r'BSR_SHA="[0-9a-f]{40}"')
        self.assertRegex(text, r'GGML_SHA="[0-9a-f]{40}"')
        manager=(ROOT / 'tools/models.py').read_text(encoding='utf-8')
        self.assertIn('weights_only=True', (ROOT / 'tools/patch_vendor.py').read_text(encoding='utf-8'))
        self.assertIn('CONVERTER_VERSION', manager)


class FinalAudioRateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location(
            'msst_process_batch', ROOT / 'tools/process_batch.py')
        cls.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.module)

    def test_flac_never_upsamples_model_output(self):
        rate = self.module.final_sample_rate
        self.assertEqual(rate(96000, 48000, 'flac'), 48000)
        self.assertEqual(rate(96000, 44100, 'flac'), 44100)
        self.assertEqual(rate(48000, 96000, 'flac'), 48000)
        self.assertEqual(rate(32000, 44100, 'flac'), 32000)

    def test_mp3_never_upsamples_model_output(self):
        rate = self.module.final_sample_rate
        self.assertEqual(rate(96000, 48000, 'mp3'), 48000)
        self.assertEqual(rate(96000, 44100, 'mp3'), 44100)
        self.assertEqual(rate(40000, 44100, 'mp3'), 32000)
        self.assertEqual(rate(16000, 44100, 'mp3'), 16000)

    def test_invalid_final_format(self):
        with self.assertRaises(ValueError):
            self.module.final_sample_rate(96000, 48000, 'wav')


if __name__ == '__main__':
    unittest.main()
