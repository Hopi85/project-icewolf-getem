"""Builds the portable folder dist/Getem: embedded Python, packages, ffmpeg, Deno and Getem.exe.

Run with the development Python (Build.cmd). Downloads are pinned by version and SHA-256 and kept in
GETEM_DOWNLOADS (default: Documents/Tools/getem-build), so a rebuild works offline.
"""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parent
TARGET = ROOT / "dist" / "Getem"
# Gebaut wird daneben; danach werden in TARGET nur diese Programmteile ausgetauscht. Alles andere
# (config.json, sites.json, downloads/, .cache/ …) gehört dem Nutzer und bleibt unberührt.
STAGING = ROOT / "dist" / "Getem.neu"
# Einzeldatei: dist/Einzeldatei/Getem.exe enthält die Programmteile als ZIP und entpackt sie selbst.
SINGLE_FILE = ROOT / "dist" / "Einzeldatei" / "Getem.exe"
SINGLE_WORK = ROOT / "dist" / "Einzeldatei.arbeit"
# Arbeitsordner eines Builds; sie werden immer weggeräumt, auch wenn der Build abbricht.
TEMPORARY = (STAGING, SINGLE_WORK)
PROGRAM_PARTS = ("python", ".tools", "getem", "ui", "README.md", "Getem.exe")
# Programmteile früherer Fassungen, die ein Neubau wegräumt (Getem-Neu.cmd: Vorschau der neuen Oberfläche).
RETIRED_PARTS = ("Getem-Neu.cmd",)
DOWNLOADS = Path(os.environ.get("GETEM_DOWNLOADS") or Path.home() / "Documents" / "Tools" / "getem-build")
PYTHON_VERSION = "3.12.10"
# pip kommt mit in den Ordner, damit die App yt-dlp selbst aktualisieren kann (STORY-3).
PIP = "pip==25.0.1"
PYTHON_ZIP = (f"https://www.python.org/ftp/python/{PYTHON_VERSION}/python-{PYTHON_VERSION}-embed-amd64.zip",
              "4acbed6dd1c744b0376e3b1cf57ce906f9dc9e95e68824584c8099a63025a3c3")
DENO_ZIP = ("https://github.com/denoland/deno/releases/download/v2.9.8/deno-x86_64-pc-windows-msvc.zip",
            "cba84b26e0df5ae7f74fc66b86a95b866872a86292ebd84fa1e959927edd93bf")
# Tor: aus dem dauerhaften Archiv - dist.torproject.org löscht alte Versionen, dann schlägt der Build fehl.
# US-Zugang (STORY-12): Tor mit US-Ausgängen als Standard, wireproxy für eine eigene WireGuard-Datei.
TOR_TAR = ("https://archive.torproject.org/tor-package-archive/torbrowser/16.0.4/tor-expert-bundle-windows-x86_64-16.0.4.tar.gz",
           "a604c095282582fb7a466a47c945715f0ea148cbe8bbfe71a070970c702dbbd9")
WIREPROXY_TAR = ("https://github.com/windtf/wireproxy/releases/download/v1.1.3/wireproxy_windows_amd64.tar.gz",
                 "bce041ea9fe0f8a3351301dcbe29cdf6a523bb25cf9c62f17ebb5699a8051d0f")
# Aus dem Tor-Paket nur das Programm und die Länderlisten (für ExitNodes {us}).
TOR_FILES = {"tor/tor.exe": "tor/tor.exe", "data/geoip": "tor/geoip", "data/geoip6": "tor/geoip6"}
CSC = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Microsoft.NET" / "Framework64" / "v4.0.30319" / "csc.exe"
# Suchpfade des eingebetteten Pythons: Standardbibliothek, App-Ordner (für "getem"), "import site" für
# python\Lib\site-packages. Umgebungsvariablen wie PYTHONPATH gelten damit nicht – nichts von außen mischt sich ein.
PTH = "python312.zip\n.\n..\nimport site\n"


def step(text):
    print(f"\n== {text}", flush=True)


def fetch(url, sha256):
    """The cached download, fetched once and checked against the pinned hash."""
    path = DOWNLOADS / url.rsplit("/", 1)[1]
    if not path.exists():
        DOWNLOADS.mkdir(parents=True, exist_ok=True)
        print(f"Lade {url}", flush=True)
        partial = path.with_suffix(".part")
        with urllib.request.urlopen(url, timeout=60) as response, open(partial, "wb") as out:
            shutil.copyfileobj(response, out)
        partial.replace(path)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if digest != sha256:
        raise SystemExit(f"Prüfsumme von {path} stimmt nicht ({digest}). Datei löschen und neu bauen.")
    return path


