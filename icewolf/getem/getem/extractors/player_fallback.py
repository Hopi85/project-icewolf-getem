"""Player fallback in place of yt-dlp's generic extractor: pages yt-dlp cannot read are
opened in a hidden browser and the HLS playlists or video files its player loads are downloaded."""
import html
import itertools
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time
from urllib.parse import urljoin, urlsplit
import urllib.request

from websockets.exceptions import WebSocketException
from websockets.sync.client import connect
from yt_dlp.extractor.generic import GenericIE
from yt_dlp.utils import ExtractorError, UnsupportedError, YoutubeDLError, determine_ext

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
STREAM = re.compile(r"Stream #\S+.*?: (Video|Audio): (\w+)(.*)")
# Kopfteil reicht, um Spuren zu erkennen; ganze Segmente wären bei 1080p mehrere MB.
PROBE_BYTES = 1_500_000
# yt-dlp entscheidet anhand dieser Kurznamen, ob Bild und Ton in eine MP4 passen.
FOURCC = {"h264": "avc1", "aac": "mp4a", "eac3": "ec-3", "ac3": "ac-3"}
AUDIO_CODEC = re.compile(r"\b(?:mp4a|ac-3|ec-3|opus|flac)[\w.]*", re.I)
# Unter der 60-Sekunden-Grenze der Link-Prüfung in der App, mit Luft für den Rest; über den
# US-Zugang (Tor) laden Seiten langsamer, die App wartet dann 180 Sekunden.
BROWSER_TIMEOUT, BROWSER_TIMEOUT_PROXY = 42, 120
# Nach der ersten Playlist kurz weiterlauschen: Master und Tonspuren folgen meist sofort.
PLAYLIST_GRACE = 3
# Lädt der Player so lange nichts, wird auf Play geklickt – wiederholt, weil die ersten Klicks
# auf vielen Seiten nur Werbefenster öffnen (movie2k/vinovo: fünf, bevor das Video startet).
CLICK_AFTER = 6
CLICK_EVERY = 3
# Werbe- und Vorschauclips sind wenige MB groß, Filme und Folgen weit darüber.
MIN_VIDEO_BYTES = 40_000_000
NOT_A_FILM = re.compile(r"\b(?:ads?|adserver|vast|vpaid|preroll|midroll|banner|doubleclick|imasdk|trailer|teaser)\b",
                        re.I)
# Videodateien in Abschnitten laden: Server drosseln oft je Verbindung (vinovo ≈ 1,2 MB/s), über
# Range-Abschnitte lädt yt-dlp mehrere parallel und kann abgebrochene Downloads fortsetzen.
CHUNK_BYTES = 10_000_000
VIDEO_EXT = {"video/mp4": "mp4", "video/webm": "webm", "video/x-matroska": "mkv", "video/quicktime": "mov"}
LANGUAGE_NAMES = {"english": "en", "eng": "en", "englisch": "en", "german": "de", "deutsch": "de", "ger": "de",
                  "deu": "de", "croatian": "hr", "hrvatski": "hr", "hrv": "hr", "kroatisch": "hr",
                  "bosnian": "bs", "bosanski": "bs", "bos": "bs", "serbian": "sr", "srpski": "sr", "srp": "sr"}
SUBTITLE_EXT = re.compile(r"\.(srt|vtt)(?:$|[?#])", re.I)
NOT_PLAYER_DATA = re.compile(r"analytics|telemetry|event|metric|beacon|collect|vote|report|log\b|update|google",
                             re.I)
MAX_PLAYER_DATA = 25
# Trennzeichen in Seitentiteln; Bindestriche nur mit Leerzeichen (nicht „Spider-Man“).
TITLE_SEPARATORS = re.compile(r"\s+[-–—]\s+|\s*[|｜»«·•]\s*")
# Werbefloskeln am Titelende („… online anschauen und downloaden“). Abgeschnitten wird nur ein Ende
# aus lauter solchen Wörtern, das mindestens ein Tätigkeitswort enthält – „Der Film“ bleibt also stehen.
SLOGAN_ACTIONS = {"online", "stream", "streamen", "anschauen", "ansehen", "schauen", "gucken", "angucken",
                  "downloaden", "download", "herunterladen", "watch"}
