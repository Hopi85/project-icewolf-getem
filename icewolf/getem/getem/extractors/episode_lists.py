"""Series pages that list every episode once per player hoster: one series, one episode at a time.

Without site-specific code a page counts as a series if a script holds nested lists of player links
(hoster -> seasons -> episodes), e.g. name.show(4, [['https://…', …], […]]). Pages that work
differently can be described in sites.json in the app folder; a matching entry takes precedence."""
from dataclasses import dataclass
import html as html_text
import json
from pathlib import Path
import re
from urllib.parse import urljoin, urlsplit

from yt_dlp.utils import ExtractorError, unsmuggle_url

from .player_fallback import GenericWithPlayerFallbackIE, clean_title

SITES_FILE = Path(__file__).resolve().parents[2] / "sites.json"

# Reihenfolge nach Erfahrung: kinoger.pw und dropload starten direkt, fsst nur eingebettet,
# playmogo steckt hinter einer Cloudflare-Prüfung.
HOSTER_ORDER = ("kinoger.pw", "dropload.co", "fsst.online", "playmogo.com")

# Nur Listen, die ausschließlich aus Link-Texten bestehen – so passen Code-Arrays und Daten nicht.
QUOTED_URL = r"""(?:'\s*https?://[^'\s]+\s*'|"\s*https?://[^"\s]+\s*")"""
FLAT_LIST = rf"\[\s*(?:{QUOTED_URL}(?:\s*,\s*{QUOTED_URL})*\s*,?)?\s*\]"
NESTED_LISTS = re.compile(rf"\[\s*{FLAT_LIST}(?:\s*,\s*{FLAT_LIST})*\s*,?\s*\]")
EMBED = re.compile(r"https?://[^'\"\s,\]]+")
# Bilder, Skripte und Schriften sind keine Folgen, auch wenn sie in solchen Listen stehen.
ASSET = re.compile(r"\.(?:jpe?g|png|gif|webp|avif|svg|ico|css|js|json|woff2?|ttf)$", re.I)

SITE_KEYS = {"address", "pattern", "hosters"}
PATTERN_GROUPS = {"lists", "url", "season", "episode"}


class SitesError(ValueError):
    """sites.json cannot be used; the message says what to fix."""


@dataclass(frozen=True)
class Site:
    address: str
    pattern: re.Pattern
    hosters: tuple = ()

    def matches(self, url):
        parts = urlsplit(url)
        return f"{(parts.hostname or '').removeprefix('www.')}{parts.path}".startswith(self.address)

    @property
    def order(self):
        return self.hosters + tuple(name for name in HOSTER_ORDER if name not in self.hosters)


def _site(index, entry):
    where = f"sites.json, entry {index}"
    if not isinstance(entry, dict):
        raise SitesError(f"{where}: must be an object with address, pattern and hosters.")
    unknown = sorted(set(entry) - SITE_KEYS)
    if unknown:
        raise SitesError(f"{where}: unknown key {', '.join(unknown)} (allowed: address, pattern, hosters).")
    address, pattern, hosters = entry.get("address"), entry.get("pattern"), entry.get("hosters", [])
    if not isinstance(address, str) or not address.strip():
        raise SitesError(f"{where}: address is missing (e.g. \"series.example/show/\").")
    address = re.sub(r"^https?://", "", address.strip(), flags=re.I).removeprefix("www.")
    where = f"{where} ({address})"
    if not isinstance(pattern, str) or not pattern:
        raise SitesError(f"{where}: pattern is missing.")
    try:
        compiled = re.compile(pattern, re.S)
    except re.error as error:
        raise SitesError(f"{where}: pattern is not a valid regular expression ({error}).") from None
    groups = set(compiled.groupindex)
    if groups - PATTERN_GROUPS or ("lists" in groups) == ("url" in groups) or ("lists" in groups and groups != {"lists"}):
        raise SitesError(f"{where}: pattern needs either the group (?P<lists>…) or (?P<url>…), "
                         "optionally with (?P<season>…) and (?P<episode>…).")
    if not isinstance(hosters, list) or not all(isinstance(name, str) and name.strip() for name in hosters):
        raise SitesError(f"{where}: hosters must be a list of addresses, e.g. [\"voe.sx\", \"dropload.co\"].")
    return Site(address, compiled, tuple(name.strip().lower() for name in hosters))


