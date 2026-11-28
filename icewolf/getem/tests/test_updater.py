import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from getem import updater


def make_dist(folder, package, project, version, marker):
    (folder / package).mkdir(parents=True)
    (folder / package / "__init__.py").write_text(marker, encoding="utf-8")
    (folder / f"{project}-{version}.dist-info").mkdir()


class UpdaterTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.base, True)
        self.packages = self.base / "site-packages"
        make_dist(self.packages, "yt_dlp", "yt_dlp", "2026.10.26", "alt")
        make_dist(self.packages, "yt_dlp_ejs", "yt_dlp_ejs", "0.7.0", "alt-ejs")
        make_dist(self.packages, "requests", "requests", "2.34.2", "fremd")

    def fake_pip(self, fail_check=False):
        def run(args, **options):
            if "pip" in args:
                staging = Path(args[args.index("--target") + 1])
                make_dist(staging, "yt_dlp", "yt_dlp", "2026.11.23", "neu")
                make_dist(staging, "yt_dlp_ejs", "yt_dlp_ejs", "0.8.0", "neu-ejs")
                (staging / "bin").mkdir()
            return Mock(returncode=1 if fail_check and "-c" in args else 0)
        return run

    def contents(self):
        return sorted(entry.name for entry in self.packages.iterdir())

    def test_versions_and_companions(self):
        self.assertGreater(updater.version_key("2026.11.23"), updater.version_key("2026.10.26"))
        self.assertGreater(updater.version_key("2026.11.23.1"), updater.version_key("2026.11.23"))
        self.assertEqual(updater.companions(['yt-dlp-ejs==0.8.0; extra == "default"', 'requests<3,>=2.32; extra == "default"',
                                             "pycryptodomex; extra == 'default'", 'yt-dlp-ejs==0.9.0; extra == "build"']),
                         ["yt-dlp-ejs==0.8.0"])

    def test_update_swaps_yt_dlp_and_add_on_together(self):
        updater.install("python", "2026.11.23", ["yt-dlp-ejs==0.8.0"], self.base / "work", self.packages,
                        run=self.fake_pip())
        self.assertEqual(self.contents(), ["requests", "requests-2.34.2.dist-info", "yt_dlp", "yt_dlp-2026.11.23.dist-info",
                                           "yt_dlp_ejs", "yt_dlp_ejs-0.8.0.dist-info"])
        self.assertEqual((self.packages / "yt_dlp" / "__init__.py").read_text(encoding="utf-8"), "neu")
        self.assertFalse((self.base / "work").exists())

    def test_failed_import_check_keeps_old_version(self):
        before = self.contents()
        with self.assertRaises(updater.UpdateError):
            updater.install("python", "2026.11.23", [], self.base / "work", self.packages,
                            run=self.fake_pip(fail_check=True))
        self.assertEqual(self.contents(), before)

    def test_interrupted_swap_restores_old_files(self):
        staging, backup = self.base / "new", self.base / "old"
        make_dist(staging, "yt_dlp", "yt_dlp", "2026.11.23", "neu")
        make_dist(staging, "yt_dlp_ejs", "yt_dlp_ejs", "0.8.0", "neu-ejs")
        before = self.contents()
        real_rename, calls = Path.rename, []

        def flaky_rename(path, target):
            calls.append(path)
            # Der dritte Einzug neuer Dateien scheitert, z. B. weil ein Virenscanner sie sperrt.
            if Path(path).parent == staging and len([c for c in calls if Path(c).parent == staging]) == 3:
                raise PermissionError(13, "Zugriff verweigert")
            return real_rename(path, target)

        with patch.object(Path, "rename", flaky_rename), self.assertRaises(OSError):
            updater.swap(staging, self.packages, backup)
        self.assertEqual(self.contents(), before)
        self.assertEqual((self.packages / "yt_dlp" / "__init__.py").read_text(encoding="utf-8"), "alt")

    def test_pip_timeout_and_offline_give_clear_messages(self):
        def slow(args, **options):
            raise subprocess.TimeoutExpired(args, 300)
        with self.assertRaisesRegex(updater.UpdateError, "current version"):
            updater.install("python", "2026.11.23", [], self.base / "work", self.packages, run=slow)
        with patch.object(updater, "urlopen", side_effect=OSError("offline")), \
                self.assertRaisesRegex(updater.UpdateError, "No connection"):
            updater.latest()


class ToolGateTests(unittest.TestCase):
    def test_update_waits_for_running_work_and_holds_back_new_work(self):
        gate, order = updater.ToolGate(), []
        running, waiting = threading.Event(), threading.Event()

        def download(name, started=None):
            with gate.use():
                if started:
                    started.set()
                order.append(f"{name} läuft")
                time.sleep(0.2)
                order.append(f"{name} fertig")

        def update():
            with gate.exclusive(waiting=waiting.set):
                order.append("update")

        first = threading.Thread(target=download, args=("erster", running))
        first.start()
        running.wait(2)
        updating = threading.Thread(target=update)
        updating.start()
        waiting.wait(2)
        second = threading.Thread(target=download, args=("zweiter",))
        second.start()
        for thread in (first, updating, second):
            thread.join(3)
        self.assertEqual(order, ["erster läuft", "erster fertig", "update", "zweiter läuft", "zweiter fertig"])


if __name__ == "__main__":
    unittest.main()