SLOGAN_WORDS = SLOGAN_ACTIONS | {"und", "oder", "&", "and", "or", "kostenlos", "gratis", "legal", "komplett", "jetzt",
                                 "in", "hd", "deutsch", "german", "free", "full", "film", "filme", "kinofilm",
                                 "movie", "auf"}


def chrome_proxy_args(proxy):
    """Chrome options for yt-dlp's --proxy (the US route): everything through SOCKS5, names resolved
    on the far side, nothing looked up locally – only the DevTools port on 127.0.0.1 stays direct."""
    if not proxy:
        return []
    server = re.sub(r"^socks5h://", "socks5://", proxy)
    return [f"--proxy-server={server}", "--host-resolver-rules=MAP * ~NOTFOUND , EXCLUDE 127.0.0.1"]


def find_browser():
    candidates = [
        Path(os.environ.get("ProgramFiles", "")) / "Google/Chrome/Application/chrome.exe",
        Path(os.environ.get("ProgramFiles", "")) / "BraveSoftware/Brave-Browser/Application/brave.exe",
        Path(os.environ.get("ProgramFiles(x86)", "")) / "Microsoft/Edge/Application/msedge.exe",
    ]
    return next((str(path) for path in candidates if path.is_file()),
                shutil.which("msedge") or shutil.which("chrome") or shutil.which("brave"))


def header_dict(lines):
    """Chrome logs headers as "Name: value" lines; names lower-cased here."""
    pairs = (line.split(": ", 1) for line in lines or [] if isinstance(line, str) and ": " in line[1:])
    return {name.lower(): value for name, value in pairs}


def browser_requests(netlog):
    """Every request in Chrome's network log: final URL, the headers the browser
    sent and the content type it got back, in the order they started."""
    types = re.search(r'"logEventTypes":(\{[^}]*\})', netlog)
    names = {number: name for name, number in json.loads(types[1]).items()} if types else {}
    requests = {}
    # Ein Ereignis pro Zeile; so bleibt auch ein abgebrochenes Protokoll lesbar.
    for line in netlog.splitlines():
        try:
            event = json.loads(line.strip().rstrip(","))
        except ValueError:
            continue
        if not isinstance(event, dict) or "source" not in event:
            continue
        name, params = names.get(event.get("type"), ""), event.get("params") or {}
        entry = requests.setdefault(event["source"]["id"],
                                    {"url": None, "method": "", "headers": {}, "content_type": "", "size": None,
                                     "site": None})
        if name == "URL_REQUEST_START_JOB" and params.get("url"):
            entry["url"] = params["url"]  # bei Weiterleitungen gilt die letzte Adresse
            entry["method"] = params.get("method", "")
            # Der erste Teil des Isolationsschlüssels ist die Seite im Tab-Kopf, auch für Rahmen darin.
            entry["site"] = (params.get("network_isolation_key") or "").split(" ")[0] or None
        elif name.endswith("SEND_REQUEST_HEADERS"):
            entry["headers"].update(header_dict(params.get("headers")))
        elif name.endswith("READ_RESPONSE_HEADERS"):
            received = header_dict(params.get("headers"))
            entry["content_type"] = received.get("content-type", "")
            entry["size"] = total_size(received)
    return [entry for entry in requests.values() if entry["url"]]


def own_requests(requests, page_url):
    """Only what the page's own tab loaded: windows that clicks open (adverts, often with their
    own videos) run under a different top-level site."""
    host = urlsplit(page_url).hostname
    main = next((request for request in requests if request["url"] == page_url and request["site"]), None) or next(
        (request for request in requests if urlsplit(request["url"]).hostname == host and request["site"]), None)
    if main is None:
        return requests
    return [request for request in requests if request["site"] in (None, main["site"])]


