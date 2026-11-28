"""Public broadcasters (ORF, ARD, ZDF, ARTE, 3sat) through MediathekViewWeb."""
import re

from .common import group_episodes, number, request_json


class Mediathek:
    def __init__(self, channel, request=request_json):
        self.channel, self.request = channel, request

    def rows(self, query, field, limit):
        result, seen = [], set()
        for offset in range(0, limit, 200):
            data = self.request("https://mediathekviewweb.de/api/query", {
                "queries": [{"fields": ["channel"], "query": self.channel}, {"fields": [field], "query": query}],
                "sortBy": "timestamp", "sortOrder": "desc", "future": False, "offset": offset, "size": 200})
            payload = data.get("result", {})
            page = payload.get("results")
            if not isinstance(page, list):
                raise ValueError("MediathekView answers in an unknown format.")
            fresh = [row for row in page if str(row.get("id") or row.get("url_website") or row.get("url_video")) not in seen]
            if page and not fresh:
                raise ValueError("MediathekView repeats results; loading stopped.")
            for row in fresh:
                seen.add(str(row.get("id") or row.get("url_website") or row.get("url_video")))
            result.extend(fresh)
            total = payload.get("queryInfo", {}).get("totalResults")
            if len(page) < 200 or (isinstance(total, int) and offset + len(page) >= total):
                return result, False
        return result, True

    def search(self, name):
        rows, limited = self.rows(name, "topic", 1000)
        shows = {}
        for row in rows:
            channel, topic = row.get("channel", ""), row.get("topic", "")
            if channel.casefold() != self.channel.casefold() or not topic:
                continue
            # Rows arrive newest first, so the first one supplies text and preview page.
            show = shows.setdefault(topic, {"id": topic, "title": topic, "provider": self.channel, "detail": channel,
                                            "desc": row.get("description") or "", "page": row.get("url_website"), "count": 0})
            show["count"] += 1
        return {"shows": sorted(shows.values(), key=lambda s: s["title"]),
                "notice": "Search limited to 1,000 items; try a more specific search term." if limited else
                "Programmes/topics from MediathekView; also includes documentaries, shows and magazines."}

    def episodes(self, show):
        rows, limited = self.rows(show["id"], "topic", 10000)
        episodes = []
        for row in rows:
            if row.get("channel", "").casefold() != self.channel.casefold() or row.get("topic") != show["id"]:
                continue
            title = row.get("title") or "Untitled"
            match = re.search(r"\bS(\d+)\s*[: ._-]*E(\d+)\b|\((\d+)/(\d+)\)", title, re.I)
            season, episode = (number(match[1]), number(match[2])) if match and match[1] else (None, None)
            url = row.get("url_website") or row.get("url_video_hd") or row.get("url_video")
            episodes.append({"url": url, "title": title, "season": season, "number": episode,
                             "dur": number(row.get("duration")), "desc": row.get("description") or "",
                             "page": row.get("url_website")})
        seasons = group_episodes(episodes)
        if not seasons:
            raise ValueError("No currently listed episodes found.")
        return {"title": show["title"], "seasons": seasons, "notice":
                ("Note: result limit reached; list incomplete. " if limited else "") +
                "Items currently in the index, no guarantee of complete seasons. Without a clear season number: No season."}
