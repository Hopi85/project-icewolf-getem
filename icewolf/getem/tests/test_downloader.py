import tempfile
import unittest
from pathlib import Path

import yt_dlp

from getem import app
from getem.downloader import SubtitlesToUtf8PP, add_extractors, mp4_holds, subtitle_choice
from getem.extractors.episode_lists import GenericWithEpisodeListsIE
from getem.extractors.player_fallback import GenericWithPlayerFallbackIE
from getem.extractors.pluto import GetemPlutoIE
from getem.extractors.tiktok import TikTokIE

PAGE = "https://films.example/watch/movie/2657"


class DownloaderTests(unittest.TestCase):
    def test_croatian_falls_back_to_closest_language(self):
        self.assertEqual(subtitle_choice(["fr", "en-GB", "en", "de-DE", "sr-Cyrl", "sr-Latn"]), ["en", "de-DE", "sr-Latn"])
        self.assertEqual(subtitle_choice(["hr", "sr", "bs"]), ["hr"])
        self.assertEqual(subtitle_choice(["fr"]), [])

    def test_old_subtitle_files_become_utf8(self):
        with tempfile.TemporaryDirectory() as folder:
            croatian, german = Path(folder) / "film.sr.srt", Path(folder) / "film.de.srt"
            cue = "1\r\n00:00:01,000 --> 00:00:02,000\r\n{}\r\n"
            croatian.write_bytes(cue.format("Čuješ li, đače? Šuma!").encode("cp1250"))
            german.write_text(cue.format("Grüße aus Köln"), encoding="utf-8")
            info = {"requested_subtitles": {"sr": {"filepath": str(croatian)}, "de": {"filepath": str(german)}}}
            pp = SubtitlesToUtf8PP(yt_dlp.YoutubeDL({"quiet": True}))
            pp.run(info)
            self.assertIn("Čuješ li, đače? Šuma!", croatian.read_text(encoding="utf-8"))
            self.assertIn("Grüße aus Köln", german.read_text(encoding="utf-8"))

    def test_mp4_only_for_codecs_mp4_players_handle(self):
        video = {"vcodec": "avc1.640028", "acodec": "none"}
        aac, opus = {"vcodec": "none", "acodec": "mp4a.40.2"}, {"vcodec": "none", "acodec": "opus"}
        self.assertTrue(mp4_holds([video, aac, aac]))
        self.assertFalse(mp4_holds([video, aac, opus]))
        self.assertFalse(mp4_holds([video, {"vcodec": "none", "acodec": None}]))

    def test_one_downloader_registers_every_extractor_and_app_uses_it(self):
        ydl = yt_dlp.YoutubeDL({"quiet": True}, auto_init=False)
        add_extractors(ydl)
        self.assertIsInstance(ydl.get_info_extractor("Generic"), GenericWithEpisodeListsIE)
        self.assertIsInstance(ydl.get_info_extractor("Generic"), GenericWithPlayerFallbackIE)
        self.assertIsInstance(ydl.get_info_extractor("TikTok"), TikTokIE)
        self.assertEqual(list(ydl._ies)[-1], "Generic")

        # So wählt yt-dlp: der erste eingetragene Extractor, dessen _VALID_URL passt.
        def chosen(url):
            return next(type(ydl.get_info_extractor(key)) for key, ie in ydl._ies.items() if ie.suitable(url))
        self.assertIs(chosen("https://pluto.tv/de/on-demand/series/show/season/1/episode/ep1"), GetemPlutoIE)
        self.assertIs(chosen("https://kinoger.com/stream/3172-mr-robot-staffel-1-2015.html#s1e2"), GenericWithEpisodeListsIE)
        self.assertIs(chosen("https://www.tiktok.com/@user/video/7692006006376762645"), TikTokIE)
        self.assertIs(chosen(PAGE), GenericWithEpisodeListsIE)

        with tempfile.TemporaryDirectory() as folder:
            args = app.command(PAGE, folder=Path(folder))
        self.assertEqual(args[1:3], ["-m", "getem.downloader"])
        self.assertEqual(app.command(PAGE, probe=True)[1:3], ["-m", "getem.downloader"])


if __name__ == "__main__":
    unittest.main()