def total_size(received):
    """Size of the whole file from response headers; a range answer names it after the slash."""
    whole = re.search(r"/(\d+)\s*$", received.get("content-range", ""))
    length = received.get("content-length", "")
    if whole:
        return int(whole[1])
    return int(length) if length.isdigit() and "content-range" not in received else None


def playlist_candidates(requests):
    """HLS playlists among the browser's requests with the headers to fetch them,
    recognised by declared content type or URL: players often load them via proxies."""
    found = {}
    for request in requests:
        if "mpegurl" in request["content_type"].lower() or "m3u8" in request["url"].lower():
            found.setdefault(request["url"], replay_headers(request["headers"]))
    return list(found.items())


def video_candidates(requests):
    """Whole video files (MP4/WebM …) the player streamed, largest first, with the headers the
    browser sent. Small clips are adverts."""
    found = {}
    for request in requests:
        size = request["size"] or 0
        if (request["method"] == "GET" and request["content_type"].lower().startswith("video/")
                and size >= MIN_VIDEO_BYTES and not NOT_A_FILM.search(request["url"])):
            known = found.get(request["url"])
            if not known or size > known[2]:
                found[request["url"]] = (request["url"], replay_headers(request["headers"]),
                                         size, request["content_type"].split(";")[0].strip().lower())
    return sorted(found.values(), key=lambda video: -video[2])


def byte_range_playlist(url, size, chunk=CHUNK_BYTES):
    """HLS media playlist that cuts one file of ``size`` bytes into Range sections.

    yt-dlp's DASH downloader drops ``byte_range`` from fragments (each section would load the whole
    rest of the file); its HLS downloader honours ``EXT-X-BYTERANGE`` and loads sections in parallel."""
    lines = ["#EXTM3U", "#EXT-X-VERSION:4", "#EXT-X-TARGETDURATION:1", "#EXT-X-MEDIA-SEQUENCE:0"]
    for start in range(0, size, chunk):
        lines += ["#EXTINF:1.0,", f"#EXT-X-BYTERANGE:{min(chunk, size - start)}@{start}", url]
    return "\n".join([*lines, "#EXT-X-ENDLIST", ""])


def player_data_requests(requests):
    """JSON the page fetched with GET, e.g. a player's source or subtitle list.
    Tracking calls are left out: fetching them again would count as a second visit."""
    return [request for request in requests
            if request["method"] == "GET" and "json" in request["content_type"].lower()
            and not NOT_PLAYER_DATA.search(request["url"])][:MAX_PLAYER_DATA]


def subtitle_language(entry):
    """Language code of a subtitle entry from whatever field a player API uses."""
    for key in ("language", "lang", "srclang", "languageCode", "language_code", "code", "label", "name"):
        value = entry.get(key)
        if not isinstance(value, str) or not value.strip():
            continue
        value = value.strip().lower().replace("_", "-")
        if re.fullmatch(r"[a-z]{2}(?:-[a-z0-9]{2,4})?", value):
            return value
        if value in LANGUAGE_NAMES:
            return LANGUAGE_NAMES[value]
        name = next((name for name in LANGUAGE_NAMES if len(name) > 3 and value.startswith(name)), None)
        if name:
            return LANGUAGE_NAMES[name]
    return None


def player_subtitles(data):
    """Subtitle files listed anywhere in a player's JSON, first one per language."""
    subtitles, stack = {}, [data]
    while stack:
        node = stack.pop(0)
        if isinstance(node, list):
            stack.extend(node)
            continue
        if not isinstance(node, dict):
            continue
        stack.extend(node.values())
        url = next((node[key] for key in ("url", "file", "src", "link", "href")
                    if isinstance(node.get(key), str) and node[key].startswith("http")), None)
        kind = str(node.get("type") or node.get("format") or node.get("ext") or node.get("kind") or "").lower()
        ext = SUBTITLE_EXT.search(url or "")
        if not url or not (ext or kind in ("srt", "vtt", "subtitles", "captions")):
            continue
        language = subtitle_language(node)
        if language:
            subtitles.setdefault(language, [{"url": url,
                                             "ext": kind if kind in ("srt", "vtt") else ext[1].lower() if ext else "vtt"}])
    return subtitles


