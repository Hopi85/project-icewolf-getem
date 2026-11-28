"""Keeps yt-dlp current: compare with PyPI, install into a side folder, swap only after success."""
from contextlib import contextmanager
import importlib.metadata
import json
from pathlib import Path
import re
import shutil
import subprocess
import threading
from urllib.request import Request, urlopen

PYPI = "https://pypi.org/pypi/yt-dlp/json"
PROJECT = "yt-dlp"
# Zusatzpakete, die yt-dlp mit exakt passender Version verlangt (heute yt-dlp-ejs für die YouTube-JS-Challenge).
COMPANION = re.compile(r"^(yt-dlp-[A-Za-z0-9_.-]+)\s*(==\s*[^;\s]+)\s*;.*extra\s*==\s*[\"']default[\"']")


class UpdateError(Exception):
    """A failure with a message for the user."""


def version_key(version):
    """yt-dlp uses dated versions (2026.11.23, 2026.11.23.1); compare them numerically."""
    return tuple(int(part) for part in re.findall(r"\d+", version))


def installed_version():
    importlib.invalidate_caches()
    try:
        return importlib.metadata.version(PROJECT)
    except importlib.metadata.PackageNotFoundError:
        return None


def packages_folder():
    """The folder yt-dlp is installed in (python/Lib/site-packages in the portable folder)."""
    return Path(importlib.metadata.distribution(PROJECT).locate_file("")).resolve()


def companions(requires_dist):
    """Pinned add-on packages of the 'default' extra, e.g. ['yt-dlp-ejs==0.8.0']."""
    found = []
    for requirement in requires_dist or []:
        match = COMPANION.match(requirement)
        if match:
            found.append(match[1] + match[2].replace(" ", ""))
    return found


def latest(timeout=15):
    """Newest version on PyPI and the add-on packages it needs."""
    request = Request(PYPI, headers={"User-Agent": "Getem-Updatecheck"})
    try:
        with urlopen(request, timeout=timeout) as response:
            info = json.load(response)["info"]
        return info["version"], companions(info.get("requires_dist"))
    except (OSError, ValueError, KeyError) as exc:
        raise UpdateError("No connection to PyPI – checking for a new yt-dlp is not possible right now.") from exc


def install(python, version, extra, work, packages=None, run=subprocess.run, **run_options):
    """Install yt-dlp and its add-ons into work/new, test the import, then swap the folders.

    The old files move to work/old first and come back if anything goes wrong, so a failed
    update leaves the working version untouched."""
    packages = Path(packages or packages_folder())
    work = Path(work)
    staging, backup = work / "new", work / "old"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    try:
        result = run([python, "-m", "pip", "install", "--no-deps", "--no-input", "--disable-pip-version-check",
                      "--no-warn-script-location", "--target", str(staging), f"{PROJECT}=={version}", *extra],
                     capture_output=True, timeout=300, **run_options)
        if result.returncode:
            raise UpdateError("Downloading the update failed. Please check your internet connection and try again.")
        check = run([python, "-c", f"import sys; sys.path.insert(0, {str(staging)!r}); import yt_dlp, yt_dlp_ejs"],
                    capture_output=True, timeout=120, **run_options)
        if check.returncode:
            raise UpdateError("The new yt-dlp version could not be loaded; the current one stays active.")
        swap(staging, packages, backup)
    except subprocess.TimeoutExpired as exc:
        raise UpdateError("The update took too long and was stopped; the current version stays active.") from exc
    except OSError as exc:
        raise UpdateError(f"The update could not be installed ({exc.strerror or exc}); "
                          "the current version stays active.") from exc
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return installed_version()


def swap(staging, packages, backup):
    """Replace the installed folders by the staged ones; on any error restore the old state."""
    new = [entry for entry in staging.iterdir() if entry.name not in ("bin", "share", "etc", "__pycache__")]
    projects = {entry.name.split("-")[0].lower() for entry in new if entry.name.endswith(".dist-info")}
    old = [entry for entry in packages.iterdir()
           if entry.name.endswith(".dist-info") and entry.name.split("-")[0].lower() in projects]
    old += [packages / entry.name for entry in new if (packages / entry.name).exists() and packages / entry.name not in old]
    backup.mkdir(parents=True, exist_ok=True)
    moved_out, moved_in = [], []
    try:
        for entry in old:
            entry.rename(backup / entry.name)
            moved_out.append(entry)
        for entry in new:
            entry.rename(packages / entry.name)
            moved_in.append(packages / entry.name)
    except OSError:
        for entry in moved_in:
            shutil.rmtree(entry, ignore_errors=True) if entry.is_dir() else entry.unlink(missing_ok=True)
        for entry in moved_out:
            (backup / entry.name).rename(entry)
        raise


class ToolGate:
    """Downloads and link checks use yt-dlp together; an update needs it alone.

    A waiting update lets nobody new in, so it starts as soon as the running work is done."""

    def __init__(self):
        self._condition = threading.Condition()
        self._users = 0
        self._exclusive = False

    @contextmanager
    def use(self):
        with self._condition:
            self._condition.wait_for(lambda: not self._exclusive)
            self._users += 1
        try:
            yield
        finally:
            with self._condition:
                self._users -= 1
                self._condition.notify_all()

    @contextmanager
    def exclusive(self, waiting=lambda: None):
        with self._condition:
            self._condition.wait_for(lambda: not self._exclusive)
            self._exclusive = True
            if self._users:
                waiting()
            self._condition.wait_for(lambda: self._users == 0)
        try:
            yield
        finally:
            with self._condition:
                self._exclusive = False
                self._condition.notify_all()
