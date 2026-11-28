"""Window, download queue and settings. Run through Start.cmd on Windows."""
from collections import deque
from concurrent.futures import ThreadPoolExecutor
import contextlib
import hashlib
import itertools
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import threading
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
import urllib.request

from . import config, download_log, providers, tunnel, updater
from .providers import pluto as pluto_provider
from .config import FORMATS, QUALITIES

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / ".cache"
# Reihenfolge der Suchstatuszeile: die US-Anbieter zuerst.
SEARCH_PROVIDERS = ("tubi", "pluto", "ORF", "ARD", "ZDF", "3sat")
NO_WINDOW = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
EXE = ".exe" if os.name == "nt" else ""
# Die portable Fassung läuft fensterlos über pythonw.exe; Downloader-Prozesse nehmen das
# daneben liegende python.exe, damit ihre Ausgabe sicher über die Pipes kommt.
CONSOLE_PYTHON = Path(sys.executable).with_name("python" + EXE)
PYTHON = str(CONSOLE_PYTHON) if CONSOLE_PYTHON.exists() else sys.executable
# Gleichzeitige Verbindungen je Download. Viele Streaming-Server drosseln jede einzelne
# Verbindung; blockt eine Seite so viele, wird mit der nächsten Stufe neu angesetzt.
CONNECTIONS = (20, 8, 4)
BLOCKED = re.compile(r"HTTP Error (?:403|429|503)|Too Many Requests|fragment \d+ not found", re.I)
FILE_PREFIX = "GETEM_FILE:"
# Unterordner des Download-Ordners für Teile unfertiger Downloads; fertige Dateien schiebt yt-dlp eine Ebene höher.
PARTS_DIR = "Unfinished downloads"
# Was eine gespeicherte Download-Liste zum Fortsetzen braucht; Tempo, Restzeit usw. gelten nur für den Lauf.
STORED_FIELDS = ("url", "title", "show", "img", "page", "folder", "quality", "format", "status", "error")
RECENT_LIMIT = 20
# Seiten und Videoserver der Mediatheken: Sie laufen auch beim US-Zugang direkt, weil sie US-Zugriffe oft sperren.
BROADCASTERS = ("orf.at", "apa.at", "ard.de", "ardmediathek.de", "daserste.de", "tagesschau.de", "br.de", "hr.de",
                "mdr.de", "ndr.de", "rbb-online.de", "sr.de", "swr.de", "wdr.de", "kika.de", "zdf.de", "3sat.de",
                "arte.tv")
# Linkprüfung: über Tor dauert das Öffnen einer Seite samt Player-Rückfall deutlich länger.
PROBE_TIMEOUT, PROBE_TIMEOUT_US = 60, 180
FINISHED_FILE = re.compile(r"\[([^\]]+)\]\.(?:mkv|mp4|webm|mov|avi|m4v|ts|mp3)$", re.I)
# Gemeinsame Startoptionen jedes Downloader-Prozesses; cwd=ROOT, damit "-m getem.downloader" das Paket findet.
DOWNLOADER_RUN = {"cwd": ROOT, "text": True, "encoding": "utf-8", "errors": "replace", "creationflags": NO_WINDOW,
                  "env": {**os.environ, "PYTHONIOENCODING": "utf-8"}}
if (ROOT / ".tools" / ("ffmpeg" + EXE)).exists():
    # Der portable Ordner hat ffmpeg nur einmal (in .tools); so findet auch imageio-ffmpeg es dort.
    DOWNLOADER_RUN["env"]["IMAGEIO_FFMPEG_EXE"] = str(ROOT / ".tools" / ("ffmpeg" + EXE))


def validate_url(value):
    value = value.strip()
    parsed = urlsplit(value)
    host = (parsed.hostname or "").lower()
    # Accessing port also validates malformed/out-of-range port values.
    parsed.port
    if (parsed.scheme not in ("http", "https") or not host
            or parsed.username is not None or parsed.password is not None
            or any(char.isspace() or ord(char) < 32 for char in value)
            or "\\" in parsed.netloc):
        raise ValueError("Please paste a complete web link starting with https:// or http://.")
    return value


def parse_progress(line):
    fields = line.removeprefix("GETEM:").split("|", 2)
    match = re.search(r"([\d.]+)%", fields[0])
    percent = min(100, max(0, float(match[1]))) if match else None
    speed = fields[1].strip() if len(fields) > 1 else ""
    eta = fields[2].strip() if len(fields) > 2 else ""
    speed = speed if speed not in ("", "NA", "Unknown") else "estimating"
    eta = eta if eta not in ("", "NA", "Unknown") else "estimating"
    return percent, speed, eta


def format_args(fmt, height):
    if fmt == FORMATS[2]:
        return ["-f", "ba/b", "-x", "--audio-format", "mp3", "--audio-quality", "0"]
    limit = f"[height<={height}]" if height else ""
    # Deutsch zuerst (Standard-Tonspur im Player), Englisch als zweite Spur dazu;
    # ohne Deutsch die übliche Tonspur der Seite.
    german = f"bv{limit}+ba[language^=de]"
    selector = f"{german}+ba[language^=en]/{german}/bv{limit}+ba/b{limit}"
    # Mehrere Tonspuren brauchen --audio-multistreams. Daher nur reine Videoformate (bv)
    # mit Ton kombinieren: Ein Video mit eigenem Ton (bv*) bekäme sonst eine zweite Spur dazu.
    if height:
        # The quality setting is a ceiling; without anything below it, take the smallest version.
        selector += "/wv+ba/w"
    common = ["-f", selector, "--audio-multistreams", "--sub-langs", "en,de,hr", "--convert-subs", "srt"]
    if fmt == "MKV":
        # Untertitel in die Datei, ohne lose .srt (--embed-subs ohne --write-subs löscht sie).
        # Keine Spur als Standard, sonst blenden Player sie ungefragt ein.
        return [*common, "--embed-subs", "--merge-output-format", "mkv", "--remux-video", "mkv",
                "--postprocessor-args", "EmbedSubtitle+ffmpeg_o:-disposition:s 0 -default_mode passthrough"]
    # MP4 exists for compatibility, so prefer codecs every player handles. Viele Player zeigen
    # in MP4 eingebettete Untertitel nicht an, darum bleiben sie dort als .srt daneben.
    return [*common, "--write-subs", "-S", "res,vcodec:h264,acodec:aac", "--merge-output-format", "mp4/mkv"]