def replay_headers(sent):
    # Genau der Absender, den der Browser geschickt hat – bei eingebetteten Playern ist das der
    # Player-Rahmen. Die Kennung bleibt unverändert, auch „HeadlessChrome“: manche Adressen gelten
    # nur für den User-Agent, der sie angefordert hat (vinovo: sonst 403).
    return {name.title(): sent[name] for name in ("referer", "origin", "user-agent") if name in sent}


def stream_info(ffmpeg_output):
    """Codecs and size of the tracks ffmpeg found; 'none' for a missing track."""
    info = {"vcodec": "none", "acodec": "none"}
    for kind, codec, rest in STREAM.findall(ffmpeg_output):
        codec = FOURCC.get(codec, codec)
        if kind == "Video" and info["vcodec"] == "none":
            info["vcodec"] = codec
            size = re.search(r"\b(\d{2,5})x(\d{2,5})\b", rest)
            if size:
                info["width"], info["height"] = int(size[1]), int(size[2])
        elif kind == "Audio" and info["acodec"] == "none":
            info["acodec"] = codec
    return info


def request_headers(page_url, target_url):
    # So wie der Browser: gleiche Seite → volle Adresse, fremder Server → nur die
    # Herkunft (strict-origin-when-cross-origin), dazu Origin für den Player-Abruf.
    page = urlsplit(page_url)
    origin = f"{page.scheme}://{page.netloc}"
    if urlsplit(target_url).netloc == page.netloc:
        return {"Referer": page_url}
    return {"Referer": origin + "/", "Origin": origin}


# „DRM“ im Text, damit die App die passende deutsche Meldung zeigt.
def scrambled():
    return ExtractorError("The site encrypts its video data itself (DRM-like copy protection); "
                          "no readable stream.", expected=True)


def clean_title(title, page_url):
    """The video's name from a page title such as "Watch Film — Site" or
    "Film (2015) » Filme online schauen | Site": drop the site's name and slogans."""
    if not title:
        return None
    # Manche Seiten maskieren ihren Titel doppelt („l&#39;âme“), der Tab zeigt ihn dann roh.
    title = html.unescape(title)
    site = (urlsplit(page_url).hostname or "").removeprefix("www.").split(".")[0].lower()
    parts = [part.strip() for part in TITLE_SEPARATORS.split(title) if part.strip()]
    named = [part for part in parts if not site or site not in part.lower().replace(" ", "")]
    name = re.sub(r"^(?:watch|stream)\s+", "", (named or parts or [title])[0], flags=re.I).strip()
    words = name.split()
    keep = len(words)
    while keep > 1 and words[keep - 1].lower().strip(",.:!") in SLOGAN_WORDS:
        keep -= 1
    if any(word.lower().strip(",.:!") in SLOGAN_ACTIONS for word in words[keep:]):
        name = " ".join(words[:keep]).rstrip(" ,:-")
    return name or title


def unreadable(info):
    """True only when segment data was checked and holds no video or audio track."""
    return bool(info) and info["vcodec"] == info["acodec"] == "none"


def read_text(path):
    try:
        return path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return ""


def page_title(profile):
    """Title of the open tab, read from the browser's local DevTools endpoint."""
    try:
        port = (profile / "DevToolsActivePort").read_text().split()[0]
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=5) as response:
            targets = json.load(response)
    except (OSError, ValueError, IndexError):
        return None
    return next((target.get("title") for target in targets if target.get("type") == "page"), None)


