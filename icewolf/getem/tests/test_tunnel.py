import socket
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.error import HTTPError

from getem import app, config, providers, tunnel
from getem.extractors.player_fallback import chrome_proxy_args

KEY = "c2VjcmV0c2VjcmV0c2VjcmV0c2VjcmV0c2VjcmV0c2U="
WIREGUARD = f"""[Interface]
PrivateKey = {KEY}
Address = 10.2.0.2/32
DNS = 10.2.0.1

[Peer]
PublicKey = YmFzZWJhc2ViYXNlYmFzZWJhc2ViYXNlYmFzZWJhc2U=
AllowedIPs = 0.0.0.0/0
Endpoint = 192.0.2.1:51820
"""


class WireGuardFileTests(unittest.TestCase):
    def test_a_proton_style_file_is_accepted_as_is(self):
        self.assertEqual(tunnel.check_wireguard(WIREGUARD.replace("\n", "\r\n")), WIREGUARD)

    def test_missing_parts_are_named_without_showing_any_key(self):
        for text, reason in ((WIREGUARD.split("[Peer]")[0], "[Peer]"),
                             (WIREGUARD.replace("Endpoint", "# Endpoint"), "Endpoint"),
                             ("hello", "[Interface]"), (None, "not a WireGuard file")):
            with self.subTest(reason=reason), self.assertRaises(ValueError) as caught:
                tunnel.check_wireguard(text)
            self.assertIn(reason, str(caught.exception))
            self.assertNotIn(KEY, str(caught.exception))


class TunnelTests(unittest.TestCase):
    def test_tor_uses_only_us_exits_and_local_listeners(self):
        torrc = tunnel.tor_config(Path("data"), Path("tor"), 9001, 9002, owner=42)
        for line in ("ExitNodes {us}", "StrictNodes 1", "SocksPort 127.0.0.1:9001", "HTTPTunnelPort 127.0.0.1:9002",
                     "__OwningControllerProcess 42", f"GeoIPFile {Path('tor') / 'geoip'}"):
            self.assertIn(line, torrc.splitlines())

    def test_wireproxy_offers_socks_and_http_on_localhost_only(self):
        settings = tunnel.wireproxy_config(Path("wg.conf"), 9001, 9002)
        self.assertIn("WGConfig = wg.conf", settings)
        self.assertEqual(settings.count("BindAddress = 127.0.0.1:"), 2)

    def test_never_falls_back_to_the_direct_connection(self):
        with tempfile.TemporaryDirectory() as folder:
            states = []
            route = tunnel.Tunnel(Path(folder) / "data", Path(folder) / "no-tools", on_change=lambda s: states.append(s))
            with self.assertRaisesRegex(tunnel.TunnelError, "switched off"):
                route.proxies(wait=0)
            route.start("tor")
            with self.assertRaisesRegex(tunnel.TunnelError, "Tor is missing"):
                route.proxies(wait=5)
            self.assertEqual(states[-1]["state"], "error")
            route.stop()
            self.assertEqual(route.status(), {"state": "off", "route": None, "message": ""})


class FreshExitTests(unittest.TestCase):
    def test_tor_is_asked_for_a_new_exit_with_its_cookie(self):
        with tempfile.TemporaryDirectory() as folder:
            route = tunnel.Tunnel(Path(folder), Path(folder))
            (Path(folder) / "tor").mkdir()
            (Path(folder) / "tor" / "control.cookie").write_bytes(b"\x01\xab")
            received = []
            server = socket.create_server(("127.0.0.1", 0))
            self.addCleanup(server.close)

            def answer():
                connection, _ = server.accept()
                with connection:
                    received.append(connection.recv(1024).decode())
                    connection.sendall(b"250 OK\r\n250 OK\r\n250 closing connection\r\n")

            threading.Thread(target=answer, daemon=True).start()
            route.route, route.state, route.control = "tor", "ready", server.getsockname()[1]
            self.assertTrue(route.renew())
            self.assertIn("AUTHENTICATE 01ab", received[0])
            self.assertIn("SIGNAL NEWNYM", received[0])
            route.route = "wireguard"
            self.assertFalse(route.renew())  # WireGuard hat nur einen Ausgang

    def test_a_blocked_request_through_tor_gets_one_more_try_on_a_new_exit(self):
        api = app.Api.__new__(app.Api)
        api._tunnel = Mock()
        api._tunnel.renew.return_value = True
        blocked = HTTPError("https://tubitv.com", 503, "x", {}, None)
        call = Mock(side_effect=[blocked, {"shows": []}])
        self.assertEqual(api._with_fresh_exit(True, call), {"shows": []})
        api._tunnel.renew.assert_called_once()
        # Direkt (ohne Tunnel) gibt es keinen neuen Ausgang: der Fehler geht weiter.
        with self.assertRaises(HTTPError):
            api._with_fresh_exit(False, Mock(side_effect=blocked))