def load_sites(path=SITES_FILE):
    """(entries, problems): the valid entries of sites.json, checked against its small schema, and
    one message per faulty entry. A faulty entry never blocks the valid ones; no file means no entries."""
    path = Path(path)
    if not path.exists():
        return [], []
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except OSError as error:
        return [], [f"sites.json cannot be read ({error.strerror})."]
    except ValueError as error:
        line = f" in line {error.lineno}" if hasattr(error, "lineno") else ""
        return [], [f"sites.json is not valid JSON{line}."]
    if not isinstance(data, dict) or set(data) != {"sites"} or not isinstance(data["sites"], list):
        return [], ["sites.json must look like this: {\"sites\": [ … ]}."]
    sites, problems = [], []
    for index, entry in enumerate(data["sites"], 1):
        try:
            sites.append(_site(index, entry))
        except SitesError as error:
            problems.append(str(error))
    return sites, problems


def _number(value, name, site):
    digits = re.search(r"\d+", value or "")
    if not digits:
        raise SitesError(f"sites.json ({site.address}): the group {name} gives no number but “{value}”.")
    return int(digits[0])


def hoster_lists(html, pattern=NESTED_LISTS):
    """Per hoster {(season, episode): url}, from nested lists with one list of links per season."""
    hosters = []
    for match in pattern.finditer(html):
        text = match["lists"] if "lists" in pattern.groupindex else match[0]
        seasons = [EMBED.findall(season) for season in re.findall(r"\[([^\[\]]*)\]", text)]
        hosters.append({(season, episode): url for season, links in enumerate(seasons, 1)
                        for episode, url in enumerate(links, 1)})
    return [hoster for hoster in hosters if hoster]


def link_matches(html, page_url, site):
    """Per hoster (the link's host) {(season, episode): url}, from one pattern match per episode link."""
    by_host = {}
    for match in site.pattern.finditer(html):
        url = urljoin(page_url, html_text.unescape(match["url"].strip()))
        host = urlsplit(url).hostname
        if not host:
            continue
        episodes = by_host.setdefault(host, {})
        groups = match.groupdict()
        season = _number(groups["season"], "season", site) if groups.get("season") is not None else 1
        # Ohne Folgennummer zählt die Reihenfolge auf der Seite.
        episode = (_number(groups["episode"], "episode", site) if groups.get("episode") is not None
                   else 1 + sum(1 for known, _ in episodes if known == season))
        episodes.setdefault((season, episode), url)
    return list(by_host.values())


def host_of(hoster):
    return urlsplit(next(iter(hoster.values()))).hostname or ""


def hoster_rank(hoster, order=HOSTER_ORDER):
    host = host_of(hoster)
    return next((index for index, name in enumerate(order) if host == name or host.endswith("." + name)), len(order))


def plausible(hoster):
    """One hoster's list: every link on the same host and none of them a page asset."""
    urls = hoster.values()
    return len({urlsplit(url).hostname for url in urls}) == 1 and not any(ASSET.search(urlsplit(url).path) for url in urls)


def episode_table(hosters, order=HOSTER_ORDER):
    """{(season, episode): [player URLs, preferred hoster first]}, sorted by season and episode."""
    table = {}
    for hoster in sorted(hosters, key=lambda hoster: hoster_rank(hoster, order)):
        for key, url in hoster.items():
            table.setdefault(key, []).append(url)
    return dict(sorted(table.items()))


def series_table(html, page_url, site=None):
    """The episode table of a page, or {} if it is no series. A sites.json entry is used as written;
    the general pattern needs at least 2 episodes from plausible lists."""
    if site:
        per_hoster = "lists" in site.pattern.groupindex
        hosters = hoster_lists(html, site.pattern) if per_hoster else link_matches(html, page_url, site)
        return episode_table(hosters, site.order)
    table = episode_table([hoster for hoster in hoster_lists(html) if plausible(hoster)])
    return table if len(table) >= 2 else {}


def show_id(url):
    """The page's number: from /stream/3172-mr-robot.html or /serie/3172/name; None without one."""
    for segment in reversed([part for part in urlsplit(url).path.split("/") if part]):
        number = re.match(r"(\d+)(?:[-_.]|$)", segment)
        if number:
            return number[1]
    return None


