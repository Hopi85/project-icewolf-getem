"""The one yt-dlp start script for every download and link check:
python -m getem.downloader <yt-dlp options> -- <url>

All of getem's extractors are registered here, ahead of yt-dlp's own; which one
handles a link is decided by yt-dlp itself through each extractor's _VALID_URL."""
from pathlib import Path
import re
import sys

import yt_dlp
from yt_dlp.extractor import gen_extractor_classes
from yt_dlp.postprocessor.common import PostProcessor

from .extractors.episode_lists import GenericWithEpisodeListsIE
from .extractors.pluto import GetemPlutoIE
from .extractors.tiktok import TikTokIE

# Eigene Seiten-Extractors, geprüft vor allen von yt-dlp (das kennt Pluto anders).
OWN_EXTRACTORS = (GetemPlutoIE,)
# Ersetzen yt-dlps Fassung an deren Platz und unter deren Namen, damit Weiterleitungen sie finden.
# Generic erkennt zuerst Folgenlisten und fällt sonst auf den Video-Player zurück.
REPLACEMENTS = {"Generic": GenericWithEpisodeListsIE, "TikTok": TikTokIE}

# Untertitel: Englisch, Deutsch, Kroatisch – ersatzweise die eng verwandten Bosnisch, Serbisch.
SUBTITLE_LANGUAGES = (("en",), ("de",), ("hr", "bs", "sr"))
SUBTITLE_NAMES = {"en": "Englisch", "de": "Deutsch", "hr": "Kroatisch",
                  "bs": "Bosnisch (statt Kroatisch)", "sr": "Serbisch (statt Kroatisch)"}
# Sprachen, deren alte Untertitel meist in Windows-1250 (Mitteleuropa) gespeichert sind.
CENTRAL_EUROPEAN = {"hr", "bs", "sr", "sl", "cs", "sk", "pl", "hu", "ro"}
# MP4 und MKV erwarten Sprachcodes mit drei Buchstaben.
ISO_639_2 = {"de": "deu", "en": "eng", "hr": "hrv", "bs": "bos", "sr": "srp", "fr": "fra", "es": "spa",
             "it": "ita", "pt": "por", "nl": "nld", "pl": "pol", "tr": "tur", "ru": "rus", "ja": "jpn"}
# Codecs, die MP4-Player zuverlässig abspielen (Opus, Vorbis, VP9 bewusst nicht).
MP4_CODECS = {"avc1", "avc3", "h264", "hvc1", "hev1", "hevc", "h265", "av01", "av1",
              "mp4a", "aac", "aacl", "ac-3", "ac3", "ec-3", "eac3"}


def subtitle_choice(available):
    """Wanted subtitle languages present in `available`, as exact yt-dlp keys."""
    by_language = {}
    for key in available:
        by_language.setdefault(re.split(r"[-_]", key)[0].lower(), []).append(key)
    chosen = []
    for wanted in SUBTITLE_LANGUAGES:
        base = next((base for base in wanted if base in by_language), None)
        if base:
            # Genau der Code vor Varianten wie „en-GB“; Lateinschrift vor Kyrillisch.
            chosen.append(min(by_language[base], key=lambda key: (key.lower() != base, "cyrl" in key.lower())))
    return chosen


def mp4_holds(formats):
    """True if every track has a codec MP4 players handle; unknown codecs count as no."""
    for fmt in formats:
        for key in ("vcodec", "acodec"):
            codec = fmt.get(key)
            if codec != "none" and (not codec or codec.split(".")[0].lower() not in MP4_CODECS):
                return False
    return True


class SubtitlesToUtf8PP(PostProcessor):
    """Re-encode downloaded subtitles to UTF-8. Older .srt files often use a Windows
    code page; ffmpeg reads UTF-8 only and would turn č, ć, š, ž, đ or ä, ö, ü into garbage."""

    def run(self, info):
        for language, subtitle in (info.get("requested_subtitles") or {}).items():
            path = Path(subtitle.get("filepath") or "")
            if not path.is_file():
                continue
            data = path.read_bytes()
            try:
                data.decode("utf-8")
                continue
            except UnicodeDecodeError:
                pass
            encoding = "cp1250" if language.split("-")[0].lower() in CENTRAL_EUROPEAN else "cp1252"
            path.write_text(data.decode(encoding, errors="replace"), encoding="utf-8")
            self.to_screen(f"Converted subtitles {language} from {encoding} to UTF-8")
        return [], info


