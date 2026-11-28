import json
import re
import unittest
from unittest.mock import patch

import yt_dlp
from yt_dlp.extractor.generic import GenericIE
from yt_dlp.utils import ExtractorError, UnsupportedError

from getem import app
from getem.extractors.player_fallback import (GenericWithPlayerFallbackIE, browser_requests, byte_range_playlist,
                                             clean_title, own_requests, player_subtitles, playlist_candidates,
                                             request_headers, stream_info, video_candidates)

PAGE = "https://films.example/watch/movie/2657"
MASTER = """#EXTM3U
#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="aud",NAME="English",DEFAULT=YES,URI="audio-en/playlist.m3u8"
#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="aud",NAME="Kommentar",DEFAULT=NO,URI="audio-commentary/playlist.m3u8"
#EXT-X-STREAM-INF:BANDWIDTH=8000000,RESOLUTION=1920x1080,AUDIO="aud"
1080p/playlist.m3u8
#EXT-X-STREAM-INF:BANDWIDTH=800000,RESOLUTION=640x360,AUDIO="aud"
360p/playlist.m3u8
"""
MEDIA = """#EXTM3U
#EXT-X-TARGETDURATION:4
#EXT-X-MAP:URI="init.png"
#EXTINF:4.0,
seg-v0.png
#EXT-X-ENDLIST
"""


EVENT_TYPES = {"URL_REQUEST_START_JOB": 1, "HTTP_TRANSACTION_HTTP2_SEND_REQUEST_HEADERS": 2,
               "HTTP_TRANSACTION_READ_RESPONSE_HEADERS": 3}
PLAYER = ["referer: https://player.example/", "origin: https://player.example", "cookie: secret",
          "user-agent: Mozilla/5.0 HeadlessChrome/158.0.0.0"]


def netlog(*requests):
    """Chrome network log for (url, content type, sent headers[, received headers[, tab site]]) requests,
    one event per line."""
    lines = ['{"constants":{"logEventTypes":' + json.dumps(EVENT_TYPES) + ',"other":1},', '"events": [']
    for source, (url, content_type, sent, *more) in enumerate(requests):
        received = more[0] if more else []
        site = more[1] if len(more) > 1 else None
        start = {"url": url, "method": "GET", **({"network_isolation_key": f"{site} {site}"} if site else {})}
        for kind, params in ((1, start), (2, {"headers": sent}),
                             (3, {"headers": ["HTTP/1.1 200", f"content-type: {content_type}", *received]})):
            lines.append(json.dumps({"params": params, "source": {"id": source, "type": 1}, "type": kind}) + ",")
    return "\n".join(lines)


def extractor():
    ie = GenericWithPlayerFallbackIE()
    ie.set_downloader(yt_dlp.YoutubeDL({"quiet": True}))
    return ie


def serve(netlog, documents, title="Ein Film"):
    """Pretend the hidden browser loaded these playlists."""
    ie = extractor()
    patches = [
        patch.object(GenericIE, "_real_extract", side_effect=UnsupportedError(PAGE)),
        patch.object(ie, "_load_page", return_value=(title, netlog, [])),
        patch.object(ie, "_download_webpage", side_effect=lambda url, *a, **k: documents.get(url)),
    ]
    return ie, patches


# Nachgestellt nach movie2k → vinovo: der Film als eine MP4-Datei in Stücken, dazu ein Werbefenster.
MOVIE2K = "https://movie2k.cx/stream/quasimodo-2026-dHQzNzI2"
FILM = "https://fs-4e3c7c.vincdn.net/stream/3qq27y7wio1rnk/VgYL8AO5jwpTQtAqUpByfA/1795900011"
HEADLESS = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 HeadlessChrome/158.0.0.0 Safari/537.36"
VINOVO = ["referer: https://vinovo.to/", "origin: https://vinovo.to", f"user-agent: {HEADLESS}", "range: bytes=0-"]
TAB = "https://movie2k.cx"
VIDEO_LOG = [(MOVIE2K, "text/html", [], [], TAB),
             (FILM, "video/mp4", VINOVO, ["content-range: bytes 0-3849861/1007658211"], TAB),
             (FILM, "video/mp4", VINOVO, ["content-range: bytes 3849862-1007648767/1007658211"], TAB),
             ("https://cdn.example/preroll/clip.mp4", "video/mp4", VINOVO, ["content-length: 900000000"], TAB),
             ("https://thumb-ah.flixcdn.com/xc/f7/preview/big-720.mp4", "video/mp4", [],
              ["content-length: 1388052"], TAB),
             # Werbefenster nach dem Play-Klick: eigener Tab, eigene (Live-)Videos.
             ("https://edge-hls.doppiocdn.media/hls/1396/master/1396_auto.m3u8", "application/vnd.apple.mpegurl",
              [], [], "https://bluesacam.com"),
             ("https://cams.example/live.mp4", "video/mp4", [], ["content-length: 2000000000"], "https://bluesacam.com")]


