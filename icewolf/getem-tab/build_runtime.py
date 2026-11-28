"""Icewolf Getem Edition: builds Getem's runtime folder for the installer and the portable version.

Started by build.ps1 with Getem's own embedded Python (already unpacked to <out>\\python and checked
by build.ps1: SHA256 + Python Software Foundation signature):

    <out>\\python\\python.exe build_runtime.py <getem source> <getem-tab folder> <out> <download cache>

Result (<out>), the same layout as Getem's own portable folder:
    python\\            embedded Python 3.12 + all packages (python\\Lib\\site-packages)
    .tools\\            ffmpeg.exe, deno.exe, tor\\ (Tor + country lists), wireproxy.exe
    getem\\             Getem's program (with the built interface in getem\\web)
    ui\\                Getem's icon
    README.md
    icewolf_server.py, server.py   Icewolf's tab mode (from icewolf\\getem-tab)

Every download is pinned: the tools by version and SHA256 (in Getem's build.py), the Python packages by
the SHA256 of each wheel (requirements-locked.txt, pip --require-hashes), proxy_tools by the SHA256 of
its source archive. Nothing unpinned is installed.

    python build_runtime.py --update-lock      rewrites requirements-locked.txt from PyPI (needs internet)
"""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import urllib.request

HERE = Path(__file__).resolve().parent
LOCK = HERE / "requirements-locked.txt"
# proxy_tools (needed by pywebview) only exists as a source archive on PyPI: one small pure-Python package.
PROXY_TOOLS = ("https://files.pythonhosted.org/packages/f2/cf/77d3e19b7fabd03895caca7857ef51e4c409e0ca6b37ee6e9f7daa50b642/"
               "proxy_tools-0.1.0.tar.gz", "ccb3751f529c047e2d8a58440d86b205303cf0fe8146f784d1cbcd94f0a28010", "0.1.0")
# pip itself (Getem updates yt-dlp with it); its hash is in requirements-locked.txt
PIP_WHEEL = ("https://files.pythonhosted.org/packages/c9/bc/b7db44f5f39f9d0494071bddae6880eb645970366d0a200022a1a93d57f5/"
             "pip-25.0.1-py3-none-any.whl", None, "pip==25.0.1")
# Program parts copied from Getem's source (nothing else: no tests, no frontend sources, no build scripts)
SOURCE_PARTS = ("getem", "ui", "README.md")
OVERLAY = ("icewolf_server.py", "server.py")


def step(text):
    print(f"[getem] {text}", flush=True)


def normalized(name):
    return re.sub(r"[-_.]+", "-", name).lower()


def pins(path):
    """name -> version of every 'name==version' line (extras like [default] are ignored)."""
    found = {}
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip()
        match = re.match(r"^([A-Za-z0-9_.-]+)(?:\[[^\]]*\])?==([^\s;]+)", line)
        if match:
            found[normalized(match[1])] = match[2]
    return found


def expected_pins(build):
    """What the lock file must contain: Getem's requirements.txt (without proxy_tools) plus Getem's pip."""
    wanted = pins(Path(build.ROOT) / "requirements.txt")
    wanted.pop("proxy-tools", None)
    name, version = build.PIP.split("==")
    wanted[normalized(name)] = version
    return wanted


def check_lock(build):
    wanted, locked = expected_pins(build), pins(LOCK)
    if wanted != locked:
        missing = sorted(f"{n}=={v}" for n, v in wanted.items() if locked.get(n) != v)
        extra = sorted(f"{n}=={v}" for n, v in locked.items() if wanted.get(n) != v)
        raise SystemExit("Getem's requirements.txt and icewolf\\getem-tab\\requirements-locked.txt do not match.\n"
                         f"  needed:  {', '.join(missing) or '-'}\n  locked:  {', '.join(extra) or '-'}\n"
                         "Run: python icewolf\\getem-tab\\build_runtime.py --update-lock")
    proxy = pins(Path(build.ROOT) / "requirements.txt").get("proxy-tools")
    if proxy and proxy != PROXY_TOOLS[2]:
        raise SystemExit(f"Getem needs proxy_tools {proxy}, build_runtime.py pins {PROXY_TOOLS[2]} (update PROXY_TOOLS).")


def update_lock(build):
    """Asks PyPI for the wheel hashes (Windows x64, Python 3.12) of the pinned versions."""
    good = re.compile(r"(none-any|cp312-cp312-win_amd64|abi3-win_amd64|py3-none-win_amd64|cp3\d+(\.cp3\d+)*-none-any)\.whl$")
    lines = [line for line in LOCK.read_text(encoding="utf-8").splitlines() if line.startswith("#")]
    for name, version in sorted(expected_pins(build).items(), key=lambda item: (item[0] == "pip", item[0])):
        with urllib.request.urlopen(f"https://pypi.org/pypi/{name}/{version}/json", timeout=60) as response:
            files = json.load(response)["urls"]
        hashes = [f["digests"]["sha256"] for f in files if f["packagetype"] == "bdist_wheel" and good.search(f["filename"])]
        if not hashes:
            raise SystemExit(f"{name}=={version} has no Windows wheel on PyPI - it needs its own handling like proxy_tools.")
        lines.append(f"{name}=={version} " + " ".join(f"--hash=sha256:{h}" for h in hashes))
    LOCK.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"{LOCK} updated ({len(lines)} lines).")