class NeedsUs(Exception):
    """Only reachable through the US route, which is switched off; the page says how to turn it on."""


def uses_us_route(url):
    """Whether a link goes through the US route when it is on; the public broadcasters stay direct."""
    host = (urlsplit(url).hostname or "").lower()
    return not any(host == domain or host.endswith("." + domain) for domain in BROADCASTERS)


def command(url, probe=False, folder=None, quality="Best quality", fmt="MP4", connections=CONNECTIONS[0], parts=None,
            proxy=None):
    # Ein Downloader für alles; welcher Extractor die Seite übernimmt, entscheidet yt-dlp.
    # Über den US-Zugang (Tor) antworten Server langsamer, daher dann die längere Wartezeit.
    args = [PYTHON, "-m", "getem.downloader", "--ignore-config", "--no-playlist",
            "--no-colors", "--newline", "--socket-timeout", "60" if proxy else "20", "--retries", "3"]
    if proxy:
        # socks5h: auch die Namensauflösung läuft durch den Tunnel.
        args += ["--proxy", proxy]
    tools_dir = ROOT / ".tools"
    deno = tools_dir / ("deno" + EXE)
    if deno.exists():
        # Mitgelieferte JavaScript-Laufzeit, damit z. B. YouTube-Formate ohne Installation gehen.
        args += ["--js-runtimes", f"deno:{deno}"]
    elif shutil.which("node"):
        args += ["--js-runtimes", "node"]
    if probe:
        # Sammlungen (Staffeln, Playlists) nur auflisten, nicht jede Folge einzeln auflösen.
        return args + ["--dump-single-json", "--skip-download", "--flat-playlist", "--", url]
    ffmpeg = tools_dir / ("ffmpeg" + EXE)
    if not ffmpeg.exists():
        # Nur in der Entwicklungsfassung; der portable Ordner bringt ffmpeg schon in .tools mit.
        import imageio_ffmpeg
        tools_dir.mkdir(exist_ok=True)
        shutil.copy2(imageio_ffmpeg.get_ffmpeg_exe(), ffmpeg)
    if parts:
        # Teile, .part und .ytdl liegen im Zwischenordner; erst die fertige Datei wandert nach -P.
        args += ["-P", f"temp:{parts}"]
    if fmt != FORMATS[2]:
        # Videos ohne TikTok-Wasserzeichen; reiner Ton darf aus der markierten Kopie kommen.
        args += ["--extractor-args", "tiktok:watermark=skip"]
    return args + ["--ffmpeg-location", str(ffmpeg), *format_args(fmt, QUALITIES[quality]),
                   "--windows-filenames", "--trim-filenames", "180",
                   "--concurrent-fragments", str(connections), "--abort-on-unavailable-fragments",
                   # Streaming-Server melden einzelne Schnipsel kurz als fehlend (404/502);
                   # wachsende Pausen überbrücken das, statt zehnmal sofort aufzugeben.
                   "--retry-sleep", "fragment:exp=1:30",
                   "--progress-delta", "0.5",
                   "--progress-template", "download:GETEM:%(progress._percent_str)s|%(progress._speed_str)s|%(progress._eta_str)s",
                   # Fertiger Dateipfad für „Abspielen“/„Im Ordner zeigen“; --no-quiet, weil --print sonst
                   # die übrige Ausgabe (Fortschritt, Fehler) abschaltet.
                   "--no-quiet", "--print", f"after_move:{FILE_PREFIX}%(filepath)s",
                   "-P", str(folder), "-o", "%(title)s [%(id)s].%(ext)s", "--", url]


def episode_name(title, series):
    """An episode's own name. Titles that only repeat the series and code ("Serie S01E02")
    become empty; the view then shows "Folge 2" instead of the same words in every row."""
    title = (title or "").strip()
    if series and title.startswith(series):
        title = title[len(series):].strip(" -–:·")
    return "" if re.fullmatch(r"(?:S\d+\s*E\d+)?", title, re.I) else title


def collection(url, info):
    """A series or playlist link as seasons of episodes, for the same selection view as search."""
    entries = [entry for entry in info.get("entries") or [] if isinstance(entry, dict)]
    numbered = any(entry.get("season_number") for entry in entries)
    rows = [{"url": entry.get("url") or entry.get("webpage_url"), "id": entry.get("id"),
             "title": episode_name(entry.get("title"), info.get("title")), "season": entry.get("season_number"),
             # Ohne Staffeln bleibt die Reihenfolge der Seite erhalten.
             "number": entry.get("episode_number") if numbered else index,
             "dur": entry.get("duration"), "desc": entry.get("description") or "", "img": None}
            for index, entry in enumerate(entries, 1)]
    seasons = providers.group_episodes(rows)
    if not seasons:
        return {"error": "This collection has no downloadable episodes."}
    # Nennt der Link eine Staffel („staffel-2“, „season-2“), ist sie gleich aufgeklappt.
    wanted = re.search(r"(?:staffel|season)[-_ ]?(\d+)", url, re.I)
    opened = next((index for index, season in enumerate(seasons)
                   if wanted and season["number"] == int(wanted[1])), 0)
    image = info.get("thumbnail")
    return {"collection": {"url": url, "title": info.get("title") or urlsplit(url).hostname, "seasons": seasons,
                           "open": opened, "img": image if providers.web_url(image) else None, **details(info),
                           "notice": "Each episode is checked for availability when it downloads."}}