class VideoFileTests(unittest.TestCase):
    def test_finds_the_film_file_with_exact_browser_headers_and_drops_adverts(self):
        requests = own_requests(browser_requests(netlog(*VIDEO_LOG)), MOVIE2K)
        self.assertEqual(playlist_candidates(requests), [])
        self.assertEqual(video_candidates(requests), [
            (FILM, {"Referer": "https://vinovo.to/", "Origin": "https://vinovo.to", "User-Agent": HEADLESS},
             1007658211, "video/mp4")])
        # Ohne Zuordnung zum Tab käme das Werbefenster durch.
        self.assertEqual(len(playlist_candidates(browser_requests(netlog(*VIDEO_LOG)))), 1)

    def test_video_file_becomes_a_normal_format_with_session_cookies(self):
        ie, patches = serve(netlog(*VIDEO_LOG), {}, title="Quasimodo, l&#39;âme de Paris - Kinofilm")
        cookies = [{"domain": ".vincdn.net", "name": "sid", "value": "1", "path": "/"},
                   {"domain": "movie2k.cx", "name": "other", "value": "2", "path": "/"}]
        patches[1] = patch.object(ie, "_load_page", return_value=("Quasimodo, l&#39;âme de Paris - Kinofilm",
                                                                  netlog(*VIDEO_LOG), cookies))
        probe = patch.object(ie, "_probe_file", return_value={"vcodec": "avc1", "acodec": "mp4a", "height": 720})
        with patches[0], patches[1], patches[2], probe, patch.object(ie, "_set_cookie") as set_cookie:
            info = ie._real_extract(MOVIE2K)
        [fmt] = info["formats"]
        self.assertEqual((fmt["url"], fmt["ext"], fmt["height"], fmt["filesize"]), (FILM, "mp4", 720, 1007658211))
        self.assertEqual(fmt["http_headers"]["User-Agent"], HEADLESS)
        self.assertEqual(info["title"], "Quasimodo, l'âme de Paris")
        set_cookie.assert_called_once_with(".vincdn.net", "sid", "1", path="/", secure=False)
        # In Abschnitten, damit mehrere Verbindungen parallel laden und Fortsetzen greift.
        self.assertEqual(fmt["protocol"], "m3u8_native")
        playlist = fmt["hls_media_playlist_data"]
        self.assertEqual(playlist.count("#EXT-X-BYTERANGE:"), 101)
        self.assertIn(f"#EXT-X-BYTERANGE:7658211@1000000000\n{FILM}", playlist)

    def test_byte_range_playlist_covers_the_file_without_gaps(self):
        ranges = re.findall(r"#EXT-X-BYTERANGE:(\d+)@(\d+)\nhttps://x/f", byte_range_playlist("https://x/f", 25, 10))
        self.assertEqual(ranges, [("10", "0"), ("10", "10"), ("5", "20")])
        self.assertTrue(byte_range_playlist("https://x/f", 25, 10).rstrip().endswith("#EXT-X-ENDLIST"))

    def test_playlist_wins_over_video_file(self):
        master = "https://cdn.other/x/master.m3u8"
        log = netlog(*VIDEO_LOG[:3], (master, "application/vnd.apple.mpegurl", PLAYER, [], TAB))
        ie, patches = serve(log, {master: MASTER})
        readable = patch.object(ie, "_master_readable", return_value=True)
        with patches[0], patches[1], patches[2], readable, patch.object(ie, "_video_file") as video_file:
            info = ie._real_extract(MOVIE2K)
        video_file.assert_not_called()
        self.assertTrue(all("m3u8" in f["url"] for f in info["formats"]))


