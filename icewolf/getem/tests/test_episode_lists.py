import json
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest.mock import Mock, patch

import yt_dlp
from yt_dlp.utils import ExtractorError

from getem.extractors.episode_lists import GenericWithEpisodeListsIE, load_sites, series_table, show_id
from getem.extractors.player_fallback import GenericWithPlayerFallbackIE

PAGES = Path(__file__).parent / "pages"
KINOGER = "https://kinoger.com/stream/3172-mr-robot-staffel-1-2015.html"
EXAMPLE = "https://serien.example/serie/4711-dark"
# So steht es auch in der README: Folgen als HTML-Links mit Staffel- und Folgennummer.
EXAMPLE_SITE = {"address": "serien.example/serie/",
                "pattern": r'data-season="(?P<season>\d+)" data-episode="(?P<episode>\d+)" href="(?P<url>[^"]+)"',
                "hosters": ["dropload.co", "voe.sx"]}


def page(name):
    return (PAGES / name).read_text(encoding="utf-8")


def sites_file(folder, *entries, raw=None):
    path = Path(folder) / "sites.json"
    path.write_text(raw if raw is not None else json.dumps({"sites": list(entries)}), encoding="utf-8")
    return path


def extractor(sites=None):
    ie = GenericWithEpisodeListsIE()
    ie.set_downloader(yt_dlp.YoutubeDL({"quiet": True}))
    ie.sites_file = sites or Path("fehlt/sites.json")
    return ie


def extract(ie, url, html):
    """Run the extractor on a saved page; yt-dlp's Generic is replaced by a stand-in."""
    with patch.object(ie, "_html_page", return_value=(url.split("#")[0], html)), \
            patch.object(GenericWithPlayerFallbackIE, "_real_extract", return_value="generic") as generic:
        return ie._real_extract(url), generic


class GeneralPatternTests(unittest.TestCase):
    def test_kinoger_page_without_site_specific_rules(self):
        table = series_table(page("kinoger-mr-robot.html"), KINOGER)
        self.assertEqual(Counter(season for season, _ in table), {1: 10, 2: 11, 3: 10, 4: 13})
        # Alle vier Anbieter je Folge, in der bewährten Reihenfolge.
        self.assertEqual([url.split("/")[2] for url in table[(1, 2)]],
                         ["kinoger.pw", "dropload.co", "fsst.online", "playmogo.com"])

    def test_single_video_page_is_no_series(self):
        # Bilder, gemischte Anbieter und Listen mit nur einer Folge zählen nicht.
        self.assertEqual(series_table(page("einzelvideo.html"), "https://filme.example/film/1972-der-pate"), {})

    def test_series_id_comes_from_the_page_number(self):
        self.assertEqual(show_id(KINOGER), "3172")
        self.assertEqual(show_id("https://serien.example/serie/4711/dark"), "4711")
        self.assertIsNone(show_id("https://serien.example/serie/dark"))


class ExtractorTests(unittest.TestCase):
    def test_series_page_lists_every_episode(self):
        result, generic = extract(extractor(), KINOGER, page("kinoger-mr-robot.html"))
        generic.assert_not_called()
        self.assertEqual((result["_type"], result["id"], result["title"]), ("playlist", "3172", "Mr. Robot (2015)"))
        self.assertEqual(len(result["entries"]), 44)
        second = result["entries"][1]
        self.assertEqual((second["id"], second["url"], second["season_number"], second["episode_number"]),
                         ("3172-s01e02", KINOGER + "#s1e2", 1, 2))

    def test_episode_falls_back_to_next_hoster(self):
        ie = extractor()
        with patch.object(ie, "_extract_from_player", side_effect=[
                ExtractorError("403"), {"id": "x", "title": "x", "formats": []}]) as player:
            info, _ = extract(ie, KINOGER + "#s1e2", page("kinoger-mr-robot.html"))
        self.assertEqual([call.args[0] for call in player.call_args_list],
                         ["https://kinoger.pw/e/o3tWNC6UZhmMJ", "https://dropload.co/e/ni42z93wohhz"])
        self.assertEqual((info["id"], info["title"], info["episode_number"]), ("3172-s01e02", "Mr. Robot (2015) S01E02", 2))

    def test_other_pages_go_to_generic_unchanged(self):
        ie = extractor()
        result, generic = extract(ie, "https://filme.example/film/1972-der-pate", page("einzelvideo.html"))
        self.assertEqual(result, "generic")
        # Direktlinks lädt die Vorprüfung nicht herunter, sie gehen gleich an Generic.
        video = Mock(headers={"Content-Type": "video/mp4"}, url="https://cdn.example/pate.mp4")
        with patch.object(ie, "_request_webpage", return_value=video), patch.object(ie, "_webpage_read_content") as read:
            self.assertIsNone(ie._html_page("https://cdn.example/pate.mp4"))
        read.assert_not_called()