def details(info):
    """Description and year of a video or collection, as plain text for the Getem page."""
    year = info.get("release_year") or (str(info.get("upload_date") or "")[:4] or None)
    return {"desc": providers.plain_text(info.get("description") or ""),
            "year": int(year) if str(year or "").isdigit() else None}


def error_text(lines):
    """Turn the yt-dlp error that caused the failure into a sentence that fits one queue row."""
    status = download_log.missing_part_cause(lines)
    if status and status not in ("401", "403", "429"):
        kind = "server error" if status.startswith("5") else "error"
        return f"The site does not deliver part of the video ({kind} {status}). Please try again later."
    # Bei 401/403/429 eines Teilstücks greift unten der passende Text statt der Folgemeldung.
    last = (f"HTTP Error {status}" if status else download_log.last_error(lines)) or next(
        (line for line in reversed(lines) if not line.startswith("ERROR")), "Download failed.")
    lowered = last.lower()
    if "drm" in lowered:
        return "DRM-protected, no unprotected stream available."
    if "unsupported url" in lowered:
        return "No supported video on this page."
    if any(term in lowered for term in ("sign in", "log in", "login required", "authentication required", "http error 401")):
        return "Sign-in required. This link is not available without signing in."
    if any(term in lowered for term in ("http error 403", "http error 429", "captcha", "not a bot")):
        return "The website blocks access or limits requests. Please try again later."
    if any(term in lowered for term in ("timed out", "timeout", "getaddrinfo failed", "name resolution", "unable to download webpage", "connection refused")):
        return "Website not reachable. Please check your connection and try again."
    if "geo restricted" in lowered or "not available in your country" in lowered:
        return "Not available in this region."
    if any(term in lowered for term in ("http error 404", "video unavailable", "video has been removed")):
        return "Video no longer available or link not found."
    if any(term in lowered for term in ("no video formats", "requested format is not available", "no media found")):
        return "No suitable unprotected stream found."
    return safe_download_log(last)[:160]


def reveal_command(path):
    """Explorer command line that selects ``path``.

    Explorer parses its own command line: only the path may be quoted. A list argument would let
    Python quote "/select,…" as a whole (spaces in the name), and Explorer then opens Documents."""
    return f'explorer /select,"{path}"'


def safe_download_log(line):
    # Download tools can include signed manifest URLs in warnings. Preserve the
    # useful host/path but never expose the query credentials in the UI log.
    return re.sub(r"(https?://[^\s?]+)\?[^\s]+", r"\1?[redacted]", line)


def finished_ids(folder):
    """IDs of completed downloads. Partial files never end in ``[id].ext``."""
    try:
        names = os.listdir(folder)
    except OSError:
        return []
    return sorted({match[1] for match in map(FINISHED_FILE.search, names) if match})


def parts_folder(item):
    """Zwischenordner eines Eintrags; derselbe Link mit denselben Einstellungen findet beim Fortsetzen dieselben Teile."""
    key = hashlib.sha1(f"{item['url']}\n{item['format']}\n{item['quality']}".encode()).hexdigest()[:12]
    return Path(item["folder"]).expanduser() / PARTS_DIR / key


def has_parts(item):
    try:
        return any(parts_folder(item).iterdir())
    except OSError:
        return False


def stored_item(raw):
    """One entry of the saved download list, checked; None if it is unusable."""
    if not isinstance(raw, dict):
        return None
    try:
        url = validate_url(str(raw.get("url", "")))
    except ValueError:
        return None
    text = {key: raw[key].strip() if isinstance(raw.get(key), str) else "" for key in STORED_FIELDS}
    if (raw.get("quality") not in QUALITIES or raw.get("format") not in FORMATS or not text["folder"]
            or raw.get("status") not in ("wait", "run", "failed", "cancelled")):
        return None
    # Was beim Schließen lief oder wartete, startet nie von selbst neu.
    status = "failed" if raw["status"] == "failed" else "cancelled"
    return {"url": url, "title": text["title"] or url, "show": text["show"],
            "img": text["img"] if providers.web_url(text["img"]) else None,
            "page": text["page"] if providers.web_url(text["page"]) else None, "folder": text["folder"],
            "quality": raw["quality"], "format": raw["format"], "status": status,
            "error": text["error"][:300] if status == "failed" else ""}