class PlaylistDiscoveryTests(unittest.TestCase):
    def test_finds_playlists_by_content_type_or_name_with_sent_headers(self):
        log = netlog(("https://cdn.other/x/master.m3u8?t=1&s=2", "text/plain", []),
                     ("https://cdn.other/x/seg.png", "video/mp4", PLAYER),
                     ("https://proxy.other/p?u=Xy9", "application/vnd.apple.mpegurl", PLAYER),
                     ("https://cdn.other/x/master.m3u8?t=1&s=2", "text/plain", []))
        log += "\n" + '{"params":{"url":"https://cut.off/'  # abgebrochenes Protokoll
        self.assertEqual(playlist_candidates(browser_requests(log)), [
            ("https://cdn.other/x/master.m3u8?t=1&s=2", {}),
            ("https://proxy.other/p?u=Xy9", {"Referer": "https://player.example/", "Origin": "https://player.example",
                                            "User-Agent": "Mozilla/5.0 HeadlessChrome/158.0.0.0"}),
        ])

    def test_reads_tracks_from_ffmpeg_output(self):
        both = ("  Stream #0:0[0x1](und): Video: h264 (High) (avc1 / 0x31637661), yuv420p, 1920x1080 [SAR 1:1]\n"
                "  Stream #0:1[0x2](eng): Audio: aac (LC) (mp4a / 0x6134706D), 48000 Hz, stereo")
        self.assertEqual(stream_info(both), {"vcodec": "avc1", "acodec": "mp4a", "width": 1920, "height": 1080})
        self.assertEqual(stream_info("  Stream #0:0: Audio: aac (LC), 48000 Hz"), {"vcodec": "none", "acodec": "mp4a"})

    def test_headers_follow_browser_referrer_policy(self):
        self.assertEqual(request_headers(PAGE, "https://cdn.other/a.m3u8"),
                         {"Referer": "https://films.example/", "Origin": "https://films.example"})
        self.assertEqual(request_headers(PAGE, "https://films.example/a.m3u8"), {"Referer": PAGE})


class LanguageTests(unittest.TestCase):
    def test_finds_subtitles_in_player_json(self):
        data = {"total": 4, "subtitles": [
            {"url": "https://subs.example/sub/a", "language": "en", "type": "srt", "display": "Film.Eng.srt"},
            {"url": "https://subs.example/sub/b", "language": "en", "type": "srt"},
            {"url": "https://subs.example/sub/c", "language": "de", "type": "srt"},
            {"url": "https://subs.example/sub/d", "language": "sr", "type": "srt"}],
            "tracks": [{"file": "https://cdn.example/hr.vtt", "label": "Hrvatski"}],
            "poster": {"url": "https://img.example/p.jpg", "language": "en"}}
        found = player_subtitles(data)
        self.assertEqual({lang: tracks[0]["url"] for lang, tracks in found.items()},
                         {"en": "https://subs.example/sub/a", "de": "https://subs.example/sub/c",
                          "sr": "https://subs.example/sub/d", "hr": "https://cdn.example/hr.vtt"})
        self.assertEqual(found["hr"][0]["ext"], "vtt")

    def test_page_title_keeps_only_the_video_name(self):
        self.assertEqual(clean_title(
            "Mr. Robot (2015) » Filme und Serien stream online ｜Stream KinoGer film", "https://kinoger.com/stream/1.html"),
            "Mr. Robot (2015)")
        self.assertEqual(clean_title("Watch The Mosquito Bowl — 7Movies", "https://7movies.ws/m"),
                         "The Mosquito Bowl")
        self.assertEqual(clean_title("Cinejoy - Spider-Man: No Way Home", "https://cinejoy.pk/m"),
                         "Spider-Man: No Way Home")
        self.assertEqual(clean_title("Quasimodo, l&#39;âme de Paris online anschauen und downloaden - Kinofilm, "
                                     "Film Stream angucken", MOVIE2K), "Quasimodo, l'âme de Paris")
        self.assertEqual(clean_title("Inception Stream kostenlos in HD | Filmseite", "https://x.example/m"), "Inception")
        # Echte Titelwörter bleiben: kein Tätigkeitswort am Ende, oder der Titel besteht nur daraus.
        self.assertEqual(clean_title("Der Film", "https://x.example/m"), "Der Film")
        self.assertEqual(clean_title("Mainstream (2020)", "https://x.example/m"), "Mainstream (2020)")
        self.assertEqual(clean_title("Online", "https://x.example/m"), "Online")

    def test_prefers_german_and_keeps_english_audio(self):
        def chosen(*languages):
            formats = [{"format_id": "v", "url": "https://x/v", "ext": "mp4", "vcodec": "avc1", "acodec": "none",
                        "height": 1080}]
            formats += [{"format_id": f"a-{lang}", "url": f"https://x/{lang}", "ext": "mp4", "vcodec": "none",
                         "acodec": "mp4a", "language": lang} for lang in languages]
            args = app.format_args("MP4", None)
            ydl = yt_dlp.YoutubeDL({"quiet": True, "format": args[args.index("-f") + 1],
                                    "allow_multiple_audio_streams": True, "simulate": True})
            info = ydl.process_ie_result({"id": "1", "title": "t", "formats": formats}, download=False)
            return [f["format_id"] for f in info.get("requested_formats") or [info]]
        self.assertEqual(chosen("en", "de", "fr"), ["v", "a-de", "a-en"])
        self.assertEqual(chosen("de"), ["v", "a-de"])
        self.assertEqual(chosen("en", "fr")[0:1], ["v"])
        self.assertEqual(len(chosen("en", "fr")), 2)