class RouteTests(unittest.TestCase):
    def test_public_broadcasters_stay_direct(self):
        for url in ("https://on.orf.at/video/123", "https://www.ardmediathek.de/video/x",
                    "https://apasfiis.sf.apa.at/ipad/x.mp4", "https://www.zdf.de/serien/x"):
            self.assertFalse(app.uses_us_route(url), url)
        for url in ("https://tubitv.com/tv-shows/1", "https://pluto.tv/on-demand/x", "https://cinejoy.pk/watch/movie/1",
                    "https://notorf.at.example.com/x"):
            self.assertTrue(app.uses_us_route(url), url)

    def test_downloader_and_chrome_take_the_proxy_with_remote_name_resolution(self):
        args = app.command("https://tubitv.com/x", probe=True, proxy="socks5h://127.0.0.1:9001")
        self.assertEqual(args[args.index("--proxy") + 1], "socks5h://127.0.0.1:9001")
        self.assertEqual(args[args.index("--socket-timeout") + 1], "60")
        self.assertNotIn("--proxy", app.command("https://tubitv.com/x", probe=True))
        self.assertEqual(chrome_proxy_args("socks5h://127.0.0.1:9001"),
                         ["--proxy-server=socks5://127.0.0.1:9001",
                          "--host-resolver-rules=MAP * ~NOTFOUND , EXCLUDE 127.0.0.1"])
        self.assertEqual(chrome_proxy_args(None), [])

    def test_only_tubi_and_pluto_get_the_routed_request(self):
        routed = object()
        self.assertIs(providers.client_for("tubi", routed).request, routed)
        self.assertIs(providers.client_for("pluto", routed).request, routed)
        self.assertIsNot(providers.client_for("ORF", routed).request, routed)

    def test_refusals_over_the_route_are_explained(self):
        blocked = HTTPError("https://tubitv.com", 503, "x", {}, None)
        self.assertIn("blocks this route", providers.friendly_error(blocked, tunnel=True))
        self.assertIn("HTTP 503", providers.friendly_error(blocked))

    def test_switch_and_route_survive_a_restart(self):
        with tempfile.TemporaryDirectory() as folder:
            config.save(folder, {**config.DEFAULTS, "folder": folder, "us_access": True, "us_route": "wireguard"})
            loaded = config.load(folder)
            self.assertEqual((loaded["us_access"], loaded["us_route"]), (True, "wireguard"))
            (Path(folder) / "config.json").write_text('{"us_access": "yes", "us_route": "vpn"}', encoding="utf-8")
            loaded = config.load(folder)
            self.assertEqual((loaded["us_access"], loaded["us_route"]), (False, "tor"))


class ApiRouteTests(unittest.TestCase):
    """The switch on the Api side, with the tunnel and config.json replaced."""

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.api = app.Api.__new__(app.Api)
        self.api._settings = {**config.DEFAULTS, "folder": self.folder.name}
        self.api._events = []
        self.api._tunnel = tunnel.Tunnel(Path(self.folder.name) / "tunnel", Path(self.folder.name))
        self.api._save = lambda **changes: self.api._settings.update(changes) or self.api.settings()
        self.api._queue = None
        started = patch.object(self.api._tunnel, "start")
        self.start = started.start()
        self.addCleanup(started.stop)

    def test_switch_starts_and_stops_the_route(self):
        self.api.set_us_access(True)
        self.start.assert_called_once_with("tor")
        with patch.object(self.api._tunnel, "stop") as stop:
            self.assertFalse(self.api.set_us_access(False)["us_access"])
            stop.assert_called_once()

    def test_wireguard_file_is_stored_used_and_removed(self):
        self.api.set_us_access(True)
        settings = self.api.set_wireguard(WIREGUARD)
        self.assertEqual((settings["us_route"], settings["wireguard"]), ("wireguard", True))
        self.start.assert_called_with("wireguard")
        self.assertNotIn(KEY, str(settings))
        settings = self.api.remove_wireguard()
        self.assertEqual((settings["us_route"], settings["wireguard"]), ("tor", False))
        self.start.assert_called_with("tor")

    def test_invalid_wireguard_file_keeps_the_old_route(self):
        settings = self.api.set_wireguard("[Interface]\nAddress = 1")
        self.assertIn("PrivateKey", settings["wireguard_error"])
        self.assertEqual((settings["us_route"], settings["wireguard"]), ("tor", False))

    def test_tubi_refusing_a_direct_request_points_to_the_us_switch(self):
        refused = HTTPError("https://tubitv.com", 503, "x", {}, None)
        event = {}
        self.api._provider_error(event, "tubi", refused, routed=False)
        self.assertEqual(event["needs_us"], True)
        self.assertIn("Turn on “USA”", event["error"])
        event = {}
        self.api._provider_error(event, "tubi", refused, routed=True)
        self.assertNotIn("needs_us", event)
        self.assertIn("blocks this route", event["error"])

    def test_wireguard_route_needs_a_file(self):
        self.assertEqual(self.api.set_us_route("wireguard")["us_route"], "tor")

    def test_mediathek_links_bypass_the_route_and_a_missing_tunnel_is_an_error(self):
        self.api._settings["us_access"] = True
        self.assertIsNone(self.api._proxies("https://on.orf.at/video/1"))
        with self.assertRaises(tunnel.TunnelError):
            self.api._proxies("https://tubitv.com/x", wait=0)


if __name__ == "__main__":
    unittest.main()