class DownloadQueue:
    """Runs one download at a time. A cancelled or failed item never stops the next one.

    With ``store`` the unfinished items survive a restart (written on every status change)."""

    def __init__(self, build_command=command, gate=None, store=None):
        self.build_command = build_command
        self.gate = gate or updater.ToolGate()
        self.store = Path(store) if store else None
        self.lock = threading.Lock()
        self.wake = threading.Condition(self.lock)
        self.ids = itertools.count(1)
        self.process = None
        self.current = None
        self.stopping = False
        self.log = deque(maxlen=200)
        self.items = self._load()
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def _new_item(self, entry, **fields):
        return {"id": next(self.ids), "url": entry["url"], "title": entry.get("title") or entry["url"],
                "show": entry.get("show") or "", "img": entry.get("img"), "page": entry.get("page"),
                "folder": str(entry["folder"]), "quality": entry["quality"], "format": entry["format"],
                "status": "wait", "pct": None, "speed": "", "eta": "", "note": "", "error": "", "file": "",
                "parts": False, "cancel": False, "removed": False, **fields}

    def _load(self):
        if self.store is None or not self.store.exists():
            return []
        try:
            stored = json.loads(self.store.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            self.log.append(f"Saved download list could not be read, starting empty: {exc}")
            return []
        items = []
        for raw in stored if isinstance(stored, list) else [stored]:
            entry = stored_item(raw)
            if entry is None:
                name = (raw.get("title") or raw.get("url")) if isinstance(raw, dict) else None
                self.log.append(f"Skipped a saved download with invalid details: {str(name or raw)[:120]}")
                continue
            item = self._new_item(entry, status=entry["status"], error=entry["error"])
            item["parts"] = has_parts(item)
            items.append(item)
        return items

    def _save(self):
        """Writes the unfinished items; call with ``self.lock`` held."""
        if self.store is None:
            return
        data = [{key: item[key] for key in STORED_FIELDS} for item in self.items if item["status"] != "done"]
        try:
            self.store.parent.mkdir(parents=True, exist_ok=True)
            temp = self.store.with_suffix(".tmp")
            temp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            # Erst komplett schreiben, dann tauschen: ein Absturz mittendrin lässt die alte Liste stehen.
            temp.replace(self.store)
        except OSError as exc:
            self.log.append(f"Download list could not be saved: {exc}")

    def add(self, entry, folder, quality, fmt="MP4"):
        with self.wake:
            item = self._new_item({**entry, "folder": folder, "quality": quality, "format": fmt})
            self.items.append(item)
            self._save()
            self.wake.notify_all()
            return item["id"]

    def update(self, item_id, **fields):
        with self.lock:
            for item in self.items:
                if item["id"] == item_id:
                    item.update(fields)

    def snapshot(self):
        with self.lock:
            return {"items": [{key: value for key, value in item.items() if key not in ("cancel", "removed")}
                              for item in self.items],
                    "log": list(self.log)}

    def cancel(self, item_id):
        """Waiting items stay as cancelled; the running item stops and the next one starts. Parts are kept."""
        with self.lock:
            item = next((i for i in self.items if i["id"] == item_id), None)
            if item is None:
                return
            if item["status"] == "wait":
                item.update(status="cancelled", parts=has_parts(item))
                self._save()
                return
            if item["status"] != "run":
                return
            item["cancel"] = True
            process = self.process if self.current is item else None
        self.kill(process)

    def cancel_all(self):
        with self.lock:
            for item in self.items:
                if item["status"] == "wait":
                    item.update(status="cancelled", parts=has_parts(item))
            self._save()
            process = None
            if self.current is not None:
                self.current["cancel"] = True
                process = self.process
        self.kill(process)

    def retry(self, item_id):
        with self.wake:
            for item in self.items:
                if item["id"] == item_id and item["status"] in ("failed", "cancelled"):
                    item.update(status="wait", pct=None, speed="", eta="", note="", error="", cancel=False)
                    self._save()
                    self.wake.notify_all()

    def clear_finished(self):
        with self.lock:
            self.items = [item for item in self.items if item["status"] != "done"]

    def remove(self, item_id):
        """Takes the item off the list and deletes its parts for good; a running item is stopped first."""
        with self.lock:
            item = next((i for i in self.items if i["id"] == item_id), None)
            if item is None:
                return
            self.items.remove(item)
            self._save()
            running = item is self.current
            process = self.process if running else None
            if running:
                # Gelöscht wird erst, wenn yt-dlp beendet ist und die Dateien freigibt (siehe run).
                item.update(cancel=True, removed=True)
        if running:
            self.kill(process)
        else:
            self.delete_parts(item)

    def delete_parts(self, item):
        folder = parts_folder(item)
        if folder.exists():
            try:
                shutil.rmtree(folder)
            except OSError as exc:
                with self.lock:
                    self.log.append(f"Could not delete the parts folder of “{item['title']}”: {exc}")
                return
        # Der gemeinsame Ordner verschwindet mit dem letzten unfertigen Download; ist er nicht leer, bleibt er.
        with contextlib.suppress(OSError):
            folder.parent.rmdir()

    def shutdown(self):
        with self.wake:
            self.stopping = True
            self.wake.notify_all()
        self.cancel_all()

    @staticmethod
    def kill(process):
        if process and process.poll() is None:
            if os.name == "nt":
                subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"],
                               capture_output=True, creationflags=NO_WINDOW)
            else:
                process.terminate()

    def run(self):
        while True:
            with self.wake:
                while not self.stopping and not any(i["status"] == "wait" for i in self.items):
                    self.wake.wait()
                if self.stopping:
                    return
            # Während eines yt-dlp-Updates wartet der nächste Download hier.
            with self.gate.use():
                with self.wake:
                    item = next((i for i in self.items if i["status"] == "wait"), None)
                    if item is None or self.stopping:
                        continue
                    item["status"] = "run"
                    self.current = item
                    self.log.append(f"Start: {item['title']}")
                    self._save()
                try:
                    ok, lines = self.download(item)
                except Exception as exc:
                    ok, lines = False, [str(exc)]
                with self.lock:
                    self.process = None
                    self.current = None
                    if item["cancel"]:
                        item["status"] = "cancelled"
                    elif ok:
                        item.update(status="done", pct=100)
                    else:
                        item.update(status="failed", error=error_text(lines))
                    item.update(speed="", eta="", note="", parts=item["status"] != "done" and has_parts(item))
                    self._save()
                    reason = f" – {item['error']}" if item["status"] == "failed" else ""
                    self.log.append({"cancelled": "Cancelled", "done": "Done", "failed": "Failed"}[item["status"]]
                                    + f": {item['title']}{reason}")
                if ok or item["removed"]:
                    self.delete_parts(item)

    def download(self, item):
        folder = Path(item["folder"]).expanduser().resolve()
        folder.mkdir(parents=True, exist_ok=True)
        previous = None
        for step, connections in enumerate(CONNECTIONS):
            ok, lines = self._download_once(item, folder, connections)
            if ok or item["cancel"] or step == len(CONNECTIONS) - 1 or not any(map(BLOCKED.search, lines[-30:])):
                return ok, lines
            # Fehlt mit weniger Verbindungen wieder dasselbe Teil mit demselben Fehler, liefert der Server es
            # schlicht nicht – weitere Stufen wären nur Warten. Wechselnde Teile heißen Drosselung: weiter zurückfallen.
            failure = download_log.fragment_failure(lines)
            if failure and failure[0] is not None and failure == previous:
                with self.lock:
                    self.log.append(f"Part {failure[0]} is still missing with {connections} connections – stopping")
                return ok, lines
            previous = failure
            # Bereits geladene Teile bleiben liegen; yt-dlp setzt beim neuen Versuch dort an.
            fewer = CONNECTIONS[step + 1]
            with self.lock:
                item["note"] = f"Site is throttling, continuing with {fewer} connections"
                self.log.append(f"Site blocks {connections} connections, retrying with {fewer}: {item['title']}")

    def _download_once(self, item, folder, connections):
        args = self.build_command(item["url"], False, folder, item["quality"], item["format"], connections,
                                  parts_folder(item))
        process = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, **DOWNLOADER_RUN)
        with self.lock:
            self.process = process
            cancelled = item["cancel"]
        if cancelled:
            self.kill(process)
        lines = []
        summary = download_log.LogSummary()
        try:
            for line in process.stdout:
                line = safe_download_log(line.strip())
                if line.startswith(FILE_PREFIX):
                    with self.lock:
                        item["file"] = line.removeprefix(FILE_PREFIX).strip()
                elif line.startswith("GETEM:"):
                    percent, speed, eta = parse_progress(line)
                    shown = [] if percent is None else summary.progress(percent)
                    with self.lock:
                        item.update(speed=speed, eta=eta, note="", **({} if percent is None else {"pct": percent}))
                        self.log.extend(shown)
                elif line:
                    lines.append(line)
                    shown = summary.line(line)
                    with self.lock:
                        self.log.extend(entry[:300] for entry in shown)
                        if line.startswith("[Merger]"):
                            item["note"] = "Merging"
            ok = process.wait() == 0
            with self.lock:
                self.log.extend(summary.flush())
            return ok, lines
        finally:
            process.stdout.close()


