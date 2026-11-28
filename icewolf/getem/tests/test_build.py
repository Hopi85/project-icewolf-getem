import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import build


def write(path, text="x"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


class RebuildTests(unittest.TestCase):
    # Regression: ein Neubau hatte dist/Getem komplett gelöscht – samt config.json und Downloads.
    def test_rebuild_replaces_program_and_keeps_user_data(self):
        with tempfile.TemporaryDirectory() as folder:
            target, staging = Path(folder) / "Getem", Path(folder) / "Getem.neu"
            user_files = {"config.json": json.dumps({"folder": "downloads", "format": "MP4"}),
                          "sites.json": "{\"sites\": []}", "downloads/Mr. Robot S01E02 [3172-s01e02].mkv": "video",
                          ".cache/getem.log": "log"}
            for name, text in user_files.items():
                write(target / name, text)
            write(target / "getem" / "veraltet.py", "alt")
            write(target / "Getem.exe", "alt")
            write(target / "Getem-Neu.cmd", "alt")
            write(staging / "getem" / "app.py", "neu")
            write(staging / "Getem.exe", "neu")
            write(staging / "python" / "python.exe", "neu")

            build.replace_program(staging, target)

            for name, text in user_files.items():
                self.assertEqual((target / name).read_text(encoding="utf-8"), text, name)
            self.assertFalse((target / "getem" / "veraltet.py").exists())
            self.assertFalse((target / "Getem-Neu.cmd").exists())
            self.assertEqual((target / "getem" / "app.py").read_text(encoding="utf-8"), "neu")
            self.assertEqual((target / "Getem.exe").read_text(encoding="utf-8"), "neu")
            self.assertTrue((target / "python" / "python.exe").exists())
            self.assertFalse(staging.exists())

    def test_download_folder_inside_a_program_part_stops_the_build(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "Getem"
            write(target / "config.json", json.dumps({"folder": "ui/filme"}))
            write(target / "ui" / "filme" / "film.mkv", "video")
            with self.assertRaises(SystemExit):
                build.replace_program(Path(folder) / "Getem.neu", target)
            self.assertTrue((target / "ui" / "filme" / "film.mkv").exists())


class SingleFileTests(unittest.TestCase):
    def test_package_holds_only_program_parts(self):
        with tempfile.TemporaryDirectory() as folder:
            target, archive = Path(folder) / "Getem", Path(folder) / "arbeit" / "app.zip"
            for name in ("getem/app.py", "python/pythonw.exe", ".tools/deno.exe", "ui/getem.ico", "README.md",
                         "Getem.exe", "config.json", "downloads/film.mkv", ".cache/recent.json",
                         "getem/__pycache__/app.cpython-312.pyc"):
                write(target / name)
            version = build.pack_program(target, archive)
            with zipfile.ZipFile(archive) as package:
                names = set(package.namelist())
            self.assertEqual(names, {"getem/app.py", "python/pythonw.exe", ".tools/deno.exe", "ui/getem.ico",
                                     "README.md", "Getem.exe"})
            self.assertRegex(version, r"^[0-9a-f]{16}$")
            # Gleicher Inhalt, gleiche Version: sonst würde jeder Start neu entpacken.
            self.assertEqual(build.pack_program(target, Path(folder) / "zweit" / "app.zip"), version)


class CleanupTests(unittest.TestCase):
    def test_failed_build_leaves_no_temporary_folders(self):
        with tempfile.TemporaryDirectory() as folder:
            temporary = (Path(folder) / "Getem.neu", Path(folder) / "Einzeldatei.arbeit")

            def failing_build():
                for path in temporary:
                    write(path / "halbfertig.txt")
                raise RuntimeError("Abbruch mitten im Build")

            with patch.object(build, "TEMPORARY", temporary), patch.object(build, "build", failing_build), \
                    self.assertRaises(RuntimeError):
                build.main()
            self.assertFalse(any(path.exists() for path in temporary))


if __name__ == "__main__":
    unittest.main()