def install_packages(build, python, packages):
    if build.PIP != PIP_WHEEL[2]:
        raise SystemExit(f"Getem's build.py wants {build.PIP}, build_runtime.py has the wheel of {PIP_WHEEL[2]} (update PIP_WHEEL).")
    pip_wheel = build.fetch(PIP_WHEEL[0], pip_hash())
    # pip runs straight from its wheel; every package must match its hash, no dependency resolution
    # (the lock file lists all of them), wheels only - no code from source archives is run.
    # pip will not install pip itself when it runs this way, so it is left out here: pip is a plain
    # pure-Python wheel (already checked against its hash by fetch) and is unpacked directly below.
    others = packages.parent.parent.parent / "requirements-without-pip.txt"
    others.write_text("\n".join(line for line in LOCK.read_text(encoding="utf-8").splitlines()
                                if not line.startswith("pip==")) + "\n", encoding="utf-8")
    code = ("import runpy, sys; sys.path.insert(0, sys.argv[1]); sys.argv = ['pip'] + sys.argv[2:]; "
            "runpy.run_module('pip', run_name='__main__')")
    try:
        subprocess.run([str(python), "-c", code, str(pip_wheel), "install", "--no-deps", "--only-binary=:all:",
                        "--require-hashes", "--no-input", "--disable-pip-version-check", "--no-warn-script-location",
                        "--target", str(packages), "-r", str(others)], check=True)
    finally:
        others.unlink(missing_ok=True)
    shutil.rmtree(packages / "bin", ignore_errors=True)   # pip's .exe starters point to this build PC
    import zipfile
    with zipfile.ZipFile(pip_wheel) as wheel:
        for name in wheel.namelist():
            if name.startswith("/") or ".." in Path(name).parts or ":" in name:
                raise SystemExit(f"pip wheel: unsafe path {name}")
        wheel.extractall(packages)


def pip_hash():
    for line in LOCK.read_text(encoding="utf-8").splitlines():
        if line.startswith("pip=="):
            return re.search(r"sha256:([0-9a-f]{64})", line)[1]
    raise SystemExit("pip is missing in requirements-locked.txt")


def install_proxy_tools(build, packages):
    url, sha256, version = PROXY_TOOLS
    archive = build.fetch(url, sha256)
    prefix = f"proxy_tools-{version}/proxy_tools/"
    with tarfile.open(archive) as tar:
        members = [m for m in tar.getmembers() if m.name.startswith(prefix) and m.isfile() and m.name.endswith(".py")]
        if not members:
            raise SystemExit("proxy_tools: package files not found in the source archive.")
        for member in members:
            relative = member.name[len(prefix):]
            if ".." in Path(relative).parts:
                raise SystemExit(f"proxy_tools: unsafe path {member.name}")
            target = packages / "proxy_tools" / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            with tar.extractfile(member) as source, open(target, "wb") as out:
                shutil.copyfileobj(source, out)
    info = packages / f"proxy_tools-{version}.dist-info"
    info.mkdir(exist_ok=True)
    (info / "METADATA").write_text(f"Metadata-Version: 2.1\nName: proxy_tools\nVersion: {version}\n", encoding="utf-8")
    (info / "INSTALLER").write_text("icewolf-build\n", encoding="utf-8")


def main(source, overlay, out, downloads):
    os.environ["GETEM_DOWNLOADS"] = str(downloads)
    sys.path.insert(0, str(source))
    import build  # Getem's own build.py: pinned downloads (URL + SHA256) and the frontend build
    check_lock(build)

    python_dir = out / "python"
    python = python_dir / "python.exe"
    packages = python_dir / "Lib" / "site-packages"
    tools = out / ".tools"
    tag = "".join(build.PYTHON_VERSION.split(".")[:2])
    (python_dir / f"python{tag}._pth").write_text(build.PTH, encoding="ascii")

    step("Tools: Deno, Tor, wireproxy (pinned SHA256)")
    import zipfile
    with zipfile.ZipFile(build.fetch(*build.DENO_ZIP)) as archive:
        archive.extract("deno.exe", tools)
    build.install_tunnel_tools(tools)

    step("Python packages (pip --require-hashes)")
    install_packages(build, python, packages)
    install_proxy_tools(build, packages)

    step("ffmpeg (from imageio-ffmpeg) into .tools")
    found = sorted((packages / "imageio_ffmpeg" / "binaries").glob("ffmpeg*.exe"))
    if not found:
        raise SystemExit("ffmpeg not found in imageio-ffmpeg.")
    shutil.move(str(found[0]), tools / "ffmpeg.exe")   # Getem points imageio-ffmpeg to .tools (only one copy)

    step("Interface (frontend: npm ci + npm run build)")
    build.build_frontend()

    step("Getem program files")
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc")
    for part in SOURCE_PARTS:
        src = source / part
        if src.is_dir():
            shutil.copytree(src, out / part, ignore=ignore)
        else:
            shutil.copy2(src, out / part)
    for name in OVERLAY:
        shutil.copy2(overlay / name, out / name)
    if not (out / "getem" / "web" / "index.html").exists():
        raise SystemExit("The interface was not built (getem\\web\\index.html missing).")

    step("Check: Getem imports with its own Python")
    check = ("import sys; sys.path.insert(0, sys.argv[1]); import getem.app, yt_dlp, yt_dlp_ejs, curl_cffi, "
             "imageio_ffmpeg, webview, server; from yt_dlp.version import __version__; print('Getem imports fine, yt-dlp', __version__)")
    subprocess.run([str(python), "-I", "-B", "-c", check, str(out)], check=True, cwd=str(out))   # -B: no __pycache__ left in the package
    total = sum(f.stat().st_size for f in out.rglob("*") if f.is_file())
    step(f"Runtime ready: {out} ({total / 2**20:.0f} MB)")


if __name__ == "__main__":
    if sys.argv[1:2] == ["--update-lock"]:
        sys.path.insert(0, str(HERE.parent / "getem"))
        import build as getem_build
        update_lock(getem_build)
    elif len(sys.argv) == 5:
        main(*(Path(a).resolve() for a in sys.argv[1:]))
    else:
        raise SystemExit(__doc__)
