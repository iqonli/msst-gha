"""Prevent GitHub Releases file-name collisions with multi-song batches."""
from __future__ import annotations
import json
import tempfile
import unittest
from pathlib import Path

from tools.release_outputs import stage_assets


class ReleaseOutputTests(unittest.TestCase):
    def test_same_basename_in_several_song_folders(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            results = root / "results"
            for name in ("001_周深 - 浮光", "002_廖俊涛 - 谁 (Live版)"):
                folder = results / name
                folder.mkdir(parents=True)
                (folder / "target.flac").write_bytes(name.encode("utf-8"))
                (folder / "integrity.json").write_text("{}", encoding="utf-8")
            output = stage_assets(results, root / "staging")
            names = [p.name for p in output]
            self.assertEqual(len(output), 5)
            self.assertEqual(len(set(names)), len(names))
            self.assertEqual(sum(name.endswith("target.flac") for name in names), 2)
            self.assertTrue(all("#" not in name for name in names))
            for file in output:
                self.assertTrue(file.is_file())
            mapping = json.loads((root / "staging/release-filenames.json").read_text())
            self.assertEqual(len(mapping), 4)
            self.assertEqual(
                sorted(item["source_relative_path"] for item in mapping),
                sorted([
                    "001_周深 - 浮光/target.flac",
                    "001_周深 - 浮光/integrity.json",
                    "002_廖俊涛 - 谁 (Live版)/target.flac",
                    "002_廖俊涛 - 谁 (Live版)/integrity.json",
                ]),
            )


if __name__ == "__main__":
    unittest.main()
