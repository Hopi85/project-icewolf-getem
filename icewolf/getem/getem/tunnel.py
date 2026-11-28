"""US-Zugang: nur Getems eigener Verkehr läuft über die USA, der Rest des PCs bleibt direkt.

Standard ist Tor mit US-Ausgängen (kein Konto, keine Datei). Mit einer eigenen WireGuard-Datei
übernimmt wireproxy, das ist schneller. Beide stellen nur auf 127.0.0.1 einen SOCKS5- und einen
HTTP-Proxy bereit; Anbieter, yt-dlp und der versteckte Chrome schicken ihre Anfragen dorthin.
Alles läuft im Python-Teil, unabhängig vom Fenster der Oberfläche.
"""
import os
from pathlib import Path
import re
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.request

NO_WINDOW = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
EXE = ".exe" if os.name == "nt" else ""
ROUTES = ("tor", "wireguard")
ROUTE_NAMES = {"tor": "Tor", "wireguard": "WireGuard"}
# Tor braucht beim ersten Mal das Verzeichnis der Knoten; über langsame Netze dauert das.
START_TIMEOUT = {"tor": 150, "wireguard": 40}
# Verbindungstest durch den fertigen Tunnel: irgendeine Antwort von dort heißt, der Weg steht.
CHECK_URL = "https://tubitv.com/"
# Was eine WireGuard-Datei mindestens braucht; PrivateKey wird nur geprüft, nie gelesen oder gezeigt.
REQUIRED = {"Interface": ("PrivateKey", "Address"), "Peer": ("PublicKey", "Endpoint")}


class TunnelError(Exception):
    """User-facing reason why the US route is not available; never contains keys or file contents."""


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def check_wireguard(text):
    """The WireGuard file as it will be stored, or ValueError with a German reason.
    Only the structure is checked; the values (keys) never leave this function."""
    if not isinstance(text, str) or len(text) > 20_000:
        raise ValueError("This is not a WireGuard file.")
    text = text.replace("\r\n", "\n").strip() + "\n"
    sections, current = {}, None
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        header = re.fullmatch(r"\[(\w+)\]", line)
        if header:
            current = header[1].capitalize()
            sections.setdefault(current, set())
        elif "=" in line and current:
            sections[current].add(line.split("=", 1)[0].strip().lower())
    for section, keys in REQUIRED.items():
        present = sections.get(section)
        if present is None:
            raise ValueError(f"The WireGuard file is missing the section [{section}].")
        missing = [key for key in keys if key.lower() not in present]
        if missing:
            raise ValueError(f"The WireGuard file is missing {', '.join(missing)} under [{section}].")
    return text


def tor_config(data_dir, geoip_dir, socks, http, owner=None, control=None):
    """torrc: only US exits, listeners only on 127.0.0.1, own data folder, stops together with Getem.
    ``control``: local control port (cookie-protected) so Getem can ask for a fresh exit."""
    lines = [f"SocksPort 127.0.0.1:{socks}", f"HTTPTunnelPort 127.0.0.1:{http}",
             f"DataDirectory {data_dir}", f"GeoIPFile {Path(geoip_dir) / 'geoip'}",
             f"GeoIPv6File {Path(geoip_dir) / 'geoip6'}", "ExitNodes {us}", "StrictNodes 1",
             "ClientOnly 1", "Log notice stdout"]
    if owner:
        # Endet Getem unerwartet, beendet sich Tor von selbst, statt verwaist weiterzulaufen.
        lines.append(f"__OwningControllerProcess {owner}")
    if control:
        lines += [f"ControlPort 127.0.0.1:{control}", "CookieAuthentication 1",
                  f"CookieAuthFile {Path(data_dir) / 'control.cookie'}"]
    return "\n".join(lines) + "\n"


def wireproxy_config(wireguard_file, socks, http):
    """wireproxy settings: the WireGuard file plus a SOCKS5 and an HTTP proxy on 127.0.0.1."""
    return (f"WGConfig = {wireguard_file}\n\n[Socks5]\nBindAddress = 127.0.0.1:{socks}\n\n"
            f"[http]\nBindAddress = 127.0.0.1:{http}\n")