class GetemYoutubeDL(yt_dlp.YoutubeDL):
    """yt-dlp with getem's subtitle rules for every site."""

    def process_subtitles(self, video_id, normal_subtitles, automatic_captions):
        # Feste Sprachliste mit Ersatz (Kroatisch → Bosnisch/Serbisch) – das kann
        # --sub-langs allein nicht ausdrücken. Automatische Untertitel bleiben aus.
        if self.params.get("writesubtitles"):
            chosen = subtitle_choice(normal_subtitles or {})
            if not chosen:
                return None
            self.params["subtitleslangs"] = [re.escape(key) for key in chosen]
        requested = super().process_subtitles(video_id, normal_subtitles, automatic_captions)
        # Spurname beim Einbetten: im Player steht dann „Deutsch“ statt eines Codes.
        for language, subtitle in (requested or {}).items():
            name = SUBTITLE_NAMES.get(language.split("-")[0].lower())
            if name:
                subtitle["name"] = name
        return requested

    def process_info(self, info_dict):
        # yt-dlp packt mehrere Tonspuren immer in MKV, obwohl MP4 das kann. Wer MP4
        # gewählt hat, bekommt MP4 – aber nur, wenn jede Spur sicher hineinpasst.
        formats = info_dict.get("requested_formats") or []
        audio = [fmt for fmt in formats if fmt.get("acodec") != "none"]
        if (len(audio) > 1 and info_dict.get("ext") == "mkv" and mp4_holds(formats)
                and (self.params.get("merge_output_format") or "").startswith("mp4")):
            info_dict["ext"] = "mp4"
        # Sprache je Tonspur eintragen, damit der Player „Deutsch/Englisch“ statt „Spur 1/2“
        # zeigt; nur die erste (Deutsch) ist Standard. Gilt für das Zusammenfügen dieses Videos.
        merge_args = []
        if len(audio) > 1:
            for index, fmt in enumerate(audio):
                code = ISO_639_2.get((fmt.get("language") or "").split("-")[0].lower())
                if code:
                    merge_args += [f"-metadata:s:a:{index}", f"language={code}"]
                merge_args += [f"-disposition:a:{index}", "default" if index == 0 else "0"]
        self.params.setdefault("postprocessor_args", {})["merger+ffmpeg_o"] = merge_args
        return super().process_info(info_dict)

    def _write_subtitles(self, info_dict, filename):
        # Ein fehlender Untertitel soll nicht den ganzen Film-Download abbrechen.
        previous = self.params.get("ignoreerrors")
        self.params["ignoreerrors"] = True
        try:
            return super()._write_subtitles(info_dict, filename)
        finally:
            self.params["ignoreerrors"] = previous


def add_extractors(ydl):
    # Ausdrücklich statt über yt-dlps Plugin-Ordner: der würde jedes yt-dlp in dieser
    # Umgebung verändern und hängt davon ab, wie Python den Ordner findet.
    # Eigene als Instanz: yt-dlp erzeugt nur als Klasse eingetragene Extractors erst bei Bedarf,
    # und zwar seine eigene Fassung mit diesem Namen.
    for ie in OWN_EXTRACTORS:
        ydl.add_info_extractor(ie())
    for ie in gen_extractor_classes():
        replacement = REPLACEMENTS.get(ie.ie_key())
        ydl.add_info_extractor(replacement() if replacement else ie)


def main(argv=None):
    parsed = yt_dlp.parse_options(argv)
    with GetemYoutubeDL(parsed.ydl_opts, auto_init=False) as ydl:
        add_extractors(ydl)
        # Nach dem Laden der Untertitel, vor dem Einbetten.
        ydl.add_post_processor(SubtitlesToUtf8PP(ydl), when="before_dl")
        return ydl.download(parsed.urls)


if __name__ == "__main__":
    sys.exit(main())
