"""Tubi: series search and complete season lists through its web API."""
import base64
from concurrent.futures import ThreadPoolExecutor
import hashlib
import hmac
import json
import secrets
import threading
import time
from urllib.error import HTTPError
import uuid
from urllib.parse import urlencode

from .common import first_image, group_episodes, number, relevance, request_json, sort_shows

# Gleichzeitig geladene Staffeln; mehr bringt kaum etwas und sähe für Tubi wie Massenabruf aus.
SEASON_WORKERS = 8
# Gemerkter Gastzugang (Gerät + Token): Die Anmeldung kostet über Tor zwei Anfragen (~2 s) und
# gilt laut Tubi eine Weile; bis kurz vor Ablauf nutzt jede Suche denselben.
SESSION = {"device": None, "token": None, "until": 0.0}
SESSION_LOCK = threading.Lock()


class Tubi:
    account = "https://account.production-public.tubi.io"
    content = "https://content-cdn.production-public.tubi.io"

    def __init__(self, request=request_json):
        self.request = request
        self.headers = {"Origin": "https://tubitv.com", "Referer": "https://tubitv.com/", "Accept-Language": "en-US"}
        with SESSION_LOCK:
            fresh = SESSION["token"] and time.time() < SESSION["until"]
            self.device = SESSION["device"] if fresh else str(uuid.uuid4())
            if fresh:
                self.headers["Authorization"] = "Bearer " + SESSION["token"]

    def authorize(self):
        verifier = secrets.token_hex(16)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode()
        key = self.request(self.account + "/device/anonymous/signing_key", {
            "challenge": challenge, "version": "1.0.0", "platform": "web", "device_id": self.device}, self.headers)
        path = "/device/anonymous/token"
        body = json.dumps({"verifier": verifier, "id": key["id"], "platform": "web", "device_id": self.device}, separators=(",", ":"))
        digest = lambda data: hashlib.sha256(data.encode()).hexdigest()
        stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
        canonical = f"POST\n{path}\n\ncontent-type:application/json\n\ncontent-type\n{digest(body)}"
        signing = b"TUBI" + base64.b64decode(key["key"])
        for part in (stamp[:8], "tubi_request"):
            signing = hmac.digest(signing, part.encode(), "sha256")
        signature = hmac.new(signing, f"TUBI-HMAC-SHA256\n{stamp}\n{digest(canonical)}".encode(), "sha256").hexdigest()
        query = urlencode({"X-Tubi-Algorithm": "TUBI-HMAC-SHA256", "X-Tubi-Date": stamp,
                           "X-Tubi-Expires": 30, "X-Tubi-SignedHeaders": "content-type", "X-Tubi-Signature": signature})
        token = self.request(self.account + path + "?" + query, body, self.headers)
        self.headers["Authorization"] = "Bearer " + token["access_token"]
        lifetime = number(token.get("expires_in")) or 3600
        with SESSION_LOCK:
            SESSION.update(device=self.device, token=token["access_token"],
                           until=time.time() + max(60, lifetime - 120))

    def get(self, host, path, params):
        if "Authorization" not in self.headers:
            self.authorize()
        try:
            return self.request(host + path + "?" + urlencode(params), headers=self.headers)
        except HTTPError as exc:
            if exc.code != 401:
                raise
        # Gemerkter Zugang abgelaufen oder widerrufen: neu anmelden und die Anfrage einmal wiederholen.
        with SESSION_LOCK:
            SESSION.update(token=None, until=0.0)
        self.device = str(uuid.uuid4())
        self.authorize()
        return self.request(host + path + "?" + urlencode(params), headers=self.headers)

    def search(self, name):
        data = self.get("https://search.production-public.tubi.io", "/api/v3/search",
                        {"search": name, "is_kids_mode": "false"})
        contents = data.get("contents")
        if not isinstance(contents, dict):
            raise ValueError("Tubi delivers an unknown search format.")
        results = []
        seen = set()
        for item in contents.values():
            if item.get("type") not in ("s", "series") or not item.get("id"):
                continue
            if relevance(item.get("title", ""), name) is None or str(item["id"]) in seen:
                continue
            seen.add(str(item["id"]))
            results.append({"id": str(item["id"]), "title": item.get("title") or str(item["id"]),
                            "year": number(item.get("year") or item.get("release_year")),
                            "detail": str(item.get("year") or item.get("release_year") or ""), "provider": "tubi",
                            "desc": item.get("description") or "", "tags": list(item.get("tags") or [])[:3],
                            "rating": ((item.get("ratings") or [{}])[0] or {}).get("value"),
                            "wide": first_image(item.get("landscape_images"), item.get("thumbnails")),
                            "poster": first_image(item.get("posterarts"))})
        return {"shows": sort_shows(results, name), "notice": "Only matching series titles; unrelated recommendations hidden. Availability depends on region and provider."}

    def episodes(self, show):
        sid = show["id"]
        index = self.get(self.content, f"/api/v3/series/{sid}/episodes", {"platform": "web"})
        seasons = index.get("episodes_by_season")
        if not isinstance(seasons, list):
            raise ValueError("Tubi delivers no readable season list.")
        for season in seasons:
            if season.get("season") is None:
                raise ValueError("Season number missing in Tubi's answer.")
        # Jede Staffel braucht eigene Anfragen (Tubi liefert höchstens 20 Folgen je Seite). Nacheinander dauerte
        # das bei langen Serien fast eine Minute (Hell's Kitchen: 23 Staffeln, 25 Anfragen); gleichzeitig nur Sekunden.
        with ThreadPoolExecutor(SEASON_WORKERS) as pool:
            per_season = list(pool.map(lambda season: self.season(sid, season), seasons))
        rows = [row for season_rows in per_season for row in season_rows]
        if not rows:
            raise ValueError("No episodes were returned for this series.")
        return {"title": show["title"], "seasons": group_episodes(rows), "notice": "All episodes delivered by the provider. Download availability is checked when it starts."}

    def season(self, sid, season):
        """All episodes of one season, page by page; checked against the count from the series index."""
        sn = season["season"]
        expected = len(season.get("episodes") or [])
        rows, seen = [], set()
        for page in range(1, 501):
            data = self.get(self.content, "/api/v3/content", {"app_id": "tubitv", "platform": "web",
                "device_id": self.device, "content_id": sid, "pagination[season]": sn,
                "pagination[page_in_season]": page, "pagination[page_size_in_season]": 20})
            episodes = [e for child in data.get("children", []) for e in child.get("children", [])]
            fresh = [e for e in episodes if e.get("id") is not None and str(e["id"]) not in seen]
            if episodes and not fresh:
                raise ValueError("Tubi repeats a results page; please try again later.")
            for e in fresh:
                seen.add(str(e["id"]))
                rows.append({"url": f"https://tubitv.com/tv-shows/{e['id']}", "season": sn,
                             "number": e.get("episode_number"), "title": e.get("title") or f"Episode {e['id']}",
                             "id": str(e["id"]), "dur": number(e.get("duration")), "desc": e.get("description") or "",
                             "img": first_image(e.get("thumbnails"))})
            if (expected and len(seen) >= expected) or len(episodes) < 20:
                if expected and len(seen) < expected:
                    raise ValueError(f"Season {sn} only partly loaded ({len(seen)}/{expected}). Please try again.")
                return rows
        raise ValueError("Too many result pages. No complete list loaded.")