class BrowserControl:
    """Remote control of the hidden browser over the DevTools protocol: clicks on the player and
    closes the advert windows such clicks open. Their traffic is filtered by ``own_requests``."""

    def __init__(self, profile):
        port, path = (profile / "DevToolsActivePort").read_text().split()[:2]
        self.socket = connect(f"ws://127.0.0.1:{port}{path}", max_size=None, open_timeout=5)
        self.ids = itertools.count(1)
        self.tab = next(target["targetId"] for target in self.call("Target.getTargets")["targetInfos"]
                        if target["type"] == "page")
        self.page = self.call("Target.attachToTarget", targetId=self.tab, flatten=True)["sessionId"]

    def call(self, method, session=None, **params):
        number = next(self.ids)
        self.socket.send(json.dumps({"id": number, "method": method, "params": params,
                                     **({"sessionId": session} if session else {})}))
        while True:
            message = json.loads(self.socket.recv(timeout=10))
            if message.get("id") == number:
                return message.get("result") or {}

    def close_popups(self):
        for target in self.call("Target.getTargets")["targetInfos"]:
            if target["type"] == "page" and target["targetId"] != self.tab:
                self.call("Target.closeTarget", targetId=target["targetId"])

    def click_player(self):
        """Click the middle of the largest video or frame; real input events reach embedded players too."""
        found = self.call("Runtime.evaluate", self.page, returnByValue=True, expression="""(() => {
            const area = e => e.getBoundingClientRect().width * e.getBoundingClientRect().height;
            const player = [...document.querySelectorAll('video, iframe')].filter(e => area(e) > 0)
                .sort((a, b) => area(b) - area(a))[0];
            if (!player) return null;
            player.scrollIntoView({block: 'center'});
            const box = player.getBoundingClientRect();
            return {x: box.x + box.width / 2, y: box.y + box.height / 2};
        })()""").get("result", {}).get("value")
        if found:
            for kind in ("mouseMoved", "mousePressed", "mouseReleased"):
                self.call("Input.dispatchMouseEvent", self.page, type=kind, x=found["x"], y=found["y"],
                          button="left", clickCount=1)

    def cookies(self):
        return self.call("Storage.getCookies").get("cookies", [])

    def close(self):
        self.socket.close()


def stop(process):
    # Chrome startet Unterprozesse; nur den Hauptprozess zu beenden ließe sie weiterlaufen.
    if process.poll() is None and os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"],
                       capture_output=True, creationflags=NO_WINDOW)
    if process.poll() is None:
        process.kill()
    process.wait()