def extract_members(archive_path, members, tools_dir):
    """Copy chosen files out of a .tar.gz (archive name -> path below tools_dir), nothing else."""
    with tarfile.open(archive_path) as archive:
        for name, target in members.items():
            source = archive.extractfile(name)
            if source is None:
                raise SystemExit(f"{name} fehlt in {archive_path}.")
            path = tools_dir / target
            path.parent.mkdir(parents=True, exist_ok=True)
            with source, open(path, "wb") as out:
                shutil.copyfileobj(source, out)


def install_tunnel_tools(tools_dir):
    """Tor and wireproxy for the US route into tools_dir (.tools)."""
    extract_members(fetch(*TOR_TAR), TOR_FILES, tools_dir)
    extract_members(fetch(*WIREPROXY_TAR), {"wireproxy.exe": "wireproxy.exe"}, tools_dir)


def check_download_folder(target):
    """Stop before anything is replaced if config.json puts the downloads into a program part."""
    try:
        folder = json.loads((target / "config.json").read_text(encoding="utf-8")).get("folder")
    except (OSError, ValueError, AttributeError):
        return
    if not isinstance(folder, str) or not folder.strip():
        return
    folder = (target / Path(folder).expanduser()).resolve()
    for part in PROGRAM_PARTS:
        program = (target / part).resolve()
        if folder.is_relative_to(program):
            raise SystemExit(f"Der Download-Ordner {folder} liegt in einem Programmteil von {target}; "
                             "bitte in Getem einen anderen Ordner wählen und neu bauen.")


def replace_program(staging, target):
    """Swap the program parts of target for the freshly built ones in staging; nothing else is touched."""
    target.mkdir(parents=True, exist_ok=True)
    check_download_folder(target)
    for part in RETIRED_PARTS:
        (target / part).unlink(missing_ok=True)
    for part in PROGRAM_PARTS:
        old, new = target / part, staging / part
        if old.is_dir():
            shutil.rmtree(old)
        elif old.exists():
            old.unlink()
        if new.exists():
            new.replace(old)
    shutil.rmtree(staging)


