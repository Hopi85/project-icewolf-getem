"""Regional Pluto on-demand catalogue; each operation starts a new guest session."""
import json
from pathlib import Path
import re
import threading
import time
import uuid
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from .common import first_image, group_episodes, number, relevance, request_json, sort_shows

# Gemerkter Katalog je Weg ("direct"/"us"): (Zeitpunkt, (Serien, gekürzt)).
CATALOG_TTL = 30 * 60
CATALOG = {}
CATALOG_LOCKS = {"direct": threading.Lock(), "us": threading.Lock()}
# Der zuletzt geladene US-Katalog auf der Platte (setzt die App): So kennt Getem reine US-Serien auch, wenn
# der US-Zugang aus ist, und kann sagen, dass sie ihn brauchen.
US_CATALOG_FILE = None


def stored_us_shows():
    """Series of the last US catalogue Getem loaded (empty if none was stored yet)."""
    try:
        shows = json.loads(Path(US_CATALOG_FILE).read_text(encoding="utf-8")) if US_CATALOG_FILE else []
    except (OSError, ValueError):
        return []
    return [show for show in shows if isinstance(show, dict) and show.get("id") and show.get("title")]


def _store_us_shows(shows):
    if not US_CATALOG_FILE:
        return
    path = Path(US_CATALOG_FILE)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(shows, ensure_ascii=False), encoding="utf-8")
        temporary.replace(path)
    except OSError:
        pass  # Nur ein Merkzettel; ohne ihn fehlen bei ausgeschaltetem US-Zugang die US-Serien.


def matching(shows, name):
    return [show for show in shows if relevance(show["title"], name) is not None]


def series_id(url):
    """The series of a Pluto episode link (…/on-demand/series/<id>/…/episode/…), or None."""
    found = re.search(r"/on-demand/series/([\w-]+)/", url or "")
    return found[1] if found else None