class Tunnel:
    """One local proxy at a time; ``start`` switches routes, ``stop`` goes back to direct."""

    def __init__(self, data_dir, tools_dir, on_change=None):
        self.data_dir, self.tools_dir = Path(data_dir), Path(tools_dir)
        self.wireguard_file = self.data_dir / "wireguard.conf"
        self.on_change = on_change or (lambda status: None)
        self.lock = threading.Condition()
        self.process = None
        self.generation = 0
        self.state, self.route, self.message = "off", None, ""
        self.socks = self.http = self.control = None

    def status(self):
        with self.lock:
            return {"state": self.state, "route": self.route, "message": self.message}

    def _set(self, generation, state, message=""):
        with self.lock:
            if generation != self.generation:
                return  # ein neuerer Start oder Stopp hat übernommen
            self.state, self.message = state, message
            self.lock.notify_all()
        self.on_change(self.status())

    def start(self, route):
        """Bring up ``route`` in the background; status() reports progress."""
        if route not in ROUTES:
            raise ValueError("Unknown route.")
        self.stop(report=False)
        with self.lock:
            self.generation += 1
            generation = self.generation
            self.state, self.route, self.message = "starting", route, ""
            self.socks, self.http = free_port(), free_port()
        self.on_change(self.status())
        threading.Thread(target=self._run, args=(generation, route), daemon=True).start()

    def stop(self, report=True):
        with self.lock:
            self.generation += 1
            process, self.process = self.process, None
            self.state, self.route, self.message = "off", None, ""
            self.socks = self.http = None
            self.lock.notify_all()
        if process:
            kill(process)
        if report:
            self.on_change(self.status())

    def renew(self):
        """Ask Tor for a fresh route (new US exit), e.g. when a provider blocks the current one.
        True when Tor took the request; with WireGuard there is nothing to renew."""
        with self.lock:
            if self.route != "tor" or self.state != "ready" or not getattr(self, "control", None):
                return False
            control = self.control
        try:
            cookie = (self.data_dir / "tor" / "control.cookie").read_bytes().hex()
            with socket.create_connection(("127.0.0.1", control), 5) as link:
                link.sendall(f"AUTHENTICATE {cookie}\r\nSIGNAL NEWNYM\r\nQUIT\r\n".encode())
                answer = link.recv(1024).decode("ascii", "replace")
        except OSError:
            return False
        renewed = answer.count("250 OK") >= 2
        if renewed:
            time.sleep(1)  # Tor baut den neuen Weg sofort, gibt ihm aber einen Moment
        return renewed

    def proxies(self, wait=90):
        """(socks5h URL, http URL) of the ready tunnel; waits while it is starting.
        Raises TunnelError instead of ever falling back to the direct connection."""
        deadline = time.monotonic() + wait
        with self.lock:
            while self.state == "starting" and time.monotonic() < deadline:
                self.lock.wait(deadline - time.monotonic())
            if self.state == "ready":
                return f"socks5h://127.0.0.1:{self.socks}", f"http://127.0.0.1:{self.http}"
            if self.state == "starting":
                raise TunnelError("The US access is still connecting. Please try again in a moment.")
            if self.state == "error":
                raise TunnelError(f"US access not available: {self.message}")
            raise TunnelError("US access is switched off.")

    def _run(self, generation, route):
        try:
            process = self._launch(route)
        except TunnelError as exc:
            self._set(generation, "error", str(exc))
            return
        with self.lock:
            if generation != self.generation:
                kill(process)
                return
            self.process = process
        output = Output(process)
        try:
            self._wait_ready(route, process, output)
            self._check()
        except TunnelError as exc:
            with self.lock:
                if self.process is process:
                    self.process = None
            kill(process)
            self._set(generation, "error", str(exc))
            return
        self._set(generation, "ready")

    def _launch(self, route):
        self.data_dir.mkdir(parents=True, exist_ok=True)
        if route == "tor":
            tor = self.tools_dir / "tor" / ("tor" + EXE)
            if not tor.exists():
                raise TunnelError("Tor is missing in the Getem folder (.tools). Please reinstall Icewolf.")
            config = self.data_dir / "torrc"
            self.control = free_port()
            config.write_text(tor_config(self.data_dir / "tor", tor.parent, self.socks, self.http, os.getpid(),
                                         self.control), encoding="utf-8")
            command = [str(tor), "-f", str(config)]
        else:
            wireproxy = self.tools_dir / ("wireproxy" + EXE)
            if not wireproxy.exists():
                raise TunnelError("wireproxy is missing in the Getem folder (.tools). Please reinstall Icewolf.")
            if not self.wireguard_file.exists():
                raise TunnelError("No WireGuard file stored.")
            config = self.data_dir / "wireproxy.conf"
            config.write_text(wireproxy_config(self.wireguard_file, self.socks, self.http), encoding="utf-8")
            test = subprocess.run([str(wireproxy), "-n", "-c", str(config)], capture_output=True,
                                  timeout=20, creationflags=NO_WINDOW)
            if test.returncode:
                raise TunnelError("The WireGuard file cannot be used. Please choose another file.")
            command = [str(wireproxy), "-c", str(config)]
        try:
            return subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
        except OSError as exc:
            raise TunnelError(f"{ROUTE_NAMES[route]} could not be started.") from exc

    def _wait_ready(self, route, process, output):
        deadline = time.monotonic() + START_TIMEOUT[route]
        while time.monotonic() < deadline:
            if process.poll() is not None:
                raise TunnelError(f"{ROUTE_NAMES[route]} has stopped. "
                                  + ("Check your internet connection." if route == "tor"
                                     else "Check the WireGuard file or server."))
            if route == "tor" and output.has("Bootstrapped 100%"):
                return
            if route == "wireguard" and port_open(self.http):
                return
            time.sleep(0.25)
        raise TunnelError("Tor cannot connect. Check your internet connection; some networks block Tor."
                          if route == "tor" else "The WireGuard server does not answer.")

    def _check(self):
        """One request through the tunnel; any answer from the other side means the route works."""
        opener = urllib.request.build_opener(urllib.request.ProxyHandler(
            {"http": f"http://127.0.0.1:{self.http}", "https": f"http://127.0.0.1:{self.http}"}))
        for _ in range(3):
            try:
                with opener.open(urllib.request.Request(CHECK_URL, headers={"User-Agent": "Mozilla/5.0"}),
                                 timeout=30):
                    return
            except urllib.error.HTTPError:
                return  # Der Server hat geantwortet, nur nicht mit 200: der Weg steht.
            except (urllib.error.URLError, OSError):
                time.sleep(2)
        raise TunnelError("The connection through the US access does not work. Try again later.")


class Output:
    """Keeps the last lines a tunnel program prints, so its pipe never fills up."""

    def __init__(self, process):
        self.lines, self.lock = [], threading.Lock()
        threading.Thread(target=self._read, args=(process,), daemon=True).start()

    def _read(self, process):
        for raw in process.stdout:
            with self.lock:
                self.lines = [*self.lines[-50:], raw.decode("utf-8", "replace")]

    def has(self, text):
        with self.lock:
            return any(text in line for line in self.lines)


def port_open(port):
    try:
        socket.create_connection(("127.0.0.1", port), 1).close()
        return True
    except OSError:
        return False


def kill(process):
    process.kill()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        pass
