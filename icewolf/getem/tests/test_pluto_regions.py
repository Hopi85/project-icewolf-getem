import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from getem import app, config, tunnel
from getem.providers import pluto as pluto_module

REGIONAL = [{"id": "ds9", "provider": "pluto", "title": "Star Trek: Deep Space Nine"},
            {"id": "voy", "provider": "pluto", "title": "Star Trek: Voyager"}]
US = [*REGIONAL, {"id": "tng", "provider": "pluto", "title": "Star Trek: The Next Generation"},
      {"id": "other-id", "provider": "pluto", "title": "Star Trek: Voyager"}]


class PlutoRegionTests(unittest.TestCase):
    """Pluto: regional series direct, only-US series marked and routed through the US access."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        pluto_module.CATALOG.clear()
        self.addCleanup(pluto_module.CATALOG.clear)
        pluto_module.CATALOG["direct"] = (float("inf"), (REGIONAL, False))
        self.addCleanup(setattr, pluto_module, "US_CATALOG_FILE", None)
        pluto_module.US_CATALOG_FILE = Path(folder.name) / "pluto-us.json"
        self.api = app.Api.__new__(app.Api)
        self.api._settings = {**config.DEFAULTS, "folder": folder.name}
        self.api._tunnel = tunnel.Tunnel(Path(folder.name) / "tunnel", Path(folder.name))
        self.api._us_refresh = threading.Lock()
        self.api._pool = Mock()

    def search(self, query="star trek"):
        return {show["id"]: show.get("us_only", False) for show in self.api._pluto_search(query)["shows"]}

    def test_switch_on_adds_only_us_series_and_keeps_regional_ones_direct(self):
        self.api._settings["us_access"] = True
        pluto_module.CATALOG["us"] = (float("inf"), (US, False))
        # Gleicher Titel unter anderer ID gilt als regional vorhanden, nicht als zweite Serie.
        self.assertEqual(self.search(), {"ds9": False, "voy": False, "tng": True})
        self.api._pool.submit.assert_not_called()  # frischer Katalog: nichts nachzuladen
        client, routed = self.api._client("pluto", {"id": "ds9"})
        self.assertFalse(routed)

    def test_switch_on_answers_from_the_stored_us_catalogue_and_refreshes_once_in_the_background(self):
        self.api._settings["us_access"] = True
        # Noch nie geladen: die Suche wartet auf den US-Katalog, statt still nur die Region zu liefern.
        pluto_module.CATALOG["us"] = (0.0, (US, False))  # veraltet im Speicher, nichts auf der Platte
        with patch.object(self.api._tunnel, "proxies", return_value=("socks5h://x", "http://x")), \
                patch.object(pluto_module.Pluto, "_load_catalog", return_value=(US, False)):
            self.assertEqual(self.search(), {"ds9": False, "voy": False, "tng": True})
        self.api._pool.submit.assert_not_called()
        pluto_module.CATALOG["us"] = (0.0, (US, False))
        pluto_module._store_us_shows(US)
        self.assertEqual(self.search(), {"ds9": False, "voy": False, "tng": True})
        # Zwei Suchen, aber nur ein Auffrischen: das zweite wartet nicht als blockierter Arbeiter.
        self.assertEqual(self.api._pool.submit.call_count, 1)

    def test_switch_off_searches_only_your_region_and_us_series_ask_for_the_switch(self):
        pluto_module._store_us_shows(US)
        self.assertEqual(self.search(), {"ds9": False, "voy": False})
        event = {}
        try:
            self.api._client("pluto", {"id": "tng", "us_only": True})
        except app.NeedsUs as exc:
            self.api._provider_error(event, "pluto", exc, routed=False)
        self.assertEqual(event["needs_us"], True)
        self.assertIn("Turn on “USA”", event["error"])

    def test_downloads_of_regional_series_go_direct_even_with_the_switch_on(self):
        self.api._settings["us_access"] = True
        regional = "https://pluto.tv/on-demand/series/ds9/season/1/episode/e1"
        only_us = "https://pluto.tv/on-demand/series/tng/season/1/episode/e1"
        self.assertIsNone(self.api._proxies(regional))
        with patch.object(self.api._tunnel, "proxies", return_value=("socks5h://x", "http://x")):
            self.assertEqual(self.api._proxies(only_us), ("socks5h://x", "http://x"))
        self.assertEqual(pluto_module.series_id(only_us), "tng")


if __name__ == "__main__":
    unittest.main()
