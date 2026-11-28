import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from yt_dlp import YoutubeDL
from yt_dlp.utils import ExtractorError

from getem import app
from getem.downloader import add_extractors
from getem.extractors.tiktok import BaseTikTokIE, TikTokIE


class TikTokTests(unittest.TestCase):
    def extract(self, formats, skip_watermark=True):
        ie = TikTokIE()
        args = {"tiktok": {"watermark": ["skip"]}} if skip_watermark else {}
        ie.set_downloader(YoutubeDL({"quiet": True, "extractor_args": args}))
        with patch.object(BaseTikTokIE, "_real_extract", return_value={
            "id": "123", "title": "Clip", "formats": formats,
        }):
            return ie._real_extract("https://www.tiktok.com/@user/video/123")

    def test_excludes_watermarked_and_unlabelled_download_copies(self):
        play = {"format_id": "play", "height": 720}
        audio = {"format_id": "audio", "vcodec": "none"}
        result = self.extract([
            play, audio,
            {"format_id": "download", "height": 1080},
            {"format_id": "download_addr-0"},
            {"format_id": "other", "format_note": "Download video, watermarked"},
        ])
        self.assertEqual(result["formats"], [play, audio])
        self.assertEqual(result["title"], "Clip")

    def test_no_silent_fallback_to_watermark_or_music(self):
        for formats in ([], [{"format_id": "download"}], [
            {"format_id": "download"}, {"format_id": "audio", "vcodec": "none"},
        ]):
            with self.subTest(formats=formats), self.assertRaisesRegex(ExtractorError, "without a watermark"):
                self.extract(formats)

    def test_without_option_keeps_every_format(self):
        formats = [{"format_id": "download", "height": 1080}, {"format_id": "audio", "vcodec": "none"}]
        self.assertEqual(self.extract(formats, skip_watermark=False)["formats"], formats)

    def test_short_link_redirect_uses_custom_extractor(self):
        with YoutubeDL({"quiet": True}, auto_init=False) as ydl:
            add_extractors(ydl)
            self.assertIsInstance(ydl.get_info_extractor("TikTok"), TikTokIE)

    def test_watermark_filter_only_for_video_downloads(self):
        option = ["--extractor-args", "tiktok:watermark=skip"]
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            binary = root / "source.exe"
            binary.write_bytes(b"fixture")
            with patch.object(app, "ROOT", root), patch.dict("sys.modules", {
                "imageio_ffmpeg": Mock(get_ffmpeg_exe=lambda: str(binary)),
            }):
                url = "https://vm.tiktok.com/clip"
                for fmt in ("MP4", "MKV"):
                    args = app.command(url, folder=root, fmt=fmt)
                    index = args.index(option[0])
                    self.assertEqual(args[index:index + 2], option)
                    self.assertEqual(args[-2:], ["--", url])
                self.assertNotIn(option[1], app.command(url, probe=True))
                self.assertNotIn(option[1], app.command(url, folder=root, fmt=app.FORMATS[2]))


if __name__ == "__main__":
    unittest.main()
