import unittest
from unittest.mock import Mock

import io

from getem.providers import Mediathek, Tubi
from getem.providers.common import SORT_MODES, group_episodes, page_image, relevance, sort_shows


class CatalogTests(unittest.TestCase):
    def test_hells_kitchen_search_excludes_unrelated_recommendations(self):
        provider = Tubi()
        provider.get = Mock(return_value={"contents": {
            "other": {"id": 1, "type": "s", "title": "99 to Beat"},
            "uk": {"id": 2, "type": "s", "title": "Hell’s Kitchen UK"},
            "exact": {"id": 3, "type": "s", "title": "Hell's Kitchen"}}})
        result = provider.search("hells kitchen")
        self.assertEqual([s["id"] for s in result["shows"]], ["3", "2"])
        self.assertEqual(relevance("Hell’s Kitchen", "hells kitchen"), 0)
        self.assertIsNone(relevance("99 to Beat", "hells kitchen"))
        self.assertIsNone(relevance("Kitchen Nightmares", "hells kitchen"))

    def test_sorts_titles_and_years_with_unknown_year_last(self):
        shows = [{"id": "1", "title": "Zulu", "year": 2024},
                 {"id": "2", "title": "Alpha", "year": 2000}, {"id": "3", "title": "Beta"}]
        self.assertEqual([s["id"] for s in sort_shows(shows, "", SORT_MODES[1])], ["2", "3", "1"])
        self.assertEqual([s["id"] for s in sort_shows(shows, "", SORT_MODES[2])], ["1", "3", "2"])
        self.assertEqual([s["id"] for s in sort_shows(shows, "", SORT_MODES[3])], ["1", "2", "3"])
        self.assertEqual([s["id"] for s in sort_shows(shows, "", SORT_MODES[4])], ["2", "1", "3"])

    def test_tubi_search_keeps_images_and_text(self):
        provider = Tubi()
        provider.get = Mock(return_value={"contents": {"1": {
            "id": 1, "type": "s", "title": "Kitchen", "description": "Text", "tags": ["A", "B", "C", "D"],
            "ratings": [{"value": "TV-14"}], "landscape_images": ["https://img.example/w.jpg"],
            "posterarts": ["javascript:alert(1)", "https://img.example/p.jpg"]}}})
        show = provider.search("Kitchen")["shows"][0]
        self.assertEqual((show["wide"], show["poster"]), ("https://img.example/w.jpg", "https://img.example/p.jpg"))
        self.assertEqual((show["desc"], show["rating"], show["tags"]), ("Text", "TV-14", ["A", "B", "C"]))

    def test_tubi_search_survives_missing_image_fields(self):
        provider = Tubi()
        provider.get = Mock(return_value={"contents": {"1": {"id": 1, "type": "s", "title": "Kitchen", "ratings": []}}})
        show = provider.search("Kitchen")["shows"][0]
        self.assertIsNone(show["wide"])
        self.assertIsNone(show["rating"])

    def test_mediathek_search_counts_rows_and_uses_newest_for_preview(self):
        provider = Mediathek("ORF")
        provider.rows = Mock(return_value=([
            {"channel": "ORF", "topic": "Show", "description": "Neu", "url_website": "https://on.orf.at/video/2"},
            {"channel": "ORF", "topic": "Show", "description": "Alt", "url_website": "https://on.orf.at/video/1"}], False))
        show = provider.search("Show")["shows"][0]
        self.assertEqual((show["count"], show["desc"], show["page"]), (2, "Neu", "https://on.orf.at/video/2"))

    def test_page_image_reads_open_graph_tag(self):
        def opener(page):
            return lambda request, timeout: io.BytesIO(page)
        self.assertEqual(page_image("https://example.org/a", opener(
            b'<meta content="x" name="other"><meta property="og:image" content="https://i.example/a.jpg?a=1&amp;b=2">')),
            "https://i.example/a.jpg?a=1&b=2")
        self.assertIsNone(page_image("https://example.org/a", opener(b"<meta property='og:image' content='file:///etc/x'>")))
        self.assertIsNone(page_image("https://example.org/a", opener(b"<html></html>")))
        self.assertIsNone(page_image("file:///etc/passwd", opener(b"")))

    def test_tubi_anonymous_session_then_search(self):
        request = Mock(side_effect=[{"id": "key1", "key": "dGVzdA=="},
                                    {"access_token": "test-token"}, {"contents": {}}])
        provider = Tubi(request)
        self.assertEqual(provider.search("Kitchen")["shows"], [])
        self.assertEqual(request.call_count, 3)
        self.assertIn("/device/anonymous/signing_key", request.call_args_list[0].args[0])
        self.assertIn("X-Tubi-Signature=", request.call_args_list[1].args[0])
        self.assertEqual(request.call_args.kwargs["headers"]["Authorization"], "Bearer test-token")

    def test_seasons_and_episodes_in_order(self):
        seasons = group_episodes([
            {"url": "https://example.org/2", "season": 2, "number": 2, "title": "Two"},
            {"url": "https://example.org/1", "season": 2, "number": 1, "title": "One"},
            {"url": "https://example.org/3", "season": 3, "number": 1, "title": "Three"}])
        self.assertEqual([s["number"] for s in seasons], [2, 3])
        self.assertEqual([e["number"] for e in seasons[0]["episodes"]], [1, 2])

    def test_unknown_seasons_deduplicated_and_bad_urls_excluded(self):
        groups = group_episodes([{"url": "https://example.org/1", "title": "A"},
                                 {"url": "https://example.org/1", "title": "A"},
                                 {"url": "file:///local", "title": "Bad"}])
        self.assertEqual(groups[0]["title"], "No season")
        self.assertEqual(len(groups[0]["episodes"]), 1)

    def test_tubi_search_excludes_movies_and_preserves_same_name_different_shows(self):
        provider = Tubi()
        provider.get = Mock(return_value={"contents": {
            "1": {"id": 1, "type": "s", "title": "Kitchen", "year": 2005},
            "2": {"id": 2, "type": "s", "title": "Kitchen", "year": 2020},
            "3": {"id": 3, "type": "v", "title": "Kitchen movie"}}})
        self.assertEqual([show["id"] for show in provider.search("Kitchen")["shows"]], ["1", "2"])

    def test_tubi_loads_all_pages_and_all_seasons(self):
        provider = Tubi()
        first = [{"id": i, "episode_number": i, "title": str(i)} for i in range(1, 21)]
        provider.get = Mock(side_effect=[{"episodes_by_season": [
            {"season": 1, "episodes": list(range(21))}, {"season": 2, "episodes": [22]}]},
            {"children": [{"children": first}]},
            {"children": [{"children": [{"id": 21, "episode_number": 21}]}]},
            {"children": [{"children": [{"id": 22, "episode_number": 1}]}]}])
        result = provider.episodes({"id": "123", "title": "Kitchen"})
        self.assertEqual([len(s["episodes"]) for s in result["seasons"]], [21, 1])

    def test_tubi_partial_season_is_not_shown_as_complete(self):
        provider = Tubi()
        provider.get = Mock(side_effect=[{"episodes_by_season": [{"season": 1, "episodes": [1, 2]}]},
                                        {"children": [{"children": [{"id": 1}]}]}])
        with self.assertRaisesRegex(ValueError, "only partly loaded"):
            provider.episodes({"id": "123", "title": "Kitchen"})

    def test_mediathek_exact_show_and_channel_no_invented_seasons(self):
        provider = Mediathek("ORF")
        provider.rows = Mock(return_value=([
            {"channel": "ORF", "topic": "Show", "title": "Episode S02E03", "url_website": "https://on.orf.at/video/1"},
            {"channel": "ORF", "topic": "Show", "title": "Another", "url_website": "https://on.orf.at/video/2"},
            {"channel": "ORF", "topic": "Show extras", "title": "Trailer", "url_website": "https://on.orf.at/video/3"},
            {"channel": "ZDF", "topic": "Show", "title": "Other", "url_website": "https://zdf.de/video/4"}], False))
        result = provider.episodes({"id": "Show", "title": "Show"})
        self.assertEqual([s["number"] for s in result["seasons"]], [2, None])
        self.assertEqual(sum(len(s["episodes"]) for s in result["seasons"]), 2)

    def test_mediathek_fetches_next_page_and_reports_limit(self):
        page = [{"id": n} for n in range(200)]
        request = Mock(side_effect=[{"result": {"results": page}}, {"result": {"results": [{"id": 201}]}}])
        rows, limited = Mediathek("ORF", request).rows("Show", "topic", 400)
        self.assertEqual(len(rows), 201)
        self.assertFalse(limited)
        request = Mock(return_value={"result": {"results": page}})
        self.assertTrue(Mediathek("ORF", request).rows("Show", "topic", 200)[1])


if __name__ == "__main__":
    unittest.main()
