import subprocess
import threading
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from getem import app, download_log


class DownloaderTests(unittest.TestCase):
    def test_progress_with_and_without_estimates(self):
        self.assertEqual(app.parse_progress("GETEM: 26.5%| 2.10MiB/s| 03:20"), (26.5, "2.10MiB/s", "03:20"))
        self.assertEqual(app.parse_progress("GETEM: NA%|NA|NA"), (None, "estimating", "estimating"))

    def test_general_web_links_and_reject_invalid_urls(self):
        for url in ("https://youtu.be/abc", "https://www.youtube.com/watch?v=abc",
                    "https://tubitv.com/tv-shows/458285/s02-e01-day-one",
                    "https://www.tiktok.com/@kalizer666/video/7692006006376762645?is_from_webapp=1&sender_device=pc",
                    "https://vm.tiktok.com/abc", "https://cinejoy.pk/watch/movie/310131",
                    "https://media.example.org/movie.mp4?token=a&b=c",
                    "https://media.example.org/master.m3u8", "http://media.example.org:8080/stream.mpd"):
            self.assertEqual(app.validate_url(url), url)
        for url in ("file:///tmp/video", "javascript:alert(1)", "ftp://example.org/a.mp4",
                    "https:///missing-host", "https://example.org:bad/a", "https://example.org:99999/a",
                    "https://example.org/a b", "https://example.org/a\nb", "https://user:pass@youtube.com/x", ""):
            with self.assertRaises(ValueError):
                app.validate_url(url)

    def test_reveal_quotes_only_the_path_for_explorer(self):
        path = r"C:\Getem\downloads\Quasimodo, l'âme de Paris [x].mp4"
        self.assertEqual(app.reveal_command(path), f'explorer /select,"{path}"')

    def test_download_keeps_url_as_single_argument_and_limits_both_formats(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            binary = root / "source.exe"
            binary.write_bytes(b"test fixture")
            with patch.object(app, "ROOT", root), patch.dict("sys.modules", {
                "imageio_ffmpeg": Mock(get_ffmpeg_exe=lambda: str(binary))
            }):
                url = "https://youtube.com/watch?v=abc&list=test"
                args = app.command(url, folder=root / "with spaces", quality="Up to 720p", parts=root / "teile")
            self.assertEqual(args[-2:], ["--", url])
            self.assertIn(f"temp:{root / 'teile'}", args)
            self.assertEqual(args[args.index("-f") + 1], "bv[height<=720]+ba[language^=de]+ba[language^=en]/bv[height<=720]+ba[language^=de]/bv[height<=720]+ba/b[height<=720]/wv+ba/w")
            self.assertEqual(args[args.index("--merge-output-format") + 1], "mp4/mkv")
            self.assertIn("--no-playlist", args)
            self.assertEqual(args[args.index("--concurrent-fragments") + 1], "20")
            self.assertTrue(Path(args[args.index("--ffmpeg-location") + 1]).exists())

    def test_format_choice(self):
        mp4 = app.format_args("MP4", 720)
        self.assertEqual(mp4[mp4.index("--merge-output-format") + 1], "mp4/mkv")
        self.assertIn("res,vcodec:h264,acodec:aac", mp4)
        mkv = app.format_args("MKV", None)
        self.assertEqual(mkv[mkv.index("-f") + 1], "bv+ba[language^=de]+ba[language^=en]/bv+ba[language^=de]/bv+ba/b")
        self.assertEqual(mkv[mkv.index("--remux-video") + 1], "mkv")
        # MKV bettet Untertitel ein (ohne lose .srt), MP4 legt sie daneben.
        self.assertIn("--embed-subs", mkv)
        self.assertNotIn("--write-subs", mkv)
        self.assertIn("--write-subs", mp4)
        self.assertNotIn("--embed-subs", mp4)
        mp3 = app.format_args("MP3 (audio only)", 720)
        self.assertEqual(mp3[mp3.index("--audio-format") + 1], "mp3")
        self.assertNotIn("height", " ".join(mp3))

    def test_bundled_deno_is_the_javascript_runtime(self):
        with tempfile.TemporaryDirectory() as folder:
            deno = Path(folder) / ".tools" / ("deno" + app.EXE)
            deno.parent.mkdir()
            deno.touch()
            with patch.object(app, "ROOT", Path(folder)):
                args = app.command("https://youtu.be/abc", probe=True)
            self.assertEqual(args[args.index("--js-runtimes") + 1], f"deno:{deno}")

    def test_probe_does_not_require_ffmpeg(self):
        args = app.command("https://youtu.be/abc", probe=True)
        self.assertIn("--skip-download", args)
        self.assertNotIn("--ffmpeg-location", args)

    def test_finished_ids_ignore_partial_files(self):
        with tempfile.TemporaryDirectory() as folder:
            for name in ("A [11].mkv", "B [22].fhlsv6-1044-1.mp4.part", "B [22].fhlsv6-1044-1.mp4.part-Frag9.part",
                         "C [33].f137.mp4", "D.mkv", "E [44].mp4"):
                (Path(folder) / name).touch()
            self.assertEqual(app.finished_ids(folder), ["11", "44"])
        self.assertEqual(app.finished_ids(Path(folder) / "fehlt"), [])

    def test_error_text_prefers_last_error_line(self):
        self.assertEqual(app.error_text(["[info] x", "ERROR: This video is DRM protected", "more"]),
                         "DRM-protected, no unprotected stream available.")
        self.assertEqual(app.error_text(["ERROR: Unsupported URL: https://x"]), "No supported video on this page.")
        self.assertEqual(app.error_text([]), "Download failed.")

    def test_error_text_names_the_missing_part_not_the_follow_up(self):
        # Echte Zeilen aus "Scrooge" (cinejoy.pk/watch/movie/13765): ein Teil kommt dauerhaft mit 503.
        for follow_up in (ERRNO_2.format(16), "ERROR: fragment 57 not found, unable to continue"):
            with self.subTest(follow_up=follow_up):
                self.assertEqual(app.error_text([*SCROOGE[:-1], follow_up]),
                                 "The site does not deliver part of the video (server error 503). "
                                 "Please try again later.")
        self.assertIn("limits requests", app.error_text([GOT_503.replace("503: Service Unavailable", "429: Too Many Requests")
                                                  + ". Giving up after 3 retries", "ERROR: fragment 9 not found, unable to continue"]))
        # Ein eigener, späterer Fehler bleibt die Ursache.
        self.assertIn("DRM", app.error_text([*SCROOGE[:3], "ERROR: This video is DRM protected"]))


PART = r"C:\Users\V\Downloads\Scrooge [13765].mp4.part"
GOT_503 = "[download] Got error: HTTP Error 503: Service Unavailable"
# So kommen die Zeilen aus yt-dlp an (der Textmodus trennt den Wagenrücklauf hinter "ERROR: " ab).
ERRNO_2 = f"ERROR: Unable to download video: [Errno 2] No such file or directory: '{PART}-Frag{{}}'"
SCROOGE = ["[hlsnative] Total fragments: 1714", f"[download] Destination: {PART[:-5]}",
           f"[download] {PART}-Frag73 has already been downloaded",
           f"{GOT_503}. Retrying (1/3)...", f"{GOT_503}. Retrying (1/3)...", f"{GOT_503}. Retrying (2/3)...",
           f"{GOT_503}. Retrying (3/3)...", "ERROR:", f"{GOT_503}. Giving up after 3 retries",
           "ERROR: fragment 57 not found, unable to continue", "ERROR:", f"{GOT_503}. Giving up after 3 retries"]


class DownloadLogTests(unittest.TestCase):
    def test_failure_of_an_attempt(self):
        self.assertEqual(download_log.fragment_failure(SCROOGE), (57, "HTTP Error 503: Service Unavailable"))
        self.assertEqual(download_log.fragment_failure(SCROOGE[:9]), (None, "HTTP Error 503: Service Unavailable"))
        self.assertIsNone(download_log.fragment_failure(["ERROR: Video unavailable"]))
        # Echte Zeile aus dem ersten Scrooge-Versuch mit 20 Verbindungen.
        self.assertEqual(download_log.fragment_failure([*SCROOGE[:9], ERRNO_2.format(30)]),
                         (30, "HTTP Error 503: Service Unavailable"))

    def test_summary_bundles_retries_and_drops_empty_errors(self):
        summary = download_log.LogSummary()
        shown = [entry for line in SCROOGE for entry in summary.line(line)] + summary.flush()
        self.assertEqual(shown, ["[hlsnative] Total fragments: 1714", f"[download] Destination: {PART[:-5]}",
                                 "1 part already there", "server error 503: 4 retries, 1 part given up",
                                 "Part 57 is missing (server error 503) – download stops",
                                 "server error 503: 1 part given up"])

    def test_summary_shows_progress_every_ten_percent(self):
        summary = download_log.LogSummary()
        summary.line(f"{GOT_503}. Retrying (1/3)...")
        shown = [entry for percent in (0.4, 3.0, 10.2, 14.0, 27.5, 100.0) for entry in summary.progress(percent)]
        # Nächste Datei (z. B. Tonspur) zählt wieder von vorn.
        shown += summary.line(f"[download] Destination: {PART[:-5]}") + summary.progress(12.0)
        self.assertEqual(shown, ["server error 503: 1 retry", "Progress: 10 %", "Progress: 20 %",
                                 f"[download] Destination: {PART[:-5]}", "Progress: 10 %"])


class FakeProcess:
    """Stands in for yt-dlp: blocks until released or killed."""
    pid = 4321

    def __init__(self, code=0):
        self.code = code
        self.release = threading.Event()
        self.killed = False
        self.stdout = self

    def __iter__(self):
        self.release.wait(5)
        return iter(["GETEM: 50.0%|1MiB/s|00:10\n", "GETEM_FILE:C:\\Videos\\Pilot [42].mkv\n"])

    def close(self):
        pass

    def poll(self):
        return None if not self.release.is_set() else self.code

    def wait(self):
        return self.code

    def kill_now(self):
        self.killed = True
        self.code = 1
        self.release.set()


class QueueTests(unittest.TestCase):
    def setUp(self):
        self.processes = []
        popen = patch.object(subprocess, "Popen", side_effect=self.spawn)
        kill = patch.object(app.DownloadQueue, "kill", side_effect=lambda process: process and process.kill_now())
        popen.start()
        kill.start()
        self.addCleanup(popen.stop)
        self.addCleanup(kill.stop)
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.queue = app.DownloadQueue(build_command=lambda *args: ["fake"])
        self.addCleanup(self.queue.shutdown)
        self.codes = []

    def spawn(self, *args, **kwargs):
        process = FakeProcess(self.codes.pop(0) if self.codes else 0)
        self.processes.append(process)
        return process

    def add(self, name):
        return self.queue.add({"url": "https://example.org/" + name, "title": name}, self.folder.name, "Up to 720p")

    def status(self):
        return {item["title"]: item["status"] for item in self.queue.snapshot()["items"]}

    def wait_for(self, condition):
        for _ in range(500):
            if condition():
                return
            time.sleep(0.01)
        self.fail(f"Zustand nicht erreicht: {self.status()}")

    def running(self, count):
        self.wait_for(lambda: len(self.processes) == count)

    def test_failed_item_does_not_stop_the_next(self):
        self.codes = [1, 0]
        self.add("a")
        self.add("b")
        self.running(1)
        self.processes[0].release.set()
        self.running(2)
        self.processes[1].release.set()
        self.wait_for(lambda: self.status() == {"a": "failed", "b": "done"})

    def test_cancel_current_starts_next_and_keeps_rest(self):
        first = self.add("a")
        self.add("b")
        self.add("c")
        self.running(1)
        self.queue.cancel(first)
        self.running(2)
        self.assertTrue(self.processes[0].killed)
        self.wait_for(lambda: self.status() == {"a": "cancelled", "b": "run", "c": "wait"})

    def test_cancel_waiting_item_keeps_it_as_cancelled(self):
        self.add("a")
        second = self.add("b")
        self.add("c")
        self.running(1)
        self.queue.cancel(second)
        self.assertEqual(self.status(), {"a": "run", "b": "cancelled", "c": "wait"})
        self.assertFalse(self.processes[0].killed)

    def test_cancel_all_stops_current_and_cancels_waiting(self):
        self.add("a")
        self.add("b")
        self.add("c")
        self.running(1)
        self.queue.cancel_all()
        self.wait_for(lambda: self.status() == {"a": "cancelled", "b": "cancelled", "c": "cancelled"})
        self.assertEqual(len(self.processes), 1)

    def test_retry_requeues_cancelled_item(self):
        first = self.add("a")
        self.running(1)
        self.queue.cancel(first)
        self.wait_for(lambda: self.status() == {"a": "cancelled"})
        self.queue.retry(first)
        self.running(2)
        self.wait_for(lambda: self.status() == {"a": "run"})

    def test_items_can_be_added_while_downloading(self):
        self.add("a")
        self.running(1)
        self.add("b")
        self.processes[0].release.set()
        self.running(2)
        self.processes[1].release.set()
        self.wait_for(lambda: self.status() == {"a": "done", "b": "done"})

    def test_clear_finished_keeps_open_items(self):
        self.codes = [1]
        self.add("a")
        self.add("b")
        self.running(1)
        self.processes[0].release.set()
        self.running(2)
        self.queue.clear_finished()
        self.assertEqual(self.status(), {"a": "failed", "b": "run"})
        self.processes[1].release.set()
        self.wait_for(lambda: self.status() == {"a": "failed", "b": "done"})
        self.queue.clear_finished()
        self.assertEqual(self.status(), {"a": "failed"})

    @unittest.skipUnless(app.os.name == "nt", "Windows process-tree cancellation")
    def test_finished_item_keeps_its_file_for_play_and_reveal(self):
        self.add("Pilot")
        self.running(1)
        self.processes[0].release.set()
        self.wait_for(lambda: self.status() == {"Pilot": "done"})
        self.assertEqual(self.queue.snapshot()["items"][0]["file"], "C:\\Videos\\Pilot [42].mkv")

    def test_kill_terminates_process_tree(self):
        patch.stopall()
        self.addCleanup(lambda: None)
        process = Mock(pid=1234)
        process.poll.return_value = None
        with patch.object(subprocess, "run") as run:
            app.DownloadQueue.kill(process)
        self.assertEqual(run.call_args.args[0], ["taskkill", "/PID", "1234", "/T", "/F"])


class LinkTests(unittest.TestCase):
    def make_api(self):
        api = app.Api.__new__(app.Api)
        api._settings = {"folder": "ziel", "quality": "Up to 720p", "format": "MP4", "us_access": False, "us_route": "tor"}
        api._gate = app.updater.ToolGate()
        api._queue = Mock()
        api._queue.add.side_effect = [1, 2, 3]
        api._pool = Mock()
        api._pool.map.side_effect = lambda fn, urls: map(fn, urls)
        return api

    def test_probe_requires_success_and_media(self):
        api = self.make_api()
        url = "https://example.org/clip"
        cases = [
            (0, '{"title":"Clip","formats":[{"url":"https://cdn.example.org/v.mp4"}]}', "", True),
            (0, '{"title":"Clip","url":"https://cdn.example.org/v.mp4"}', "", True),
            (1, '{"url":"https://cdn.example.org/v.mp4"}', "ERROR: HTTP Error 403", False),
            (0, '{"formats":[]}', "", False),
            (0, '{"has_drm":true,"url":"https://example.org/v"}', "", False),
            (0, '{"formats":[{"url":"https://example.org/v","has_drm":true}]}', "", False),
            (0, '{"_type":"playlist","entries":[]}', "", False),
            (0, 'invalid json', "", False),
        ]
        for code, stdout, stderr, success in cases:
            with self.subTest(stdout=stdout, code=code), patch.object(app.subprocess, "run", return_value=Mock(returncode=code, stdout=stdout, stderr=stderr)):
                result = api._probe(url)
                self.assertEqual("error" not in result, success)
                if success:
                    self.assertEqual(result["url"], url)
        api._queue.add.assert_not_called()

    def test_series_link_opens_episode_selection(self):
        page = "https://serien.example/stream/3172-mr-robot-staffel-2-2015.html"
        entries = [{"url": f"{page}#s{s}e{e}", "id": f"3172-s0{s}e0{e}", "title": f"Mr. Robot S0{s}E0{e}",
                    "season_number": s, "episode_number": e} for s in (1, 2) for e in (2, 1)]
        info = {"_type": "playlist", "title": "Mr. Robot", "entries": entries}
        found = app.collection(page, info)["collection"]
        self.assertEqual([season["title"] for season in found["seasons"]], ["Season 1", "Season 2"])
        self.assertEqual([e["id"] for e in found["seasons"][0]["episodes"]], ["3172-s01e01", "3172-s01e02"])
        self.assertEqual(found["open"], 1)  # „staffel-2“ im Link

    def test_episode_titles_drop_repeated_series_name(self):
        self.assertEqual(app.episode_name("Mr. Robot (2015) S01E02", "Mr. Robot (2015)"), "")
        self.assertEqual(app.episode_name("Mr. Robot - eps1.0_hellofriend.mov", "Mr. Robot"), "eps1.0_hellofriend.mov")
        self.assertEqual(app.episode_name("Pilot", "Mr. Robot"), "Pilot")

    def test_playlist_without_seasons_keeps_page_order(self):
        info = {"_type": "playlist", "title": "Liste", "entries": [
            {"url": "https://v.example/b", "title": "Zweites Video"}, {"url": "https://v.example/a", "title": "Anfang"}]}
        found = app.collection("https://v.example/list", info)["collection"]
        self.assertEqual([e["title"] for e in found["seasons"][0]["episodes"]], ["Zweites Video", "Anfang"])

    def test_probe_timeout_is_explained(self):
        with patch.object(app.subprocess, "run", side_effect=subprocess.TimeoutExpired("probe", 60)):
            self.assertIn("takes too long", self.make_api()._probe("https://example.org/v")["error"])

    def test_common_errors_and_signed_url_redaction(self):
        for raw, expected in [("Login required", "Sign-in required"),
                              ("HTTP Error 429", "limits requests"), ("Connection timed out", "not reachable"),
                              ("HTTP Error 404", "not found"), ("No video formats found", "stream")]:
            with self.subTest(raw=raw):
                self.assertIn(expected, app.error_text(["ERROR: " + raw]))
        self.assertNotIn("secret", app.error_text(["ERROR: Failed https://example.org/v?token=secret"]))



class NewViewTests(unittest.TestCase):
    def test_single_provider_search_reports_through_poll(self):
        api = LinkTests.make_api(self)
        api._events = app.deque()
        api._pool.submit.side_effect = lambda fn, *args: fn(*args)
        client = Mock()
        client.search.return_value = {"shows": [{"id": "1", "title": "Star Trek"}], "notice": ""}
        # Tubi geht den allgemeinen Weg (Pluto hat seit STORY-17 seinen eigenen, siehe test_pluto_regions).
        with patch.object(app.providers, "client_for", return_value=client) as client_for:
            self.assertTrue(api.search_provider(7, "tubi", "  Star Trek "))
        # Ohne US-Zugang ohne umgeleitete Anfrage.
        client_for.assert_called_once_with("tubi", None)
        client.search.assert_called_once_with("Star Trek")
        self.assertEqual(api.poll()["events"], [{"type": "provider", "token": 7, "provider": "tubi",
                                                  "shows": [{"id": "1", "title": "Star Trek"}], "notice": ""}])

    def test_unknown_provider_is_refused(self):
        api = LinkTests.make_api(self)
        self.assertFalse(api.search_provider(1, "ARTE", "x"))
        api._pool.submit.assert_not_called()

    def test_built_view_is_the_start_page(self):
        self.assertEqual(app.start_page(["--dev"]), "http://localhost:5173")
        root = Path(tempfile.mkdtemp())
        with patch.object(app, "ROOT", root):
            with self.assertRaises(SystemExit):
                app.start_page([])
            (root / "getem" / "web").mkdir(parents=True)
            (root / "getem" / "web" / "index.html").write_text("<!doctype html>", encoding="utf-8")
            self.assertEqual(app.start_page([]), str(root / "getem" / "web" / "index.html"))


class PastedLinkTests(unittest.TestCase):
    def make_api(self):
        api = LinkTests.make_api(self)
        api._events = app.deque()
        api._pool.submit.side_effect = lambda fn, *args: fn(*args)
        api._recent, api._recent_lock = [], threading.Lock()
        api._write_json = Mock()
        return api

    def test_recognised_link_is_reported_and_remembered(self):
        api = self.make_api()
        api._probe = Mock(return_value={"url": "https://cinejoy.pk/watch/movie/2657", "title": "Pleasantville",
                                        "img": None, "id": "2657", "dur": 7440})
        api.check_link(3, " https://cinejoy.pk/watch/movie/2657 ")
        self.assertEqual(api.poll()["events"][0], {"type": "link", "token": 3, **api._probe.return_value})
        self.assertEqual(api.recent(), [{"url": "https://cinejoy.pk/watch/movie/2657", "title": "Pleasantville",
                                         "kind": "video", "id": "2657", "episodes": 0}])
        api._write_json.assert_called_with("recent.json", api.recent())

    def test_series_link_is_remembered_with_its_episode_count(self):
        api = self.make_api()
        seasons = [{"number": 1, "episodes": [{"url": "a"}, {"url": "b"}]}, {"number": 2, "episodes": [{"url": "c"}]}]
        api._probe = Mock(return_value={"collection": {"url": "https://kinoger.com/s", "title": "Mr. Robot", "seasons": seasons}})
        api.check_link(1, "https://kinoger.com/s")
        self.assertEqual(api.recent()[0]["kind"], "collection")
        self.assertEqual(api.recent()[0]["episodes"], 3)

    def test_failed_or_invalid_links_report_an_error_and_are_not_remembered(self):
        api = self.make_api()
        api._probe = Mock(return_value={"error": "Video no longer available or link not found."})
        api.check_link(1, "https://example.org/weg")
        api.check_link(2, "kein-link")
        api.check_link(3, "https://example.org/serie/s02*")
        events = api.poll()["events"]
        self.assertEqual([e["token"] for e in events], [1, 2, 3])
        self.assertTrue(all(e["error"] for e in events))
        self.assertIn("wildcards", events[2]["error"])
        api._probe.assert_called_once()
        self.assertEqual(api.recent(), [])

    def test_recent_list_keeps_twenty_newest_without_duplicates(self):
        api = self.make_api()
        for number in [*range(25), 3]:
            api._remember({"url": f"https://example.org/{number}", "title": str(number)})
        urls = [item["url"] for item in api.recent()]
        self.assertEqual(len(urls), 20)
        self.assertEqual(urls[:3], ["https://example.org/3", "https://example.org/24", "https://example.org/23"])
        self.assertEqual(len(api.forget_recent("https://example.org/24")), 19)
        self.assertEqual(api.clear_recent(), [])


class PartsFolderTests(unittest.TestCase):
    """Teile liegen im Zwischenordner, bis der Download fertig ist (STORY-9)."""

    def setUp(self):
        self.processes, self.commands = [], []
        popen = patch.object(subprocess, "Popen", side_effect=self.spawn)
        kill = patch.object(app.DownloadQueue, "kill", side_effect=lambda process: process and process.kill_now())
        popen.start()
        kill.start()
        self.addCleanup(popen.stop)
        self.addCleanup(kill.stop)
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.queue = app.DownloadQueue(build_command=lambda *args: self.commands.append(args) or ["fake"])
        self.addCleanup(self.queue.shutdown)
        self.codes = []

    def spawn(self, *args, **kwargs):
        # Wie yt-dlp: Teile landen im übergebenen Zwischenordner.
        parts = Path(self.commands[-1][6])
        parts.mkdir(parents=True, exist_ok=True)
        (parts / f"Pilot [42].mp4.part-Frag{len(self.processes) + 1}").write_bytes(b"x")
        process = FakeProcess(self.codes.pop(0) if self.codes else 0)
        self.processes.append(process)
        return process

    def item(self):
        return self.queue.snapshot()["items"][0]

    def wait_for(self, condition):
        for _ in range(500):
            if condition():
                return
            time.sleep(0.01)
        self.fail(f"Zustand nicht erreicht: {self.queue.snapshot()}")

    def start(self):
        item_id = self.queue.add({"url": "https://cinejoy.pk/watch/movie/13765", "title": "Scrooge"},
                                 self.folder.name, "Up to 720p")
        self.wait_for(lambda: len(self.processes) == 1)
        return item_id, Path(self.commands[0][6])

    def test_parts_folder_sits_below_download_folder_and_goes_when_done(self):
        _, parts = self.start()
        self.assertEqual(parts.parent, Path(self.folder.name) / app.PARTS_DIR)
        self.processes[0].release.set()
        self.wait_for(lambda: self.item()["status"] == "done")
        self.wait_for(lambda: not parts.parent.exists())

    def test_cancel_keeps_parts_and_retry_continues_in_same_folder(self):
        item_id, parts = self.start()
        self.queue.cancel(item_id)
        self.wait_for(lambda: self.item()["status"] == "cancelled")
        self.assertTrue(self.item()["parts"])
        self.queue.retry(item_id)
        self.wait_for(lambda: len(self.processes) == 2)
        self.assertEqual(Path(self.commands[1][6]), parts)
        self.assertEqual(len(list(parts.iterdir())), 2)

    def test_remove_deletes_parts_of_failed_and_running_items(self):
        self.codes = [1]
        item_id, parts = self.start()
        self.processes[0].release.set()
        self.wait_for(lambda: self.item()["status"] == "failed")
        self.assertTrue(parts.exists())
        self.queue.remove(item_id)
        self.assertEqual(self.queue.snapshot()["items"], [])
        self.assertFalse(parts.parent.exists())

        running = self.queue.add({"url": "https://cinejoy.pk/watch/movie/2657", "title": "Pleasantville"},
                                 self.folder.name, "Up to 720p")
        self.wait_for(lambda: len(self.processes) == 2)
        self.queue.remove(running)
        self.assertTrue(self.processes[1].killed)
        self.wait_for(lambda: not Path(self.commands[1][6]).exists())
        self.assertEqual(self.queue.snapshot()["items"], [])


class StoredQueueTests(unittest.TestCase):
    """Unfertige Downloads überstehen einen Neustart (STORY-10)."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.store = Path(self.dir.name) / "downloads.json"
        # Solange der Test das Tor hält, startet die Warteschlange keinen Download.
        self.gate = app.updater.ToolGate()
        hold = self.gate.exclusive()
        hold.__enter__()
        self.addCleanup(hold.__exit__, None, None, None)

    def queue(self):
        queue = app.DownloadQueue(build_command=lambda *args: ["fake"], gate=self.gate, store=self.store)
        self.addCleanup(queue.shutdown)
        return queue

    def entry(self, **fields):
        return {"url": "https://cinejoy.pk/watch/movie/13765", "title": "Scrooge", "show": "", "img": None,
                "page": None, "folder": self.dir.name, "quality": "Up to 720p", "format": "MKV",
                "status": "failed", "error": "The site does not deliver part of the video (server error 503).",
                **fields}

    def test_unfinished_items_come_back_cancelled_with_their_settings(self):
        self.store.write_text(app.json.dumps([
            self.entry(), self.entry(title="Läuft", status="run"), self.entry(title="Wartet", status="wait",
                                                                             quality="Best quality")]),
            encoding="utf-8")
        items = self.queue().snapshot()["items"]
        self.assertEqual([(i["title"], i["status"], i["quality"], i["format"]) for i in items],
                         [("Scrooge", "failed", "Up to 720p", "MKV"), ("Läuft", "cancelled", "Up to 720p", "MKV"),
                          ("Wartet", "cancelled", "Best quality", "MKV")])
        self.assertIn("server error 503", items[0]["error"])
        self.assertFalse(items[0]["parts"])

    def test_list_is_saved_on_change_without_finished_or_runtime_values(self):
        queue = self.queue()
        queue.items.append({**queue._new_item(self.entry()), "status": "done"})
        first = queue.add(self.entry(), self.dir.name, "Up to 720p", "MP4")
        queue.cancel(first)
        saved = app.json.loads(self.store.read_text(encoding="utf-8"))
        self.assertEqual(len(saved), 1)
        self.assertEqual(saved[0]["status"], "cancelled")
        self.assertEqual(set(saved[0]), set(app.STORED_FIELDS))
        queue.remove(first)
        self.assertEqual(app.json.loads(self.store.read_text(encoding="utf-8")), [])

    def test_broken_file_and_bad_entries_are_skipped_and_logged(self):
        self.store.write_text("{kaputt", encoding="utf-8")
        snap = self.queue().snapshot()
        self.assertEqual(snap["items"], [])
        self.assertIn("could not be read", snap["log"][0])
        self.store.write_text(app.json.dumps([self.entry(url="javascript:alert(1)"), self.entry(format="AVI"),
                                              self.entry(status="done"), "Unsinn", self.entry()]), encoding="utf-8")
        snap = self.queue().snapshot()
        self.assertEqual([item["title"] for item in snap["items"]], ["Scrooge"])
        self.assertEqual(len(snap["log"]), 4)


class ConnectionStepTests(unittest.TestCase):
    def run_download(self, outcome):
        queue = app.DownloadQueue(build_command=lambda *args: ["fake"])
        self.addCleanup(queue.shutdown)
        calls = []

        def once(item, folder, connections):
            calls.append(connections)
            return outcome(connections)
        with tempfile.TemporaryDirectory() as folder, patch.object(queue, "_download_once", side_effect=once):
            ok, _ = queue.download({"folder": folder, "cancel": False, "title": "Folge", "note": ""})
        return ok, calls

    def test_blocked_download_retries_with_fewer_connections(self):
        ok, calls = self.run_download(lambda n: (n == 4, ["ERROR: [download] Got error: HTTP Error 429: Too Many Requests"]))
        self.assertEqual((ok, calls), (True, [20, 8, 4]))

    def test_same_missing_part_stops_after_second_attempt(self):
        ok, calls = self.run_download(lambda n: (False, SCROOGE))
        self.assertEqual((ok, calls), (False, [20, 8]))

    def test_throttling_on_changing_parts_keeps_falling_back(self):
        part = {20: 57, 8: 412, 4: 990}
        ok, calls = self.run_download(lambda n: (False, [*SCROOGE[:-3], f"ERROR: fragment {part[n]} not found, unable to continue"]))
        self.assertEqual((ok, calls), (False, [20, 8, 4]))

    def test_other_errors_do_not_retry(self):
        ok, calls = self.run_download(lambda n: (False, ["ERROR: Video unavailable"]))
        self.assertEqual((ok, calls), (False, [20]))


if __name__ == "__main__":
    unittest.main()
