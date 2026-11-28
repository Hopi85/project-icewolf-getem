"""Helpers shared by all providers: requests, matching, sorting, season grouping."""
import html
import json
import re
import unicodedata
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, Request, build_opener, urlopen

SORT_MODES = ("Best match", "Title A–Z", "Title Z–A", "Year: newest first", "Year: oldest first")


def normalized(text):
    text = unicodedata.normalize("NFKD", str(text).casefold())
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = re.sub(r"['’‘`ʼ]", "", text)
    return " ".join(re.findall(r"[^\W_]+", text))


def relevance(title, query):
    title, query = normalized(title), normalized(query)
    if not query:
        return 0
    if title == query:
        return 0
    if title.startswith(query + " "):
        return 1
    words = title.split()
    if all(any(word.startswith(token) for word in words) for token in query.split()):
        return 2
    return None


def sort_shows(shows, query, mode=SORT_MODES[0]):
    title = lambda s: (normalized(s.get("title", "")), str(s.get("id", "")))
    if mode in SORT_MODES[1:3]:
        return sorted(shows, key=title, reverse=mode == SORT_MODES[2])
    if mode in SORT_MODES[3:]:
        def year_key(show):
            year = number(show.get("year"))
            return (year is None, -(year or 0) if mode == SORT_MODES[3] else year or 0, title(show))
        return sorted(shows, key=year_key)
    return sorted(shows, key=lambda s: (relevance(s.get("title", ""), query)
        if relevance(s.get("title", ""), query) is not None else 99, title(s)))


def request_json(url, payload=None, headers=None, opener=urlopen, timeout=25):
    data = payload.encode() if isinstance(payload, str) else json.dumps(payload).encode() if payload is not None else None
    request = Request(url, data=data, headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json",
                                              "Content-Type": "application/json", **(headers or {})})
    with opener(request, timeout=timeout) as response:
        return json.load(response)


def proxied_request(http_proxy, timeout=60):
    """request_json through the US route's HTTP proxy (also for https, via CONNECT); the names
    are resolved on the far side. Over Tor answers take longer, hence the longer limit."""
    opener = build_opener(ProxyHandler({"http": http_proxy, "https": http_proxy})).open
    return lambda url, payload=None, headers=None: request_json(url, payload, headers, opener, timeout)


def web_url(value):
    return isinstance(value, str) and urlsplit(value).scheme in ("http", "https") and bool(urlsplit(value).hostname)


def number(value):
    try:
        return int(value)
    except (ValueError, TypeError):
        return None


def first_image(*candidates):
    """First usable web URL from the image lists a provider returns."""
    for images in candidates:
        for url in images if isinstance(images, list) else []:
            if web_url(url):
                return url
    return None


def page_image(url, opener=urlopen):
    """Preview image of a broadcaster page; MediathekView itself has no image fields."""
    return page_meta(url, opener)["image"]


def page_meta(url, opener=urlopen, timeout=10):
    """Preview image and description a page declares for link previews (og:image, og:description,
    description). Only these texts are read; nothing of the page is run or shown."""
    if not web_url(url):
        return {"image": None, "desc": ""}
    request = Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with opener(request, timeout=timeout) as response:
        page = response.read(700_000).decode("utf-8", "replace")
    return meta_from_html(page)


def meta_from_html(page):
    found = {}
    for tag in re.findall(r"<meta[^>]+>", page):
        name = re.search(r"(?:property|name)=[\"']([^\"']+)[\"']", tag)
        content = re.search(r"content=[\"']([^\"']*)[\"']", tag)
        if name and content:
            found.setdefault(name[1].lower(), html.unescape(content[1]))
    image = found.get("og:image")
    return {"image": image if web_url(image) else None,
            "desc": plain_text(found.get("og:description") or found.get("description") or "")}


PROMO_WORD = re.compile(r"\b(?:online|anschauen|ansehen|angucken|streamen|stream|kostenlos|gratis|free|watch|"
                        r"downloaden|download|hd)\b", re.I)


def plain_text(text, limit=700):
    """Description as plain text: tags and entities out, whitespace folded, the sites' own advertising
    sentences dropped ("… online Film anschauen.", "Watch Free Movies … for free."), cut near ``limit``."""
    text = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", str(text or ""))).split())
    # Tags werden zu Leerzeichen (Absätze trennen Wörter); vor Satzzeichen gehört dann keins.
    text = re.sub(r"\s+([.,;:!?])", r"\1", text)
    sentences = re.split(r"(?<=[.!?])\s+", text)
    # Werbesatz: kurz und mit mindestens zwei Werbewörtern; echte Inhaltsangaben haben sie kaum gehäuft.
    text = " ".join(s for s in sentences if not (len(PROMO_WORD.findall(s)) >= 2 and len(s.split()) <= 20))
    if len(text) <= limit:
        return text
    return text[:limit].rsplit(" ", 1)[0] + " …"


def group_episodes(rows):
    """Retain unknown seasons, sort known numbers, and deduplicate playable URLs."""
    groups, seen = {}, set()
    for row in rows:
        if not web_url(row.get("url")) or row["url"] in seen:
            continue
        seen.add(row["url"])
        season = number(row.get("season"))
        groups.setdefault(season, []).append(row)
    return [{"number": season, "title": f"Season {season}" if season is not None else "No season",
             "episodes": sorted(items, key=lambda e: (number(e.get("number")) is None, number(e.get("number")) or 0, e.get("title", "")))}
            for season, items in sorted(groups.items(), key=lambda p: (p[0] is None, p[0] or 0))]