def code(season, episode):
    return f"S{season:02d}E{episode:02d}"


class GenericWithEpisodeListsIE(GenericWithPlayerFallbackIE):
    """Takes Generic's place: before Generic runs, a page with episode lists becomes a series.
    Link check and download therefore take the same way, and sites with their own yt-dlp
    extractor never get here. Everything else goes to Generic unchanged."""

    sites_file = SITES_FILE
    _sites = None

    def _real_extract(self, url):
        page_url, _, fragment = unsmuggle_url(url, {})[0].partition("#")
        page = self._html_page(page_url) if urlsplit(page_url).scheme in ("http", "https") else None
        if page:
            page_url, html = page
            table = self._series(page_url, html)
            wanted = re.fullmatch(r"s(\d+)e(\d+)", fragment)
            if table and wanted:
                return self._episode(page_url, html, table, int(wanted[1]), int(wanted[2]))
            if table:
                return self._playlist(page_url, html, table)
        # Generic ruft die Seite dafür noch einmal ab; so bleibt dessen Verhalten unangetastet.
        return super()._real_extract(url)

    def _html_page(self, page_url):
        """(final URL, HTML) of the page, or None for anything that is no readable HTML page.
        Only the headers decide, so a direct video link is never downloaded here."""
        video_id = self._generic_id(page_url)
        try:
            response = self._request_webpage(page_url, video_id, "Checking for episode lists")
            if not re.match(r"(?:text/html|application/xhtml\+xml)", response.headers.get("Content-Type", ""), re.I):
                response.close()
                return None
            return response.url.split("#")[0], self._webpage_read_content(response, page_url, video_id)
        except ExtractorError:
            # Den Fehler meldet Generic beim eigenen Abruf mit seinem gewohnten Text.
            return None

    def _series(self, page_url, html):
        if self._sites is None:
            self._sites, problems = load_sites(self.sites_file)
            for problem in problems:
                self.report_warning(f"{problem} The entry is skipped.")
        site = next((site for site in self._sites if site.matches(page_url)), None)
        if site:
            try:
                table = series_table(html, page_url, site)
                if table:
                    return table
                self.report_warning(f"The entry {site.address} in sites.json finds no episodes, using general detection")
            except SitesError as error:
                self.report_warning(f"{error} Allgemeine Erkennung")
        return series_table(html, page_url)

    def _names(self, page_url, html):
        title = clean_title(self._html_extract_title(html, default=None), page_url) or urlsplit(page_url).hostname
        return show_id(page_url) or self._generic_id(page_url), title

    def _playlist(self, page_url, html, table):
        series_id, title = self._names(page_url, html)
        # Ohne Extractor-Namen: der würde die Adresse mit einem Anhang für yt-dlp versehen.
        entries = [self.url_result(f"{page_url}#s{season}e{episode}", None,
                                   f"{series_id}-{code(season, episode).lower()}", f"{title} {code(season, episode)}",
                                   season_number=season, episode_number=episode)
                   for season, episode in table]
        return self.playlist_result(entries, series_id, title, thumbnail=self._og_search_thumbnail(html, default=None))

    def _episode(self, page_url, html, table, season, episode):
        embeds = table.get((season, episode))
        if not embeds:
            raise ExtractorError(f"Episode {episode} of season {season} is not on this page.", expected=True)
        series_id, title = self._names(page_url, html)
        failures = []
        # Fällt ein Anbieter aus, übernimmt der nächste dieselbe Folge.
        for embed in embeds:
            host = urlsplit(embed).hostname
            self.to_screen(f"Episode via {host}")
            try:
                info = self._extract_from_player(embed)
            except ExtractorError as error:
                failures.append(f"{host}: {error.orig_msg}")
                self.report_warning(f"{host} does not deliver the episode, trying the next host")
                continue
            return {**info, "id": f"{series_id}-{code(season, episode).lower()}", "title": f"{title} {code(season, episode)}",
                    "series": title, "season_number": season, "episode_number": episode}
        raise ExtractorError("No host delivers this episode. " + " · ".join(failures), expected=True)