class Api:
    """Methods the page calls through pywebview. Attributes stay private so pywebview ignores them."""

    def __init__(self):
        self._window = None
        self._events = deque()
        self._settings = config.load(ROOT)
        pluto_provider.US_CATALOG_FILE = CACHE / "pluto-us.json"
        self._us_refresh = threading.Lock()  # höchstens ein Auffrischen des US-Pluto-Katalogs zur Zeit
        # Vor der Warteschlange: deren erster Download fragt schon nach dem Weg.
        self._tunnel = tunnel.Tunnel(CACHE / "tunnel", ROOT / ".tools", on_change=self._tunnel_changed)
        self._gate = updater.ToolGate()
        self._queue = DownloadQueue(build_command=self._download_command, gate=self._gate,
                                    store=CACHE / "downloads.json")
        self._ytdlp = {"state": "checking", "installed": updater.installed_version(), "latest": None, "message": ""}
        self._ytdlp_lock = threading.Lock()
        self._ytdlp_extra = []  # passende Zusatzpakete der neuen Version, z. B. yt-dlp-ejs==0.8.0
        self._pool = ThreadPoolExecutor(8)
        self._thumb_pool = ThreadPoolExecutor(5)
        self._thumbs = self._read_json("thumbs.json")
        self._thumbs_lock = threading.Lock()
        self._pending = set()
        # Zuletzt, weil _tunnel_changed den Pool braucht; mit US-Zugang holt es den Pluto-Katalog, sobald der Tunnel steht.
        if self._settings["us_access"]:
            self._tunnel.start(self._route())
        else:
            self._pool.submit(self._warm_pluto)
        # Zuletzt eingefügte Links liegen im App-Ordner (.cache), damit sie mit dem portablen Ordner wandern.
        stored = self._read_json("recent.json")
        self._recent = [item for item in stored if isinstance(item, dict) and providers.web_url(item.get("url"))][
            :RECENT_LIMIT] if isinstance(stored, list) else []
        self._recent_lock = threading.Lock()

    @staticmethod
    def _read_json(name):
        try:
            return json.loads((CACHE / name).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    @staticmethod
    def _write_json(name, data):
        CACHE.mkdir(exist_ok=True)
        (CACHE / name).write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    def _save(self, **changes):
        self._settings.update(changes)
        config.save(ROOT, self._settings)
        return self.settings()

    def settings(self):
        return {**self._settings, "qualities": list(QUALITIES), "formats": list(FORMATS), "providers": list(SEARCH_PROVIDERS),
                "tunnel": self._tunnel.status(), "wireguard": self._tunnel.wireguard_file.exists()}

    # --- US-Zugang -------------------------------------------------------------------------------------

    def _route(self):
        """Tor, unless a WireGuard file is stored and chosen."""
        wanted = self._settings["us_route"]
        return wanted if wanted == "tor" or self._tunnel.wireguard_file.exists() else "tor"

    def _tunnel_changed(self, status):
        self._events.append({"type": "tunnel", **status})
        if status["state"] in ("ready", "off"):
            # Neuer Weg, anderer Pluto-Katalog (US oder regional): schon vor der nächsten Suche holen.
            self._pool.submit(self._warm_pluto)

    def _proxies(self, url=None, wait=90):
        """(socks, http) of the US route for this request, or None when it goes direct.
        With the switch on but no tunnel this raises TunnelError: Getem never falls back to direct."""
        if not self._settings["us_access"] or (url is not None and not uses_us_route(url)):
            return None
        if url is not None and self._pluto_in_region(url):
            return None  # Pluto-Folge, die es auch regional gibt: direkt ist deutlich schneller als Tor
        return self._tunnel.proxies(wait=wait)

    @staticmethod
    def _pluto_in_region(url):
        """Whether a Pluto episode link belongs to a series of the regional (direct) catalogue."""
        if "pluto.tv" not in (urlsplit(url).hostname or ""):
            return False
        sid = pluto_provider.series_id(url)
        if not sid:
            return False
        try:
            shows, _ = providers.client_for("pluto").catalog()
        except Exception:
            return False  # unbekannt: dann über den US-Zugang, der kann beide
        return any(show["id"] == sid for show in shows)

    def set_us_access(self, on):
        """The switch: on starts the chosen route in the background, off goes back to direct at once."""
        on = bool(on)
        self._save(us_access=on)
        if on:
            self._tunnel.start(self._route())
        else:
            self._tunnel.stop()
        return self.settings()

    def set_us_route(self, route):
        """Switch between Tor and the stored WireGuard file; a running tunnel switches over."""
        if route not in tunnel.ROUTES or (route == "wireguard" and not self._tunnel.wireguard_file.exists()):
            return self.settings()
        self._save(us_route=route)
        if self._settings["us_access"]:
            self._tunnel.start(route)
        return self.settings()

    def set_wireguard(self, text):
        """Store a WireGuard file (its text, as dropped or picked in the page) and use it.
        Only Getem's data folder keeps it; its keys never go into events, logs or errors."""
        try:
            checked = tunnel.check_wireguard(text)
        except ValueError as exc:
            return {**self.settings(), "wireguard_error": str(exc)}
        self._tunnel.data_dir.mkdir(parents=True, exist_ok=True)
        temporary = self._tunnel.wireguard_file.with_suffix(".tmp")
        temporary.write_text(checked, encoding="utf-8")
        temporary.replace(self._tunnel.wireguard_file)
        return self.set_us_route("wireguard")

    def remove_wireguard(self):
        self._tunnel.wireguard_file.unlink(missing_ok=True)
        restart = self._settings["us_access"] and self._settings["us_route"] == "wireguard"
        self._save(us_route="tor")
        if restart:
            self._tunnel.start("tor")
        return self.settings()

    def _client(self, provider, show=None):
        """Provider client plus whether it goes through the US route. Pluto goes direct unless the
        series exists only in the US catalogue (``us_only``); that one needs the switch on."""
        if provider == "pluto" and not (show or {}).get("us_only"):
            return providers.client_for("pluto"), False
        if provider == "pluto" and not self._settings["us_access"]:
            raise NeedsUs("Pluto only offers this series in the USA. Turn on “USA” at the top right.")
        proxies = self._proxies() if provider in providers.US_PROVIDERS else None
        request = providers.proxied_request(proxies[1]) if proxies else None
        return providers.client_for(provider, request), proxies is not None

    def _with_fresh_exit(self, routed, call):
        """Run ``call``; if a request through Tor is refused or hangs, take a new US exit and try once more.
        Tor exits change; one a provider blocks right now is no reason to give up."""
        try:
            return call()
        except (HTTPError, URLError, TimeoutError) as exc:
            blocked = not isinstance(exc, HTTPError) or exc.code in (403, 429, 503)
            if not (routed and blocked and self._tunnel.renew()):
                raise
        return call()

    def _pluto_search(self, query):
        """Your region's catalogue (direct, fast); with the switch on also the series only the US catalogue
        has, marked "nur USA". The US catalogue Getem last stored answers at once and is refreshed in the
        background, so the search never waits a minute for Tor."""
        regional_shows, limited = providers.client_for("pluto").catalog()
        regional_ids = {show["id"] for show in regional_shows}
        regional_titles = {providers.normalized(show["title"]) for show in regional_shows}
        notice = "Series from the Pluto TV on-demand catalogue; no live channels."
        us_shows = []
        if self._settings["us_access"]:
            cached = pluto_provider.CATALOG.get("us")
            fresh = cached and time.monotonic() - cached[0] < pluto_provider.CATALOG_TTL
            us_shows = cached[1][0] if fresh else pluto_provider.stored_us_shows()
            if not us_shows:
                # Noch nie geladen: diesmal warten (die Suche zeigt „sucht …“), statt still nichts zu liefern.
                try:
                    us_shows = self._client("pluto", {"us_only": True})[0].catalog()[0]
                except Exception as exc:
                    notice += f" US series not reachable right now ({providers.friendly_error(exc, tunnel=True)})"
            elif not fresh and self._us_refresh.acquire(blocking=False):
                # Ein Auffrischen zur Zeit; die nächste Suche hat den neuen Stand.
                self._pool.submit(self._refresh_us_pluto)
        only_us = [{**show, "us_only": True} for show in pluto_provider.matching(us_shows, query)
                   if show["id"] not in regional_ids and providers.normalized(show["title"]) not in regional_titles]
        if limited:
            notice += " Pluto limits catalogue lists; some series may be missing."
        found = pluto_provider.matching(regional_shows, query) + only_us
        return {"shows": providers.sort_shows(found, query), "notice": notice}

    def _provider_error(self, event, provider, exc, routed):
        """Error text for a search or episode list; Tubi refusing a direct request means: needs the US route."""
        if isinstance(exc, NeedsUs):
            event.update(error=str(exc), needs_us=True)
        elif provider == "tubi" and not routed and isinstance(exc, (HTTPError, URLError, TimeoutError)):
            event.update(error="Tubi can only be reached from the USA. Turn on “USA” at the top right.", needs_us=True)
        else:
            event.update(error=providers.friendly_error(exc, tunnel=routed))

    def _refresh_us_pluto(self):
        try:
            self._client("pluto", {"us_only": True})[0].catalog()
        except Exception:
            pass  # Bleibt der gemerkte Stand; die nächste Suche versucht es erneut.
        finally:
            self._us_refresh.release()

    def _warm_pluto(self):
        """Load the Pluto catalogues in the background (regional always, US with the switch on), so the
        next search is instant."""
        for show in (None, {"us_only": True}) if self._settings["us_access"] else (None,):
            try:
                self._client("pluto", show)[0].catalog()
            except Exception:
                pass  # Die Suche lädt dann selbst und meldet den Fehler dort.

    def _download_command(self, url, probe=False, folder=None, quality="Best quality", fmt="MP4",
                          connections=CONNECTIONS[0], parts=None):
        proxies = self._proxies(url)
        return command(url, probe, folder, quality, fmt, connections, parts, proxy=proxies[0] if proxies else None)

    def poll(self):
        events = []
        while self._events:
            events.append(self._events.popleft())
        return {"events": events, "queue": self._queue.snapshot()}

    def search(self, token, query):
        query = str(query).strip()
        for provider in SEARCH_PROVIDERS:
            self._pool.submit(self._search_one, token, provider, query)
        return True

    def search_provider(self, token, provider, query):
        """One provider on its own, so the new view can retry a single failed source."""
        if provider not in SEARCH_PROVIDERS:
            return False
        self._pool.submit(self._search_one, token, provider, str(query).strip())
        return True

    def _search_one(self, token, provider, query):
        event = {"type": "provider", "token": token, "provider": provider}
        routed = False
        try:
            if provider == "pluto":
                event.update(self._pluto_search(query))
            else:
                client, routed = self._client(provider)
                event.update(self._with_fresh_exit(routed, lambda: client.search(query)))
        except Exception as exc:
            self._provider_error(event, provider, exc, routed)
        self._events.append(event)

    def load_show(self, token, show):
        self._pool.submit(self._load_show, token, show)
        return True

    def _load_show(self, token, show):
        event = {"type": "show", "token": token}
        routed = False
        try:
            client, routed = self._client(show["provider"], show)
            event["data"] = self._with_fresh_exit(routed, lambda: client.episodes(show))
        except Exception as exc:
            self._provider_error(event, show.get("provider"), exc, routed)
        self._events.append(event)

    def thumbnail(self, page):
        """Reply through poll(), so results never hold up the list."""
        with self._thumbs_lock:
            if page in self._thumbs:
                self._events.append({"type": "thumb", "page": page, "image": self._thumbs[page]})
            elif page not in self._pending:
                self._pending.add(page)
                self._thumb_pool.submit(self._load_thumbnail, page)
        return True

    def _load_thumbnail(self, page):
        try:
            image = providers.page_image(page)
        except Exception:
            image = None
        with self._thumbs_lock:
            self._pending.discard(page)
            if image:
                self._thumbs[page] = image
                self._write_json("thumbs.json", self._thumbs)
        self._events.append({"type": "thumb", "page": page, "image": image})

    def _target(self):
        return self._settings["folder"], self._settings["quality"], self._settings["format"]

    def have(self):
        return finished_ids(self._settings["folder"])

    def enqueue(self, entries):
        added = 0
        for entry in entries:
            try:
                entry["url"] = validate_url(entry["url"])
            except (KeyError, ValueError, AttributeError):
                continue
            self._queue.add(entry, *self._target())
            added += 1
        return added

    def _probe(self, url):
        """Check extraction without downloading; retain the original URL for fresh streams."""
        try:
            proxies = self._proxies(url)
        except tunnel.TunnelError as exc:
            return {"error": str(exc)}
        try:
            with self._gate.use():
                result = subprocess.run(command(url, probe=True, proxy=proxies[0] if proxies else None),
                                        capture_output=True, timeout=PROBE_TIMEOUT_US if proxies else PROBE_TIMEOUT,
                                        **DOWNLOADER_RUN)
            if result.returncode:
                return {"error": error_text(result.stderr.splitlines() or result.stdout.splitlines())}
            info = json.loads(next(line for line in result.stdout.splitlines() if line.startswith("{")))
            if not isinstance(info, dict):
                raise ValueError("Invalid metadata")
        except subprocess.TimeoutExpired:
            return {"error": "Checking the link takes too long. Please try again."}
        except OSError:
            return {"error": "The link check could not be started. Please restart Getem."}
        except (StopIteration, ValueError, subprocess.SubprocessError):
            return {"error": "No valid video information received. Please try again."}
        if info.get("_type") in ("playlist", "multi_video"):
            return collection(url, info)
        if info.get("has_drm"):
            return {"error": "DRM-protected, no unprotected stream available."}
        if not info.get("url") and not any(f.get("url") and not f.get("has_drm") for f in info.get("formats") or []):
            return {"error": "No suitable unprotected stream found."}
        image = info.get("thumbnail")
        return {"url": url, "title": info.get("title") or urlsplit(url).hostname,
                "img": image if providers.web_url(image) else None, **details(info),
                "id": str(info["id"]) if info.get("id") is not None else None, "dur": info.get("duration")}

    def check_link(self, token, url):
        """Recognise one pasted link in the background; the answer comes through poll()."""
        try:
            url = validate_url(str(url))
            if "*" in urlsplit(url).path:
                raise ValueError("Please use single video links, no wildcards.")
        except ValueError as exc:
            self._events.append({"type": "link", "token": token, "error": str(exc)})
            return True
        self._pool.submit(self._check_link, token, url)
        return True

    def _check_link(self, token, url):
        result = self._probe(url)
        if "error" not in result:
            self._fill_from_page(url, result.get("collection") or result)
            found = result.get("collection") or result
            episodes = sum(len(season["episodes"]) for season in found.get("seasons", []))
            self._remember({"url": url, "title": found["title"], "kind": "collection" if "collection" in result else "video",
                            "id": found.get("id"), "episodes": episodes})
        self._events.append({"type": "link", "token": token, **result})

    def _fill_from_page(self, url, found):
        """Image or description yt-dlp did not report: take the page's own preview tags (og:image,
        og:description). Same route as the link check (US access for non-broadcasters); best effort."""
        if found.get("img") and found.get("desc"):
            return
        try:
            proxies = self._proxies(url, wait=0)
            opener = (urllib.request.build_opener(urllib.request.ProxyHandler(
                {"http": proxies[1], "https": proxies[1]})).open if proxies else urllib.request.urlopen)
            meta = providers.page_meta(url, opener, timeout=15 if proxies else 10)
        except (OSError, ValueError, tunnel.TunnelError):
            return  # Die Seite bleibt dann ohne Bild bzw. Beschreibung, sieht aber fertig aus.
        found["img"] = found.get("img") or meta["image"]
        found["desc"] = found.get("desc") or meta["desc"]

    def _remember(self, entry):
        with self._recent_lock:
            self._recent = [entry, *(item for item in self._recent if item["url"] != entry["url"])][:RECENT_LIMIT]
            self._write_json("recent.json", self._recent)

    def recent(self):
        with self._recent_lock:
            return list(self._recent)

    def forget_recent(self, url):
        with self._recent_lock:
            self._recent = [item for item in self._recent if item["url"] != url]
            self._write_json("recent.json", self._recent)
            return list(self._recent)

    def clear_recent(self):
        with self._recent_lock:
            self._recent = []
            self._write_json("recent.json", self._recent)
            return []

    def _finished_file(self, item_id):
        item = next((i for i in self._queue.snapshot()["items"] if i["id"] == item_id), None)
        path = Path(item["file"]) if item and item.get("file") else None
        return path if path and path.is_file() else None

    def play(self, item_id):
        """Open a finished download in the default player; False when the file is gone."""
        path = self._finished_file(item_id)
        if path:
            os.startfile(str(path))
        return path is not None

    def reveal(self, item_id):
        """Show a finished download selected in Explorer; without a file, open the target folder."""
        path = self._finished_file(item_id)
        if path is None:
            self.open_folder()
            return False
        subprocess.Popen(reveal_command(path), creationflags=NO_WINDOW)
        return True

    def ytdlp_status(self):
        with self._ytdlp_lock:
            return dict(self._ytdlp)

    def _set_ytdlp(self, **fields):
        with self._ytdlp_lock:
            self._ytdlp.update(fields)
            status = dict(self._ytdlp)
        self._events.append({"type": "ytdlp", **status})

    def check_ytdlp(self):
        """Ask PyPI in the background; the start never waits for it."""
        threading.Thread(target=self._check_ytdlp, daemon=True).start()
        return self.ytdlp_status()

    def _check_ytdlp(self):
        installed = updater.installed_version()
        try:
            latest, extra = updater.latest()
        except updater.UpdateError as exc:
            self._set_ytdlp(state="error", installed=installed, message=str(exc))
            return
        newer = installed is None or updater.version_key(latest) > updater.version_key(installed)
        self._ytdlp_extra = extra
        self._set_ytdlp(state="available" if newer else "current", installed=installed, latest=latest, message="")

    def update_ytdlp(self):
        with self._ytdlp_lock:
            if self._ytdlp["state"] not in ("available", "failed"):
                return dict(self._ytdlp)
            self._ytdlp["state"] = "updating"
        threading.Thread(target=self._update_ytdlp, daemon=True).start()
        return self.ytdlp_status()

    def _update_ytdlp(self):
        status = self.ytdlp_status()
        try:
            # Laufende Downloads und Linkprüfungen dürfen fertig werden; Neues wartet bis nach dem Update.
            with self._gate.exclusive(waiting=lambda: self._set_ytdlp(
                    message="Starts as soon as the running download has finished. New downloads wait until then.")):
                self._set_ytdlp(message="")
                installed = updater.install(PYTHON, status["latest"], self._ytdlp_extra,
                                            CACHE / "ytdlp-update", cwd=ROOT, creationflags=NO_WINDOW)
        except updater.UpdateError as exc:
            self._set_ytdlp(state="failed", installed=updater.installed_version(), message=str(exc))
            return
        self._set_ytdlp(state="done", installed=installed, message="")

    def cancel(self, item_id):
        self._queue.cancel(item_id)

    def cancel_all(self):
        self._queue.cancel_all()

    def retry(self, item_id):
        self._queue.retry(item_id)

    def clear_finished(self):
        self._queue.clear_finished()

    def remove(self, item_id):
        self._queue.remove(item_id)

    def set_quality(self, quality):
        return self._save(quality=quality) if quality in QUALITIES else self.settings()

    def set_format(self, fmt):
        return self._save(format=fmt) if fmt in FORMATS else self.settings()

    def choose_folder(self):
        import webview
        picked = self._window.create_file_dialog(webview.FileDialog.FOLDER)
        return self._save(folder=picked[0]) if picked else self.settings()

    def open_folder(self):
        folder = Path(self._settings["folder"]).expanduser().resolve()
        folder.mkdir(parents=True, exist_ok=True)
        os.startfile(str(folder))

    def _close(self):
        self._queue.shutdown()
        self._tunnel.stop(report=False)


def start_page(args):
    """The built view in getem/web; --dev loads the Vite dev server instead."""
    if "--dev" in args:
        return "http://localhost:5173"
    page = ROOT / "getem" / "web" / "index.html"
    if not page.exists():
        raise SystemExit("The interface is not built: run \"npm run build\" in the frontend folder.")
    return str(page)


def main():
    import webview
    if sys.stderr is None:
        # pythonw.exe hat keine Konsole; Fehler landen sonst nirgends.
        CACHE.mkdir(exist_ok=True)
        sys.stdout = sys.stderr = open(CACHE / "getem.log", "a", encoding="utf-8", buffering=1)
    page = start_page(sys.argv[1:])
    api = Api()
    api._window = webview.create_window("Getem", page, js_api=api, width=1500, height=920,
                                        min_size=(1120, 640), background_color="#07162d")
    api._window.events.closing += api._close
    api.check_ytdlp()
    if os.name == "nt":
        import ctypes

        from getem import taskbar
        # Eigene App-Kennung, sonst gruppiert die Taskleiste Getem unter Python und zeigt dessen Logo.
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(taskbar.APP_ID)
        # Fürs Anheften zusätzlich am Fenster: neu starten über Getem.exe, mit Getem-Name und -Logo.
        api._window.events.shown += lambda: taskbar.apply_to(api._window, ROOT)
    webview.start(icon=str(ROOT / "ui" / "getem.ico"))


if __name__ == "__main__":
    main()
