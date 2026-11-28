import ctypes
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from getem import taskbar


@unittest.skipUnless(sys.platform == "win32", "Windows-Taskleiste")
class TaskbarTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        (self.root / "Getem.exe").write_bytes(b"")
        # Unsichtbares Fenster: wird erzeugt, aber nie angezeigt.
        user32 = ctypes.windll.user32
        user32.CreateWindowExW.restype = ctypes.c_void_p
        self.hwnd = user32.CreateWindowExW(0, "STATIC", "Getem-Test", 0, 0, 0, 10, 10, None, None, None, None)
        self.addCleanup(user32.DestroyWindow, ctypes.c_void_p(self.hwnd))

    # Regression: angeheftet zeigte die Taskleiste das Python-Logo und hätte pythonw.exe gestartet.
    def test_pinned_window_relaunches_getem_with_its_icon(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("GETEM_LAUNCHER", None)
            self.assertTrue(taskbar.set_identity(self.hwnd, self.root))
        self.assertEqual(taskbar.read_identity(self.hwnd), {
            "id": "Getem.App", "command": f'"{self.root / "Getem.exe"}"',
            "icon": str(self.root / "ui" / "getem.ico"), "name": "Getem"})

    def test_single_file_starts_a_pinned_getem(self):
        single = self.root / "Einzeldatei" / "Getem.exe"
        single.parent.mkdir()
        single.write_bytes(b"")
        with patch.dict(os.environ, {"GETEM_LAUNCHER": str(single)}):
            self.assertEqual(taskbar.relaunch_command(self.root), f'"{single}"')

    def test_development_start_without_launcher_changes_nothing(self):
        (self.root / "Getem.exe").unlink()
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("GETEM_LAUNCHER", None)
            self.assertFalse(taskbar.set_identity(self.hwnd, self.root))
        self.assertIsNone(taskbar.read_identity(self.hwnd)["command"])


if __name__ == "__main__":
    unittest.main()
