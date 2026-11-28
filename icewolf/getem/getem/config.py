"""Settings in config.json next to the app, so they travel with a copied folder."""
import json
import os
from pathlib import Path

QUALITIES = {"Best quality": None, "Up to 1080p": 1080, "Up to 720p": 720, "Up to 480p": 480}
FORMATS = ("MP4", "MKV", "MP3 (audio only)")
ROUTES = ("tor", "wireguard")
# us_access: Schalter „Über USA laden“; us_route: Tor (ohne Konto) oder die eigene WireGuard-Datei.
DEFAULTS = {"folder": "downloads", "quality": "Up to 1080p", "format": "MKV", "us_access": False, "us_route": "tor"}
CHECKS = {"quality": lambda value: value in QUALITIES, "format": lambda value: value in FORMATS,
          "folder": lambda value: isinstance(value, str) and value.strip() != "",
          "us_access": lambda value: isinstance(value, bool), "us_route": lambda value: value in ROUTES}


def _read(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def load(root):
    """Valid values from config.json, defaults for the rest; the folder comes back as an absolute path.
    Without config.json the old .cache/settings.json is taken over once."""
    root = Path(root)
    path = root / "config.json"
    stored = _read(path) if path.exists() else _read(root / ".cache" / "settings.json")
    settings = {key: stored[key] if key in stored and CHECKS[key](stored[key]) else default
                for key, default in DEFAULTS.items()}
    settings["folder"] = str((root / Path(settings["folder"]).expanduser()).resolve())
    if not path.exists() and stored:
        save(root, settings)
    return settings


def save(root, settings):
    """Write config.json atomically. A folder inside the app is stored relative, so it moves with the copy."""
    root = Path(root).resolve()
    data = {key: settings[key] for key in DEFAULTS}
    folder = Path(data["folder"]).expanduser().resolve()
    if folder.is_relative_to(root):
        data["folder"] = folder.relative_to(root).as_posix() or "."
    path = root / "config.json"
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temporary, path)