class Pluto:
    host = "https://api.pluto.tv"

    def __init__(self, request=request_json):
        self.request = request
        # Der Katalog hängt am Weg: direkt der regionale, über den US-Zugang der US-Katalog.
        self.route = "direct" if request is request_json else "us"
        self.headers = {"Origin": "https://pluto.tv", "Referer": "https://pluto.tv/"}
        self.session = None

    def boot(self):
        if self.session is None:
            params = {"appName": "web", "appVersion": "8.0.0", "deviceVersion": "1.0.0",
                      "deviceModel": "web", "deviceMake": "chrome", "deviceType": "web",
                      "clientID": str(uuid.uuid4()), "clientModelNumber": "1.0.0", "serverSideAds": "false"}
            data = self.request("https://boot.pluto.tv/v4/start?" + urlencode(params), headers=self.headers)
            if not isinstance(data.get("sessionToken"), str) or not data["sessionToken"]:
                raise ValueError("Pluto TV did not provide guest access. Check the region.")
            self.session = data
        return self.session

    def get(self, path, **params):
        token = self.boot()["sessionToken"]
        return self.request(self.host + path + "?" + urlencode({"includeItems": "true", "deviceType": "web", **params}),
                            headers={**self.headers, "Authorization": "Bearer " + token})

    @staticmethod
    def identifier(value):
        value = str(value or "")
        if not re.fullmatch(r"[a-zA-Z0-9_-]+", value):
            raise ValueError("Pluto TV delivers no valid media ID.")
        return value

    @staticmethod
    def image(item):
        covers = item.get("covers") or []
        candidates = [c.get("url") or c.get("path") for c in covers if c.get("aspectRatio") == "16:9"]
        for name in ("poster16_9", "featuredImage", "thumbnail", "poster"):
            value = item.get(name)
            candidates.append(value.get("path") or value.get("url") if isinstance(value, dict) else value)
        return first_image(candidates)

    def catalog(self):
        """All series of the regional catalogue (and whether Pluto cut lists short), kept CATALOG_TTL
        seconds per route: the catalogue is several MB, over Tor that takes a minute. A search
        during the background preload waits for that same download instead of starting a second."""
        with CATALOG_LOCKS[self.route]:
            stamp, cached = CATALOG.get(self.route, (0, None))
            if cached is not None and time.monotonic() - stamp < CATALOG_TTL:
                return cached
            loaded = self._load_catalog()
            CATALOG[self.route] = (time.monotonic(), loaded)
            if self.route == "us":
                _store_us_shows(loaded[0])
            return loaded

    def _load_catalog(self):
        shows, seen_categories, limited = {}, set(), False
        for page in range(1, 21):
            data = self.get("/v3/vod/categories", offset=100, page=page)
            categories = data.get("categories") if isinstance(data, dict) else data
            if not isinstance(categories, list):
                raise ValueError("Pluto TV delivers an unknown catalogue format.")
            fresh = 0
            for category in categories:
                cid = category.get("_id") or category.get("id") or category.get("name")
                if cid in seen_categories:
                    continue
                seen_categories.add(cid)
                fresh += 1
                items = category.get("items") or []
                limited |= (number(category.get("totalItemsCount")) or len(items)) > len(items)
                for item in items:
                    if item.get("type") != "series":
                        continue
                    sid = self.identifier(item.get("_id") or item.get("id"))
                    shows[sid] = {"id": sid, "provider": "pluto", "title": item.get("name") or sid,
                                  "year": number(item.get("year")), "rating": item.get("rating"),
                                  "desc": item.get("summary") or item.get("description") or "",
                                  "wide": self.image(item), "detail": item.get("genre") or ""}
            if len(categories) < 100:
                break
            if not fresh:
                raise ValueError("Pluto TV repeats catalogue pages; search not fully loaded.")
        else:
            limited = True
        if not shows:
            # Kommt vor, wenn Pluto eine Adresse (z. B. einen Tor-Ausgang) nicht bedient; nicht merken.
            raise ValueError("Pluto TV delivers no catalogue over this connection. Try again later.")
        return list(shows.values()), limited

    def search(self, name):
        shows, limited = self.catalog()
        found = matching(shows, name)
        notice = "Series from the regional Pluto TV on-demand catalogue; no live channels."
        if limited:
            notice += " Pluto limits catalogue lists; some series may be missing."
        return {"shows": sort_shows(found, name), "notice": notice}

    def episodes(self, show):
        sid = self.identifier(show["id"])
        data = self.get(f"/v3/vod/series/{sid}/seasons")
        seasons = data.get("seasons")
        if not isinstance(seasons, list):
            raise ValueError("Pluto TV delivers no readable season list.")
        rows, seen = [], set()
        for season in seasons:
            episodes = season.get("episodes") or []
            expected = number(season.get("totalEpisodesCount"))
            if expected is not None and expected > len(episodes):
                raise ValueError("Pluto TV delivers an incomplete season. Please try again.")
            for episode in episodes:
                eid = self.identifier(episode.get("_id") or episode.get("id"))
                if eid in seen:
                    continue
                seen.add(eid)
                # Stable catalogue links, never expiring stream URLs or session tokens.
                rows.append({"url": f"https://pluto.tv/on-demand/series/{sid}/episode/{eid}",
                             "id": eid, "season": episode.get("season", season.get("number")),
                             "number": episode.get("number"), "title": episode.get("name") or eid,
                             "dur": (number(episode.get("duration")) or 0) // 1000,
                             "desc": episode.get("description") or episode.get("summary") or "",
                             "img": self.image(episode)})
        if not rows:
            raise ValueError("Pluto TV offers no on-demand episodes of this series here.")
        return {"title": show["title"], "seasons": group_episodes(rows),
                "notice": "Regional on-demand episodes from Pluto TV."}

    def stream(self, episode_id):
        eid = self.identifier(episode_id)
        boot = self.boot()
        server = urlsplit(boot.get("servers", {}).get("stitcher", ""))
        # Only send the guest JWT to a Pluto-controlled endpoint.
        if server.scheme != "https" or not (server.hostname or "").endswith(".pluto.tv") or server.username or server.password:
            raise ValueError("Pluto TV delivers no valid playback server.")
        params = dict(parse_qsl(boot.get("stitcherParams") or ""))
        params.update(jwt=boot["sessionToken"], masterJWTPassthrough="true", includeExtendedEvents="true")
        return urlunsplit((server.scheme, server.netloc, f"/v2/stitch/hls/episode/{eid}/master.m3u8", urlencode(params), ""))