class SitesTests(unittest.TestCase):
    def test_entry_makes_an_unknown_page_a_series(self):
        html = page("serien-beispiel.html")
        self.assertEqual(series_table(html, EXAMPLE), {})
        with tempfile.TemporaryDirectory() as folder:
            ie = extractor(sites_file(folder, EXAMPLE_SITE))
            result, _ = extract(ie, EXAMPLE, html)
            table = ie._series(EXAMPLE, html)
        self.assertEqual([entry["id"] for entry in result["entries"]],
                         ["4711-s01e01", "4711-s01e02", "4711-s01e03", "4711-s02e01", "4711-s02e02", "4711-s02e03"])
        # Anbieter-Reihenfolge aus dem Eintrag; Lücken eines Anbieters füllt der andere.
        self.assertEqual(table[(1, 1)], ["https://dropload.co/e/x1e1", "https://voe.sx/e/d1a01"])
        self.assertEqual(table[(1, 2)], ["https://voe.sx/e/d1a02"])
        self.assertEqual(table[(2, 3)], ["https://dropload.co/e/x2e3?ref=serien&hd=1"])

    def test_entry_takes_precedence_over_the_general_pattern(self):
        only_dropload = {"address": "https://www.kinoger.com/stream/", "pattern": r"go\.show\(\d+,(?P<lists>\[\[.*?\]\])"}
        with tempfile.TemporaryDirectory() as folder:
            table = extractor(sites_file(folder, only_dropload))._series(KINOGER, page("kinoger-mr-robot.html"))
        self.assertEqual(len(table), 44)
        self.assertEqual({url.split("/")[2] for urls in table.values() for url in urls}, {"dropload.co"})

    def test_faulty_entry_is_reported_and_skipped(self):
        cases = [
            ({"raw": "{\"sites\": [\n{\"address\": \"x\",}]}"}, "is not valid JSON in line 2"),
            ({"raw": "[]"}, "{\"sites\": [ … ]}"),
            ({**EXAMPLE_SITE, "pattern": "(?P<url>[^\"]+"}, "entry 1 (serien.example/serie/): pattern is not a valid"),
            ({**EXAMPLE_SITE, "pattern": "href=\"([^\"]+)\""}, "(?P<lists>…) or (?P<url>…)"),
            ({**EXAMPLE_SITE, "hosters": "voe.sx"}, "hosters must be a list"),
            ({"adress": "serien.example", "pattern": "(?P<url>x)"}, "unknown key adress"),
        ]
        for case, message in cases:
            with self.subTest(message), tempfile.TemporaryDirectory() as folder:
                path = sites_file(folder, raw=case["raw"]) if "raw" in case else sites_file(folder, case)
                sites, problems = load_sites(path)
                self.assertEqual(sites, [])
                self.assertIn(message, problems[0])
                # Die Linkprüfung meldet den Eintrag und versucht die Seite mit dem allgemeinen Muster.
                ie = extractor(path)
                with patch.object(ie, "report_warning") as warning:
                    table = ie._series(KINOGER, page("kinoger-mr-robot.html"))
                self.assertEqual(len(table), 44)
                self.assertIn(message, warning.call_args.args[0])

    def test_valid_entries_still_apply_next_to_a_faulty_one(self):
        with tempfile.TemporaryDirectory() as folder:
            ie = extractor(sites_file(folder, {"address": "kaputt.example", "pattern": "("}, EXAMPLE_SITE))
            with patch.object(ie, "report_warning") as warning:
                table = ie._series(EXAMPLE, page("serien-beispiel.html"))
        self.assertEqual(len(table), 6)
        self.assertIn("entry 1 (kaputt.example)", warning.call_args.args[0])

    def test_missing_file_means_general_pattern_only(self):
        self.assertEqual(load_sites(Path("fehlt/sites.json")), ([], []))


if __name__ == "__main__":
    unittest.main()
