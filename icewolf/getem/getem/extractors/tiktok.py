"""TikTok without its watermarked download copies, when asked for with
--extractor-args "tiktok:watermark=skip" (the app does so for video downloads)."""
from yt_dlp.extractor.tiktok import TikTokIE as BaseTikTokIE
from yt_dlp.utils import ExtractorError


class TikTokIE(BaseTikTokIE):
    # Gleicher Name wie yt-dlps TikTokIE: Kurzlinks (vm.tiktok.com) leiten auf diesen Namen weiter.
    def _real_extract(self, url):
        info = super()._real_extract(url)
        # Nur Ton (MP3) und Link-Prüfung dürfen die Kopie mit Wasserzeichen nutzen.
        if "skip" not in self._configuration_arg("watermark"):
            return info
        formats = []
        for fmt in info.get("formats", []):
            note = str(fmt.get("format_note") or "").lower()
            format_id = str(fmt.get("format_id") or "").lower()
            # Exclude download copies even when the API omits its watermark flag.
            if "watermark" in note or format_id.startswith("download"):
                continue
            formats.append(fmt)
        if not any(f.get("vcodec") != "none" for f in formats):
            raise ExtractorError(
                "TikTok delivers no version of the video without a watermark. "
                "Please try again later.", expected=True)
        info["formats"] = formats
        return info