class GenericWithPlayerFallbackIE(GenericIE):
    """Takes the place of yt-dlp's generic extractor, so every site yt-dlp knows
    keeps its own extractor and only otherwise unsupported pages reach the browser."""

    @classmethod
    def ie_key(cls):
        return "Generic"

    def _real_extract(self, url):
        try:
            return super()._real_extract(url)
        except UnsupportedError:
            if urlsplit(url).scheme not in ("http", "https"):
                raise
        self.to_screen("Unknown site, opening its video player in the background")
        return self._extract_from_player(url)

    def _load_page(self, url):
        """Run the page in a hidden browser until its player has requested HLS playlists or a
        video file, clicking Play if it waits for that; return title, network log and cookies."""
        browser = find_browser()
        if not browser:
            raise ExtractorError("This site needs Chrome, Edge or Brave.", expected=True)
        with tempfile.TemporaryDirectory(prefix="getem-player-", ignore_cleanup_errors=True) as folder:
            netlog, profile = Path(folder) / "network.json", Path(folder) / "profile"
            proxy = self.get_param("proxy")
            command = [browser, "--headless=new", "--disable-gpu", "--no-first-run",
                       "--no-default-browser-check", "--mute-audio", f"--user-data-dir={profile}",
                       "--remote-debugging-port=0", f"--log-net-log={netlog}", *chrome_proxy_args(proxy), url]
            timeout = BROWSER_TIMEOUT_PROXY if proxy else BROWSER_TIMEOUT
            browser_process = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                               creationflags=NO_WINDOW)
            # In echter Zeit warten: Player-Server antworten unterschiedlich schnell, und
            # Chrome schreibt sein Protokoll laufend mit.
            log, found_at, started = "", None, time.monotonic()
            # None = noch nicht verbunden, False = Steuerung ausgefallen; die Seite läuft dann ohne Klicks weiter.
            control, next_click = None, started + CLICK_AFTER

            def remote(method, *args):
                nonlocal control
                try:
                    if control is None and (profile / "DevToolsActivePort").exists():
                        control = BrowserControl(profile)
                    return getattr(control, method)(*args) if control else None
                except (OSError, ValueError, KeyError, WebSocketException) as exc:
                    self.report_warning(f"Browser control failed, Play is not clicked: {exc}")
                    if control:
                        control.close()
                    control = False
                    return None

            try:
                while time.monotonic() - started < timeout and browser_process.poll() is None:
                    time.sleep(1)
                    remote("close_popups")
                    log = read_text(netlog)
                    requests = own_requests(browser_requests(log), url)
                    if found_at is None and (playlist_candidates(requests) or video_candidates(requests)):
                        found_at = time.monotonic()
                    if found_at and time.monotonic() - found_at >= PLAYLIST_GRACE:
                        break
                    if found_at is None and time.monotonic() >= next_click:
                        remote("click_player")
                        next_click = time.monotonic() + CLICK_EVERY
                title = page_title(profile)
                cookies = remote("cookies") or []
            finally:
                if control:
                    control.close()
                stop(browser_process)
            if found_at is None:
                self.report_warning("The video player loaded neither a playlist nor a video file.")
            return title, max(log, read_text(netlog), key=len), cookies

    def _extract_from_player(self, url):
        # Die Kennung landet im Dateinamen und markiert Filme als „Vorhanden“. Adressen wie
        # /movie/1458300/watch enden bei jedem Film gleich, die Nummer unterscheidet sie.
        numbered = [part for part in urlsplit(url).path.split("/") if re.fullmatch(r"\d+", part)]
        video_id = numbered[-1] if numbered else self._generic_id(url)
        title, netlog, cookies = self._load_page(url)
        requests, playlists = own_requests(browser_requests(netlog), url), []
        for candidate, headers in playlist_candidates(requests):
            headers = headers or request_headers(url, candidate)
            text = self._download_webpage(candidate, video_id, "Reading HLS playlist",
                                          headers=headers, fatal=False)
            if text and text.lstrip().startswith("#EXTM3U"):
                playlists.append((candidate, text, headers))
        title = clean_title(title, url) or f"{urlsplit(url).hostname} {video_id}"
        if not playlists:
            # Erst ohne Playlist zählt eine direkt abgespielte Videodatei (MP4/WebM).
            videos = video_candidates(requests)
            if not videos:
                raise UnsupportedError(url)
            return self._video_file(*videos[0], cookies, video_id, title, url, requests)

        # Die Master-Playlist sagt selbst, ob Ton im Videostrom steckt oder als
        # eigene Spur kommt. Nur ohne sie müssen die Spuren selbst geprüft werden.
        masters = [playlist for playlist in playlists if "#EXT-X-STREAM-INF" in playlist[1]]
        subtitles = {}
        if masters:
            master, formats = max(((playlist, self._master_formats(*playlist, video_id)) for playlist in masters),
                                  key=lambda found: max((f.get("height") or 0 for f in found[1]), default=0))
            subtitles = self._formats(*master, video_id, subtitles=True)
        else:
            formats = self._formats_from_media_playlists(playlists, video_id)

        clear = [fmt for fmt in formats if not fmt.get("has_drm")]
        if not clear:
            raise ExtractorError("Only DRM-protected streams found." if formats
                                 else "The playlists found contain no streams.", expected=True)
        if masters and not self._master_readable(clear, video_id):
            raise scrambled()
        for language, tracks in self._player_subtitles(requests, video_id).items():
            subtitles.setdefault(language, tracks)
        return {"id": video_id, "title": title, "formats": clear, "subtitles": subtitles, "webpage_url": url}

    def _video_file(self, video_url, headers, size, content_type, cookies, video_id, title, url, requests):
        """One plain video file as a normal yt-dlp format, loaded with the browser's session."""
        host = urlsplit(video_url).hostname or ""
        for cookie in cookies:
            # Nur Cookies, die der Browser auch an diesen Server geschickt hätte.
            if host == cookie["domain"].lstrip(".") or host.endswith("." + cookie["domain"].lstrip(".")):
                self._set_cookie(cookie["domain"], cookie["name"], cookie["value"], path=cookie.get("path", "/"),
                                 secure=cookie.get("secure", False))
        ext = VIDEO_EXT.get(content_type) or determine_ext(video_url, "mp4")
        fmt = {"format_id": f"direct-{ext}", "url": video_url, "ext": ext, "filesize": size, "http_headers": headers}
        if size:
            fmt.update(protocol="m3u8_native", hls_media_playlist_data=byte_range_playlist(video_url, size))
        # ffmpeg kennt den SOCKS-Weg des US-Zugangs nicht; ohne ihn bliebe nur die direkte Verbindung.
        info = None if self.get_param("proxy") else self._probe_file(video_url, headers)
        if info and info["vcodec"] != "none":
            fmt.update(info)
        return {"id": video_id, "title": title, "formats": [fmt],
                "subtitles": self._player_subtitles(requests, video_id), "webpage_url": url}

    def _probe_file(self, video_url, headers):
        """Codecs and size via ffmpeg straight from the server: the file's index often sits at its end."""
        extra = "".join(f"{name}: {value}\r\n" for name, value in headers.items() if name != "User-Agent")
        command = [self._ffmpeg(), "-hide_banner", "-user_agent", headers.get("User-Agent", ""),
                   *(["-headers", extra] if extra else []), "-i", video_url]
        try:
            result = subprocess.run(command, capture_output=True, timeout=30, creationflags=NO_WINDOW)
        except subprocess.TimeoutExpired:
            self.report_warning("Could not check the tracks of the video file (timeout).")
            return None
        return stream_info(result.stderr.decode("utf-8", "replace"))

    def _player_subtitles(self, requests, video_id):
        """Subtitle lists in the JSON the player fetched, fetched again with its headers."""
        subtitles = {}
        for request in player_data_requests(requests):
            headers = replay_headers(request["headers"])
            data = self._download_json(request["url"], video_id, "Reading player data", headers=headers,
                                       fatal=False, errnote=False)
            for language, tracks in player_subtitles(data).items():
                for track in tracks:
                    track["http_headers"] = headers
                subtitles.setdefault(language, tracks)
        return subtitles

    def _formats(self, playlist_url, text, headers, video_id, subtitles=False):
        formats, tracks = self._parse_m3u8_formats_and_subtitles(text, playlist_url, "mp4", m3u8_id="hls",
                                                                 video_id=video_id)
        for fmt in [*formats, *(track for found in tracks.values() for track in found)]:
            fmt["http_headers"] = {**fmt.get("http_headers", {}), **headers}
        return tracks if subtitles else formats

    def _master_formats(self, playlist_url, text, headers, video_id):
        formats = self._formats(playlist_url, text, headers, video_id)
        # yt-dlp markiert Varianten nur dann als stumm, wenn die Master-Playlist
        # CODECS angibt. Gibt es eigene Tonspuren, kommt der Ton aber immer von dort.
        if any(fmt.get("vcodec") == "none" for fmt in formats):
            for fmt in formats:
                if fmt.get("vcodec") != "none" and not fmt.get("acodec"):
                    fmt["acodec"] = "none"
        # Ohne Vorrang wählt yt-dlp bei gleichwertigen Tonspuren die letzte, etwa
        # einen Regie-Kommentar. Die als DEFAULT markierte Spur ist die normale.
        defaults = {urljoin(playlist_url, uri) for uri in re.findall(
            r'#EXT-X-MEDIA:(?=.*TYPE=AUDIO)(?=.*DEFAULT=YES).*?URI="([^"]+)"', text)}
        for fmt in formats:
            if fmt.get("vcodec") == "none":
                fmt["language_preference"] = 10 if fmt.get("url") in defaults else -1
        # Tonspuren tragen selbst keine CODECS; die Varianten nennen den Ton-Codec mit.
        audio_codec = AUDIO_CODEC.search(" ".join(re.findall(r'CODECS="([^"]+)"', text)))
        for fmt in formats:
            if fmt.get("vcodec") == "none" and not fmt.get("acodec") and audio_codec:
                fmt["acodec"] = audio_codec[0]
        return formats

    def _master_readable(self, formats, video_id):
        """Check one variant's first segment, so a stream the site scrambles itself
        fails now instead of after gigabytes of unusable data."""
        videos = [fmt for fmt in formats if fmt.get("vcodec") != "none"] or formats
        sample = min(videos, key=lambda fmt: fmt.get("tbr") or 0)
        text = self._download_webpage(sample["url"], video_id, "Checking stream", fatal=False,
                                      headers=sample.get("http_headers", {}))
        if not text:
            return True  # nicht prüfbar; der Download meldet echte Fehler selbst
        info = self._probe_playlist(sample["url"], text, video_id, sample.get("http_headers", {}))
        return not unreadable(info)

    def _formats_from_media_playlists(self, playlists, video_id):
        formats, skipped = [], False
        for index, (playlist_url, text, headers) in enumerate(playlists):
            info = self._probe_playlist(playlist_url, text, video_id, headers)
            if unreadable(info):
                skipped = True
                continue
            for fmt in self._formats(playlist_url, text, headers, video_id):
                if info:
                    fmt.update(info)
                    fmt["ext"] = "mp4" if info["vcodec"] != "none" else "m4a"
                label = (f"{info['height']}p" if info and info.get("height")
                         else "audio" if info and info["vcodec"] == "none" else "stream")
                fmt["format_id"] = f"hls-{label}-{index}"
                formats.append(fmt)
        if skipped and not formats:
            raise scrambled()
        return formats

    def _probe_playlist(self, playlist_url, text, video_id, headers):
        """Find out which tracks a media playlist carries by letting ffmpeg read its start."""
        if re.search(r"#EXT-X-KEY:.*METHOD=(?!NONE)", text):
            return None  # Verschlüsselte Segmente kann ffmpeg roh nicht lesen; yt-dlp entscheidet.
        init = re.search(r'#EXT-X-MAP:.*?URI="([^"]+)"', text)
        first = next((line.strip() for line in text.splitlines()
                      if line.strip() and not line.startswith("#")), None)
        parts = [init[1]] if init else []
        parts += [first] if first else []
        try:
            data = b"".join(self._request_webpage(urljoin(playlist_url, part), video_id, False,
                                                  headers=headers).read(PROBE_BYTES) for part in parts)
        except (YoutubeDLError, OSError) as exc:
            self.report_warning(f"Could not check the tracks of the playlist: {exc}")
            return None
        with tempfile.TemporaryDirectory(prefix="getem-probe-", ignore_cleanup_errors=True) as folder:
            sample = Path(folder) / "sample"
            sample.write_bytes(data)
            # ffmpeg ohne Ausgabe endet mit Fehlercode, listet aber vorher die Spuren auf.
            result = subprocess.run([self._ffmpeg(), "-hide_banner", "-i", str(sample)],
                                    capture_output=True, timeout=30, creationflags=NO_WINDOW)
        # Ohne erkannte Spur sind die Daten kein Video: die Seite verschlüsselt selbst.
        return stream_info(result.stderr.decode("utf-8", "replace"))

    def _ffmpeg(self):
        location = self._downloader.params.get("ffmpeg_location") if self._downloader else None
        if location and Path(location).is_dir():
            location = shutil.which("ffmpeg", path=location)
        if not location:
            import imageio_ffmpeg
            location = imageio_ffmpeg.get_ffmpeg_exe()
        return location