class FallbackTests(unittest.TestCase):
    def test_known_pages_never_start_the_browser(self):
        ie = extractor()
        with patch.object(GenericIE, "_real_extract", return_value={"id": "1", "url": "https://x/v.mp4"}), \
                patch.object(ie, "_load_page") as load:
            ie._real_extract(PAGE)
        load.assert_not_called()

    def test_master_without_codecs_pairs_video_with_default_audio(self):
        # Eingebetteter Player lädt die Master-Playlist über einen Proxy ohne „m3u8“ im Namen.
        master = "https://proxy.other/p?u=master"
        log = netlog(("https://proxy.other/p?u=video", "application/vnd.apple.mpegurl", PLAYER),
                     (master, "application/x-mpegURL", PLAYER))
        ie, patches = serve(log, {master: MASTER, "https://proxy.other/p?u=video": MEDIA})
        with patches[0], patches[1], patches[2], patch.object(ie, "_probe_playlist") as probe:
            info = ie._real_extract(PAGE)
        probe.assert_not_called()
        videos = [f for f in info["formats"] if f.get("height")]
        audio = [f for f in info["formats"] if f.get("vcodec") == "none"]
        self.assertEqual({f["height"] for f in videos}, {1080, 360})
        self.assertTrue(all(f.get("acodec") == "none" for f in videos))
        best_audio = max(audio, key=lambda f: f["language_preference"])
        self.assertTrue(best_audio["url"].endswith("audio-en/playlist.m3u8"))
        self.assertEqual((info["id"], info["title"]), ("2657", "Ein Film"))
        self.assertEqual(videos[0]["http_headers"]["Referer"], "https://player.example/")
        self.assertNotIn("Cookie", videos[0]["http_headers"])

    def test_without_master_every_track_is_labelled(self):
        urls = ["https://cdn.other/v/playlist.m3u8", "https://cdn.other/a/playlist.m3u8",
                "https://cdn.other/muxed/playlist.m3u8"]
        tracks = {urls[0]: {"vcodec": "h264", "acodec": "none", "height": 1080},
                  urls[1]: {"vcodec": "none", "acodec": "aac"},
                  urls[2]: {"vcodec": "h264", "acodec": "aac", "height": 720}}
        ie, patches = serve(netlog(*((u, "", []) for u in urls)), dict.fromkeys(urls, MEDIA))
        with patches[0], patches[1], patches[2], \
                patch.object(ie, "_probe_playlist", side_effect=lambda url, *a: tracks[url]):
            formats = ie._real_extract(PAGE)["formats"]
        self.assertEqual([(f["vcodec"], f["acodec"]) for f in formats],
                         [("h264", "none"), ("none", "aac"), ("h264", "aac")])
        self.assertEqual(len({f["format_id"] for f in formats}), 3)

    def test_explains_drm_only_and_empty_pages(self):
        url = "https://cdn.other/drm/master.m3u8"
        drm = MASTER.replace("#EXTM3U", '#EXTM3U\n#EXT-X-SESSION-KEY:METHOD=SAMPLE-AES,URI="skd://k",KEYFORMAT="com.apple.streamingkeydelivery"')
        ie, patches = serve(netlog((url, "", [])), {url: drm})
        with patches[0], patches[1], patches[2], self.assertRaisesRegex(ExtractorError, "DRM"):
            ie._real_extract(PAGE)
        ie, patches = serve("", {})
        with patches[0], patches[1], patches[2], self.assertRaises(UnsupportedError):
            ie._real_extract(PAGE)

    def test_self_scrambled_stream_fails_before_download(self):
        master = "https://cdn.other/s/master.m3u8"
        ie, patches = serve(netlog((master, "", [])), {master: MASTER, "https://cdn.other/s/360p/playlist.m3u8": MEDIA})
        with patches[0], patches[1], patches[2], \
                patch.object(ie, "_probe_playlist", return_value={"vcodec": "none", "acodec": "none"}), \
                self.assertRaisesRegex(ExtractorError, "DRM"):
            ie._real_extract(PAGE)



if __name__ == "__main__":
    unittest.main()
