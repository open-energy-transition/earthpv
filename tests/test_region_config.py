"""Register regions against a disposable YAML file."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml

from scripts import new_region, pick_val_region


class RegionConfig(unittest.TestCase):
    def add(self, original, key="norway"):
        with tempfile.TemporaryDirectory() as tmp:
            config = Path(tmp) / "aoi.yaml"
            config.write_text(original)
            argv = ["new_region.py", "add", "--aoi", key, "--iso3", "NOR",
                    "--bbox", "5,58,10,62", "--division", "Oslo, Norway: sør"]
            with patch.object(new_region, "CONFIG", config), patch.object(
                new_region, "REPO", Path(tmp)
            ), patch("sys.argv", argv):
                result = new_region.main()
            if result == 0:
                info = dict(region="Oslo", cells=1, positives=1, total_positives=2,
                            share=0.5, core="Bergen", core_positives=1)
                with patch.object(pick_val_region, "CONFIG_PATH", config):
                    pick_val_region.write(key, ["0001_0002"], info)
            return result, config.read_text()

    def test_preserves_norway_and_the_division_name_as_strings(self):
        result, text = self.add("aois:\n  old: {}\nseasons: {}\n")
        self.assertEqual(result, 0)
        aois = yaml.safe_load(text)["aois"]
        self.assertIn("old", aois)
        self.assertEqual(aois["norway"]["division"]["country"], "NO")
        self.assertEqual(aois["norway"]["division"]["name"], "Oslo, Norway: sør")

        self.assertEqual(aois["norway"]["val_tiles"], ["0001_0002"])

    def test_boolean_key_leaves_the_file_intact(self):
        original = "aois:\n  old: {}\nseasons: {}\n"
        self.assertEqual(self.add(original, "no"), (1, original))

    def test_misplaced_entry_leaves_the_file_intact(self):
        original = "aois:\n  old: {}\nother:\n  value: 1\nseasons: {}\n"
        self.assertEqual(self.add(original), (1, original))
