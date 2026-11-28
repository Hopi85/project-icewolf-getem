"""Getem server mode (Icewolf Getem Edition: Getem inside a browser tab).

Runs Getem's own Api (getem/app.py) behind a small local web server, so the interface (getem/web)
lives in an Icewolf tab instead of its own window. Started by icewolf_server.py.

Security:
- listens on 127.0.0.1 only (not reachable from the network)
- a random token per start, known only to Icewolf (read from .cache/server.json); the browser's
  own toolbar button sends it in a header
- the Getem tab never sees the token: Icewolf opens it with a one-time code (useless once used),
  which the server swaps for an HttpOnly, SameSite=Lax session cookie - so the token is never
  in the address bar, the history or the session restore data
- the page is served with a strict Content-Security-Policy (only its own script files, and the
  small bridge script below with a fresh nonce)
- the Host header must match exactly (protects against DNS rebinding)
- API calls need the session cookie, the page's own Origin and a custom header + JSON body; the
  custom header forces a CORS preflight that this server never approves, so other websites
  cannot call it
- only the functions the Getem interface uses are reachable
- stops by itself when the Getem tab is gone and no download is running, and right away when
  Icewolf closes
"""
import hmac
import json
import os
import re
import secrets
import subprocess
import sys
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

# Exactly the Api methods the interface calls (frontend/src/lib/bridge.ts). Names starting with "_"
# are never reachable.
ALLOWED = frozenset({
    "settings", "poll", "search_provider", "load_show", "thumbnail", "have", "enqueue",
    "set_format", "set_quality", "open_folder", "choose_folder", "check_link", "recent",
    "forget_recent", "clear_recent", "cancel", "cancel_all", "retry", "clear_finished", "remove",
    "play", "reveal", "ytdlp_status", "check_ytdlp", "update_ytdlp", "set_us_access",
    "set_us_route", "set_wireguard", "remove_wireguard",
})
IDLE_SECONDS = 45          # no request from a Getem tab for this long ...
START_GRACE_SECONDS = 300  # ... or never contacted after start
MAX_BODY = 1_000_000
MAX_LINK = 4096
CODE_SECONDS = 60          # a one-time code for opening the tab is valid this long
REFUSED = object()         # _body(): an error answer was already sent
STATIC_TYPES = {
    ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
    ".svg": "image/svg+xml", ".png": "image/png", ".ico": "image/x-icon", ".webp": "image/webp",
    ".woff2": "font/woff2", ".woff": "font/woff", ".json": "application/json; charset=utf-8",
}

BRIDGE = """<script>
/* Icewolf: talks to the local Getem server instead of the pywebview window bridge */
(() => {
  const call = name => async (...args) => {
    const r = await fetch("/api/" + name, {
      method: "POST", cache: "no-store", credentials: "same-origin",
      headers: {"Content-Type": "application/json", "X-Getem": "1"},
      body: JSON.stringify(args)
    });
    let data = null;
    try { data = await r.json(); } catch (e) { }
    if (!r.ok) throw new Error((data && data.error) || ("Getem answered with error " + r.status + "."));
    return data;
  };
  const api = new Proxy({}, {get: (_, name) => name === "then" ? undefined : call(String(name))});
  window.pywebview = {api};
})();
</script>
"""


