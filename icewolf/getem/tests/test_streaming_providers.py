import unittest
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

from yt_dlp.utils import ExtractorError

from getem.app import command, SEARCH_PROVIDERS, safe_download_log
from getem.extractors.pluto import GetemPlutoIE
from getem.providers import Pluto, client_for
from getem.providers import pluto as pluto_module


BOOT = {"sessionToken": "test-secret", "servers": {"stitcher": "https://cdn.pluto.tv"},
        "stitcherParams": "deviceType=web&jwt=old"}
SERIES = {"name": "Kitchen", "seasons": [
    {"number": 2, "episodes": [{"_id": "ep1", "slug": "day-one", "name": "Day one", "season": 2,
                               "number": 1, "duration": 60000}]},
    {"number": 3, "episodes": [{"_id": "ep2", "name": "Day two", "number": 1}]}]}


class PlutoTests(unittest.TestCase):
    def setUp(self):
        # Der Katalog wird je Weg gemerkt; jeder Test beginnt ohne.
        pluto_module.CATALOG.clear()
        self.addCleanup(pluto_module.CATALOG.clear)

    def test_catalogue_is_kept_per_route_and_an_empty_one_is_an_error(self):
        item = {"_id": "show", "type": "series", "name": "Kitchen"}
        request = Mock(side_effect=[BOOT, {"categories": [{"_id": "a", "items": [item]}]}])
        self.assertEqual(len(Pluto(request).search("kitchen")["shows"]), 1)
        # Zweite Suche mit neuem Client: der gemerkte Katalog, keine weitere Anfrage.
        self.assertEqual(Pluto(request).search("Kitch")["shows"][0]["id"], "show")
        self.assertEqual(request.call_count, 2)
        empty = Mock(side_effect=[BOOT, {"categories": [{"_id": "a", "items": []}]}])
        pluto_module.CATALOG.clear()
        with self.assertRaisesRegex(ValueError, "no catalogue"):
            Pluto(empty).search("kitchen")
        self.assertNotIn("us", pluto_module.CATALOG)

    def test_routes_have_separate_catalogues(self):
        self.assertEqual(Pluto().route, "direct")
        self.assertEqual(Pluto(Mock()).route, "us")

    def test_signed_manifest_credentials_do_not_reach_ui_log(self):
        text = safe_download_log("ERROR: HTTP 403 https://cdn.pluto.tv/video.m3u8?jwt=secret&device=foo failed")
        self.assertNotIn("secret", text)
        self.assertIn("HTTP 403", text)
        self.assertIn("video.m3u8", text)

    def test_provider_and_download_routing(self):
        self.assertIn("pluto", SEARCH_PROVIDERS)
        self.assertNotIn("plex", SEARCH_PROVIDERS)
        self.assertIsInstance(client_for("pluto"), Pluto)
        args = command("https://pluto.tv/on-demand/series/show/episode/ep1", probe=True)
        self.assertEqual(args[1:3], ["-m", "getem.downloader"])
        self.assertIn("--skip-download", args)

    def test_search_authentication_filter_dedup_and_limit_notice(self):
        item = {"_id": "show", "type": "series", "name": "Kitchen", "poster16_9": {"path": "https://img.example/a.jpg"}}
        request = Mock(side_effect=[BOOT, {"categories": [
            {"_id": "a", "items": [item, {"_id": "film", "type": "movie", "name": "Kitchen"}], "totalItemsCount": 110},
            {"_id": "b", "items": [item, {"_id": "other", "type": "series", "name": "Other"}]}]}])
        result = Pluto(request).search("kitchen")
        self.assertEqual([s["id"] for s in result["shows"]], ["show"])
        self.assertEqual(result["shows"][0]["wide"], "https://img.example/a.jpg")
        self.assertIn("may be missing", result["notice"])
        self.assertEqual(request.call_args.kwargs["headers"]["Authorization"], "Bearer test-secret")
        self.assertNotIn("test-secret", str(result))

    def test_category_pagination_and_repeated_page(self):
        item = {"_id": "show", "type": "series", "name": "Kitchen"}
        page = {"categories": [{"_id": str(i), "items": [item] if i == 0 else []} for i in range(100)]}
        request = Mock(side_effect=[BOOT, page, {"categories": []}])
        self.assertEqual(Pluto(request).search("Other")["shows"], [])
        self.assertIn("page=2", request.call_args.args[0])
        pluto_module.CATALOG.clear()
        with self.assertRaisesRegex(ValueError, "repeats"):
            Pluto(Mock(side_effect=[BOOT, page, page])).search("Kitchen")

    def test_seasons_metadata_and_stable_urls(self):
        result = Pluto(Mock(side_effect=[BOOT, SERIES])).episodes({"id": "show", "title": "Kitchen"})
        self.assertEqual([s["number"] for s in result["seasons"]], [2, 3])
        episode = result["seasons"][0]["episodes"][0]
        self.assertEqual(episode["dur"], 60)
        self.assertEqual(episode["url"], "https://pluto.tv/on-demand/series/show/episode/ep1")
        self.assertNotIn("test-secret", str(result))

    def test_stream_uses_boot_host_and_new_token(self):
        stream = Pluto(Mock(return_value=BOOT)).stream("ep1")
        parsed = urlsplit(stream)
        self.assertEqual(parsed.hostname, "cdn.pluto.tv")
        self.assertEqual(parsed.path, "/v2/stitch/hls/episode/ep1/master.m3u8")
        self.assertEqual(parse_qs(parsed.query)["jwt"], ["test-secret"])
        bad = {**BOOT, "servers": {"stitcher": "https://pluto.tv.evil.example"}}
        with self.assertRaises(ValueError):
            Pluto(Mock(return_value=bad)).stream("ep1")

    def test_bad_id_rejected_before_network(self):
        request = Mock()
        with self.assertRaises(ValueError):
            Pluto(request).episodes({"id": "../other?jwt=stolen", "title": "x"})
        request.assert_not_called()

    def test_resolver_selects_requested_episode_and_filters_drm(self):
        client = Pluto(Mock(side_effect=[BOOT, SERIES]))
        extractor = GetemPlutoIE()
        with patch("getem.extractors.pluto.Pluto", return_value=client), patch.object(
                extractor, "_extract_m3u8_formats_and_subtitles", return_value=(
                    [{"url": "https://cdn.pluto.tv/clear.m3u8"}, {"has_drm": True}], {})) as extract:
            result = extractor._real_extract("https://pluto.tv/en/on-demand/series/show/season/2/episode/day-one")
        self.assertEqual(result["id"], "ep1")
        self.assertEqual(len(result["formats"]), 1)
        self.assertEqual(result["title"], "Day one")
        self.assertIn("/episode/ep1/", extract.call_args.args[0])

    def test_resolver_missing_episode_does_not_download_another(self):
        client = Pluto(Mock(side_effect=[BOOT, SERIES]))
        with patch("getem.extractors.pluto.Pluto", return_value=client):
            with self.assertRaises(ExtractorError):
                GetemPlutoIE()._real_extract("https://pluto.tv/on-demand/series/show/episode/missing")

    def test_episode_requests_take_yt_dlps_connection_and_thus_the_us_route(self):
        """Regression: Boot und Staffeln liefen direkt statt über --proxy; US-Folgen scheiterten als „Region prüfen“."""
        extractor = GetemPlutoIE()
        # Antworten in Abrufreihenfolge: Gastzugang (Boot), dann die Staffeln.
        with patch.object(extractor, "_download_json", side_effect=[BOOT, SERIES]) as download, patch.object(
                extractor, "_extract_m3u8_formats_and_subtitles",
                return_value=([{"url": "https://cdn.pluto.tv/clear.m3u8"}], {})):
            result = extractor._real_extract("https://pluto.tv/on-demand/series/show/episode/ep1")
        self.assertEqual(result["id"], "ep1")
        self.assertEqual(download.call_count, 2)
        self.assertIn("boot.pluto.tv", download.call_args_list[0].args[0])


if __name__ == "__main__":
    unittest.main()
