import json
import shutil
import tempfile
import unittest
from pathlib import Path

from getem import config


# Der US-Zugang ist ab Werk aus (STORY-12).
US_OFF = {"us_access": False, "us_route": "tor"}


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.root, True)

    def write(self, relative, data):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data) if not isinstance(data, str) else data, encoding="utf-8")

    def stored(self):
        return json.loads((self.root / "config.json").read_text(encoding="utf-8"))

    def test_defaults_without_any_file_and_nothing_written(self):
        self.assertEqual(config.load(self.root), {"folder": str(self.root / "downloads"),
                                                  "quality": "Up to 1080p", "format": "MKV", **US_OFF})
        self.assertFalse((self.root / "config.json").exists())

    def test_invalid_values_fall_back_to_defaults(self):
        self.write("config.json", {"folder": "", "quality": "8K", "format": 3, "extra": True})
        self.assertEqual(config.load(self.root), {"folder": str(self.root / "downloads"),
                                                  "quality": "Up to 1080p", "format": "MKV", **US_OFF})
        self.write("config.json", "{kaputt")
        self.assertEqual(config.load(self.root)["format"], "MKV")
        self.write("config.json", "[1, 2]")
        self.assertEqual(config.load(self.root)["quality"], "Up to 1080p")

    def test_old_settings_are_taken_over_once(self):
        self.write(".cache/settings.json", {"folder": str(self.root / "downloads"), "quality": "Up to 720p",
                                            "format": "MP4"})
        self.assertEqual(config.load(self.root)["quality"], "Up to 720p")
        self.assertEqual(self.stored(), {"folder": "downloads", "quality": "Up to 720p", "format": "MP4", **US_OFF})
        # Danach zählt nur noch config.json.
        self.write(".cache/settings.json", {"quality": "Up to 480p"})
        self.assertEqual(config.load(self.root)["quality"], "Up to 720p")

    def test_folder_inside_app_moves_with_a_copy_outside_stays(self):
        settings = config.load(self.root)
        config.save(self.root, {**settings, "folder": str(self.root / "Filme" / "Serien")})
        self.assertEqual(self.stored()["folder"], "Filme/Serien")
        copy = self.root / "kopie"
        copy.mkdir()
        shutil.copy2(self.root / "config.json", copy / "config.json")
        self.assertEqual(config.load(copy)["folder"], str(copy / "Filme" / "Serien"))

        outside = Path(tempfile.gettempdir()).resolve() / "Getem Ziel"
        config.save(self.root, {**settings, "folder": str(outside)})
        self.assertEqual(config.load(self.root)["folder"], str(outside))
        self.assertFalse((self.root / "config.json.tmp").exists())


if __name__ == "__main__":
    unittest.main()