def _pick_folder(initial):
    """Windows folder dialog. GetemHost.exe (Icewolf's helper) shows it; Getem's own Python has no
    window toolkit. Returns the chosen folder or None."""
    host = os.environ.get("ICEWOLF_GETEM_HOST", "")
    if not host or not os.path.isfile(host):
        raise RuntimeError("The folder dialog is not available. Please restart Getem from Icewolf.")
    try:
        result = subprocess.run([host, "/pick-folder", initial or ""], capture_output=True, timeout=1800,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError("The folder dialog could not be opened.") from exc
    picked = result.stdout.decode("utf-8", "replace").strip()
    return picked if picked and os.path.isabs(picked) else None


def valid_link(value):
    """A page address from the browser button: http(s), no spaces or control characters, not too long."""
    if not isinstance(value, str) or not 0 < len(value) <= MAX_LINK:
        return None
    parts = urlsplit(value)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return None
    if any(c.isspace() or ord(c) < 32 for c in value):
        return None
    return value


def _watch_browser(pid, on_closed):
    """Calls on_closed() as soon as the Icewolf process `pid` has ended (Windows).
    The process handle is opened while the browser runs, so a re-used process number
    can never be mistaken for it."""
    if os.name != "nt" or not pid:
        return False
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k32.WaitForSingleObject.restype = wintypes.DWORD
    k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    SYNCHRONIZE = 0x00100000
    handle = k32.OpenProcess(SYNCHRONIZE, False, pid)
    if not handle:
        return False                      # browser already gone / not visible: idle timer still applies

    def wait():
        try:
            while k32.WaitForSingleObject(handle, 1000) != 0:   # 0 = process has ended
                pass
            on_closed()
        finally:
            k32.CloseHandle(handle)

    threading.Thread(target=wait, daemon=True).start()
    return True


def run(api, root, browser_pid=None, serve=True):
    """Starts the server for `api` (getem.app.Api) with the interface in root/getem/web.
    serve=False only prepares it (for tests): returns (httpd, state) without serving."""
    root = Path(root)
    token = secrets.token_urlsafe(32)           # for Icewolf's own requests (header)
    session = secrets.token_urlsafe(32)         # for the Getem tab (HttpOnly cookie)
    codes = {}                                  # one-time code -> expiry time
    codes_lock = threading.Lock()
    links = deque(maxlen=20)                    # pages sent by the browser button, for the tab to pick up
    cache = root / ".cache"
    cache.mkdir(exist_ok=True)
    info_file = cache / "server.json"
    web = (root / "getem" / "web").resolve()
    html = (web / "index.html").read_text(encoding="utf-8")
    first = html.find("<script")
    page = (html[:first] + BRIDGE + html[first:]) if first >= 0 else html.replace("</head>", BRIDGE + "</head>")

    def page_for(nonce):
        return re.sub(r"<script(?=[\s>])", '<script nonce="%s"' % nonce, page).encode("utf-8")

    def csp(nonce):
        return ("default-src 'none'; script-src 'self' 'nonce-%s'; style-src 'self' 'unsafe-inline'; "
                "img-src 'self' https: http: data: blob:; connect-src 'self'; font-src 'self' data:; "
                "base-uri 'none'; form-action 'none'; frame-ancestors 'none'; object-src 'none'" % nonce)

    state = {"port": 0, "last": time.time(), "contacted": False}

    def touch():
        state["last"] = time.time()
        state["contacted"] = True

    def choose_folder():
        picked = _pick_folder(api._settings.get("folder"))
        return api._save(folder=picked) if picked else api.settings()

    def poll():
        result = api.poll()
        extra = []
        while links:
            try:
                extra.append({"type": "icewolf-link", "url": links.popleft()})
            except IndexError:
                break
        if extra:
            result = {**result, "events": list(result.get("events") or []) + extra}
        return result

    def static_file(path):
        """A file of the built interface (getem/web) - nothing outside it, only known file types."""
        relative = unquote(path).lstrip("/")
        if not relative or "\\" in relative or "\x00" in relative:
            return None
        target = (web / relative).resolve()
        try:
            target.relative_to(web)
        except ValueError:
            return None
        kind = STATIC_TYPES.get(target.suffix.lower())
        if not kind or not target.is_file():
            return None
        return target.read_bytes(), kind

    class Handler(BaseHTTPRequestHandler):
        server_version = "Getem"
        sys_version = ""

        def log_message(self, *args):
            pass

        def _send(self, code, body, ctype="application/json; charset=utf-8", extra=None):
            data = body if isinstance(body, bytes) else body.encode("utf-8")
            self.send_response(code)
            for name, value in (extra or {}).items():
                self.send_header(name, value)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")   # nothing leaks to image hosts
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Cross-Origin-Resource-Policy", "same-origin")
            self.send_header("Cross-Origin-Opener-Policy", "same-origin")
            self.end_headers()
            self.wfile.write(data)

        def _host_ok(self):
            return self.headers.get("Host") == "127.0.0.1:%d" % state["port"]

        def _origin(self):
            return "http://127.0.0.1:%d" % state["port"]

        def _token_ok(self, value):
            return hmac.compare_digest((value or "").encode(), token.encode())

        def _cookie_name(self):
            return "getem_%d" % state["port"]   # cookies are shared by all ports of a host

        def _session_ok(self):
            for part in (self.headers.get("Cookie") or "").split(";"):
                name, _, value = part.strip().partition("=")
                if name == self._cookie_name() and hmac.compare_digest(value.encode(), session.encode()):
                    return True
            return False

        def _new_code(self):
            code = secrets.token_urlsafe(24)
            now = time.time()
            with codes_lock:
                for c in [c for c, t in codes.items() if t < now]:
                    del codes[c]
                codes[code] = now + CODE_SECONDS
            return code

        def _use_code(self, code):
            if not code:
                return False
            with codes_lock:
                expiry = codes.pop(code, None)      # single use
            return expiry is not None and expiry >= time.time()

        def _body(self):
            """The JSON body, or REFUSED after an error answer was sent."""
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                self._send(415, "{}")
                return REFUSED
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                self._send(400, "{}")
                return REFUSED
            if length < 0 or length > MAX_BODY:
                self._send(413, "{}")
                return REFUSED
            try:
                return json.loads(self.rfile.read(length) or b"null")
            except ValueError:
                self._send(400, "{}")
                return REFUSED

        def do_GET(self):
            if not self._host_ok():
                return self._send(403, "{}")
            url = urlsplit(self.path)
            if url.path == "/ping":
                if self._token_ok(self.headers.get("X-Getem-Token")):
                    return self._send(200, '{"ok":true}')
                return self._send(403, "{}")
            if url.path in ("/", "/index.html"):
                code = (parse_qs(url.query).get("c") or [""])[0]
                if code:
                    if not self._use_code(code):
                        return self._send(403, "<!doctype html><title>Getem</title><p>This link has expired. "
                                          "Please open Getem with its Icewolf button or menu entry.</p>",
                                          "text/html; charset=utf-8")
                    # swap the one-time code for a session cookie and drop the code from the address bar
                    touch()
                    cookie = "%s=%s; Path=/; HttpOnly; SameSite=Lax" % (self._cookie_name(), session)
                    return self._send(303, "", "text/plain", {"Location": "/", "Set-Cookie": cookie})
                if self._session_ok():
                    touch()
                    nonce = secrets.token_urlsafe(18)
                    return self._send(200, page_for(nonce), "text/html; charset=utf-8",
                                      {"Content-Security-Policy": csp(nonce)})
                return self._send(403, "<!doctype html><title>Getem</title><p>Please open Getem with its "
                                  "Icewolf button or menu entry.</p>", "text/html; charset=utf-8")
            # the interface's own files (scripts, styles, logo) - only for the Getem tab
            if not self._session_ok():
                return self._send(403, "{}")
            found = static_file(url.path)
            if not found:
                return self._send(404, "{}")
            return self._send(200, found[0], found[1])

        def do_POST(self):
            if not self._host_ok():
                return self._send(403, "{}")
            url = urlsplit(self.path)
            origin = self.headers.get("Origin")
            if self._token_ok(self.headers.get("X-Getem-Token")):
                # Icewolf's own requests (toolbar button, menu): they carry no Origin, or "null"
                if origin not in (None, "null", self._origin()):
                    return self._send(403, "{}")
                body = self._body()
                if body is REFUSED:
                    return None
                if url.path == "/session":
                    return self._send(200, json.dumps({"code": self._new_code()}))
                if url.path == "/link":
                    link = valid_link(body.get("url") if isinstance(body, dict) else None)
                    if not link:
                        return self._send(400, '{"error":"Only web pages (http/https) can be sent to Getem."}')
                    links.append(link)
                    return self._send(200, '{"ok":true}')
                return self._send(404, "{}")
            # the Getem tab: session cookie + its own Origin + the custom header
            if not (origin == self._origin() and self.headers.get("X-Getem") == "1" and self._session_ok()):
                return self._send(403, "{}")
            name = url.path[5:] if url.path.startswith("/api/") else ""
            if name not in ALLOWED:
                return self._send(404, "{}")
            args = self._body()
            if args is REFUSED:
                return None
            if not isinstance(args, list):
                return self._send(400, "{}")
            touch()
            try:
                if name == "choose_folder":
                    result = choose_folder()
                elif name == "poll":
                    result = poll()
                else:
                    result = getattr(api, name)(*args)
                return self._send(200, json.dumps(result, ensure_ascii=False, default=str))
            except Exception as exc:  # report to the page instead of crashing the server
                print("API error in %s: %s" % (name, exc))
                return self._send(500, json.dumps({"error": str(exc)}, ensure_ascii=False))

        def do_OPTIONS(self):
            # Never approve cross-origin preflight requests.
            return self._send(403, "{}")

        do_PUT = do_DELETE = do_PATCH = do_OPTIONS

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    httpd.daemon_threads = True
    state["port"] = httpd.server_address[1]

    tmp = info_file.with_suffix(".tmp")
    tmp.write_text(json.dumps({"port": state["port"], "token": token, "pid": os.getpid()}), encoding="utf-8")
    os.replace(tmp, info_file)
    state["token"] = token            # for tests (serve=False)
    state["links"] = links
    state["new_code"] = lambda: Handler._new_code(None)
    if not serve:
        return httpd, state

    def busy():
        try:
            return any(item.get("status") in ("wait", "run") for item in api._queue.snapshot()["items"])
        except Exception:
            return False

    def watchdog():
        while True:
            time.sleep(5)
            limit = IDLE_SECONDS if state["contacted"] else START_GRACE_SECONDS
            if not busy() and time.time() - state["last"] > limit:
                print("No Getem tab open and no download running - stopping")
                httpd.shutdown()
                return

    threading.Thread(target=watchdog, daemon=True).start()

    # Icewolf closed -> Getem stops right away (running downloads are cancelled; parts are kept).
    def browser_closed():
        print("Icewolf was closed - stopping Getem")
        httpd.shutdown()
    if _watch_browser(browser_pid, browser_closed):
        print("watching Icewolf process", browser_pid)

    # Like Getem's own window: look for a new yt-dlp in the background (PyPI), never blocking the start.
    try:
        api.check_ytdlp()
    except Exception as exc:
        print("yt-dlp check not started:", exc)

    print("Getem is running on port", state["port"])
    try:
        httpd.serve_forever(poll_interval=0.5)
    finally:
        httpd.server_close()
        try:
            if json.loads(info_file.read_text(encoding="utf-8")).get("token") == token:
                info_file.unlink()
        except (OSError, ValueError):
            pass
        # stop the download queue and the US route, but never hang on it
        closer = threading.Thread(target=api._close, daemon=True)
        closer.start()
        closer.join(5)
        sys.stdout.flush()
        # End the whole process now: leftover download threads would otherwise keep Python
        # running in the background. Helper programs (ffmpeg, Tor ...) end with it (job object).
        os._exit(0)