def pack_program(target, archive_path):
    """Zip only the program parts of target (never config.json, downloads, …); returns a version id."""
    archive_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive_path, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for part in PROGRAM_PARTS:
            path = target / part
            files = [path] if path.is_file() else sorted(f for f in path.rglob("*") if f.is_file())
            for file in files:
                if "__pycache__" not in file.parts:
                    archive.write(file, file.relative_to(target).as_posix())
    digest = hashlib.sha256()
    with archive_path.open("rb") as data:
        for block in iter(lambda: data.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()[:16]


def build_single_file(target, work, output):
    """Getem.exe as a single file: launcher/Einzeldatei.cs with the program parts as embedded ZIP."""
    archive, version = work / "app.zip", work / "version.txt"
    version.parent.mkdir(parents=True, exist_ok=True)
    version.write_text(pack_program(target, archive), encoding="ascii")
    output.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([str(CSC), "/nologo", "/target:winexe", "/optimize+", f"/out:{output}",
                    f"/win32icon:{ROOT / 'ui' / 'getem.ico'}", "/r:System.IO.Compression.dll",
                    f"/resource:{archive},app.zip", f"/resource:{version},version.txt",
                    str(ROOT / "launcher" / "Einzeldatei.cs")], check=True)


def remove_temporary():
    for folder in TEMPORARY:
        shutil.rmtree(folder, ignore_errors=True)


def build_frontend():
    """The new view, built once here; the portable folder only gets the finished files in getem/web."""
    npm = shutil.which("npm")
    if not npm:
        raise SystemExit("Für den Build wird Node.js gebraucht (npm nicht gefunden).")
    frontend = ROOT / "frontend"
    subprocess.run([npm, "ci", "--no-audit", "--no-fund"], cwd=frontend, check=True)
    subprocess.run([npm, "run", "build"], cwd=frontend, check=True)
    if not (ROOT / "getem" / "web" / "index.html").exists():
        raise SystemExit("Der Frontend-Build hat keine getem/web/index.html erzeugt.")


def main():
    try:
        build()
    finally:
        # Auch nach Fehler oder Abbruch (Strg+C) keine halbfertigen Build-Ordner zurücklassen.
        remove_temporary()


def build():
    if sys.platform != "win32" or sys.maxsize < 2**32:
        raise SystemExit("Der portable Ordner wird unter 64-Bit-Windows gebaut.")
    if sys.version.split()[0] != PYTHON_VERSION:
        # Pakete mit kompilierten Teilen (curl_cffi, cffi, pythonnet …) müssen zur eingebetteten Version passen.
        raise SystemExit(f"Build braucht Python {PYTHON_VERSION} (aktuell {sys.version.split()[0]}).")

    step("Downloads prüfen")
    python_zip, deno_zip = fetch(*PYTHON_ZIP), fetch(*DENO_ZIP)

    # Vorab prüfen, damit ein unpassender Download-Ordner nicht erst nach dem ganzen Build auffällt.
    check_download_folder(TARGET)
    step("Oberfläche bauen (frontend)")
    build_frontend()

    step(f"Programm neu bauen: {STAGING}")
    if STAGING.exists():
        shutil.rmtree(STAGING)
    python_dir, tools_dir = STAGING / "python", STAGING / ".tools"
    with zipfile.ZipFile(python_zip) as archive:
        archive.extractall(python_dir)
    (python_dir / "python312._pth").write_text(PTH, encoding="ascii")
    with zipfile.ZipFile(deno_zip) as archive:
        archive.extract("deno.exe", tools_dir)
    install_tunnel_tools(tools_dir)
    ignore = shutil.ignore_patterns("__pycache__")
    shutil.copytree(ROOT / "getem", STAGING / "getem", ignore=ignore)
    shutil.copytree(ROOT / "ui", STAGING / "ui", ignore=ignore)
    shutil.copy2(ROOT / "README.md", STAGING / "README.md")

    step("Pakete installieren (requirements.txt)")
    packages = python_dir / "Lib" / "site-packages"
    subprocess.run([sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "--no-input",
                    "--no-warn-script-location", "--target", str(packages), "-r", str(ROOT / "requirements.txt"), PIP],
                   check=True)
    # Die .exe-Starter von pip zeigen auf den Build-Rechner und wären im kopierten Ordner kaputt.
    shutil.rmtree(packages / "bin", ignore_errors=True)

    step("ffmpeg übernehmen")
    ffmpeg = subprocess.run([str(python_dir / "python.exe"), "-c",
                             "import imageio_ffmpeg; print(imageio_ffmpeg.get_ffmpeg_exe())"],
                            capture_output=True, text=True, check=True).stdout.strip()
    # Verschieben statt kopieren spart rund 100 MB; die App verweist imageio-ffmpeg auf .tools.
    shutil.move(ffmpeg, tools_dir / "ffmpeg.exe")

    step("Getem.exe übersetzen")
    subprocess.run([str(CSC), "/nologo", "/target:winexe", "/optimize+", f"/out:{STAGING / 'Getem.exe'}",
                    f"/win32icon:{ROOT / 'ui' / 'getem.ico'}",
                    str(ROOT / "launcher" / "Getem.cs")], check=True)

    step(f"Programmteile in {TARGET} austauschen (Einstellungen und Downloads bleiben)")
    replace_program(STAGING, TARGET)
    files = [path for part in PROGRAM_PARTS for path in [TARGET / part, *(TARGET / part).rglob("*")]]
    size = sum(path.stat().st_size for path in files if path.is_file())

    step(f"Einzeldatei bauen: {SINGLE_FILE}")
    build_single_file(TARGET, SINGLE_WORK, SINGLE_FILE)
    print(f"\nFertig: {TARGET} ({size / 2**20:.0f} MB). Getem.exe startet die App.")
    print(f"Einzeldatei: {SINGLE_FILE} ({SINGLE_FILE.stat().st_size / 2**20:.0f} MB), entpackt sich beim ersten "
          "Start nach Getem-Daten daneben.")


if __name__ == "__main__":
    if sys.argv[1:] == ["--tools"]:
        # Entwicklungsfassung: Tor und wireproxy nach .tools, ohne den ganzen Build.
        install_tunnel_tools(ROOT / ".tools")
        print(f"Tor und wireproxy liegen in {ROOT / '.tools'}.")
    else:
        main()
