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
                    self.assertTrue(entry['url'].startswith('https://huggingface.co/'))
                    self.assertEqual(len(entry['sha256']), 64)
                    int(entry['sha256'], 16)
                    self.assertGreater(entry['size'], 100)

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


if __name__ == '__main__':
    unittest.main()
