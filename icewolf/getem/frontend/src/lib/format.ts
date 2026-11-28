import type { Episode, LinkResult, QueueItem, RecentLink, Route, Season, Show, Tunnel } from "./bridge";

export const ROUTE_LABEL: Record<Route, string> = { tor: "Tor", wireguard: "WireGuard" };

/** State of the US route in one sentence; the same text in the top bar and in the settings. */
export function tunnelText(tunnel: Tunnel | undefined | null, on: boolean) {
  if (!on || !tunnel || tunnel.state === "off") return "Off. Getem connects directly.";
  const route = ROUTE_LABEL[tunnel.route ?? "tor"];
  if (tunnel.state === "starting") return `Connecting via ${route} …`;
  if (tunnel.state === "ready") return `Connected via USA (${route}).`;
  return tunnel.message || "US access not available.";
}

export const PROVIDER_NAMES: Record<string, string> = {
  tubi: "Tubi",
  ORF: "ORF ON",
  ARD: "ARD",
  ZDF: "ZDF",
  "3sat": "3sat",
  pluto: "Pluto TV",
};
// MediathekView liefert Sendungen und Themen, keine reinen Serien.
const MEDIATHEK = new Set(["ORF", "ARD", "ZDF", "3sat"]);

export const providerName = (provider: string) => PROVIDER_NAMES[provider] ?? provider;

export const count = (n: number, one: string, many: string) =>
  `${n.toLocaleString("en-US")} ${n === 1 ? one : many}`;

export const showsLabel = (provider: string, n: number) =>
  MEDIATHEK.has(provider) ? count(n, "programme", "programmes") : count(n, "series", "series");

/** "51 min", "1 h 38 min" – empty when the length is unknown. */
export function duration(seconds: number | null | undefined) {
  const minutes = Math.round((Number(seconds) || 0) / 60);
  if (minutes <= 0) return "";
  if (minutes < 60) return `${minutes} min`;
  const rest = minutes % 60;
  return `${Math.floor(minutes / 60)} h${rest ? ` ${rest} min` : ""}`;
}

/** yt-dlp's remaining time ("06:12", "1:02:03") as "6 min left"; anything else is not shown. */
export function remaining(eta: string) {
  if (!/^\d+(:\d{1,2}){1,2}$/.test(eta.trim())) return "";
  const seconds = eta
    .trim()
    .split(":")
    .reduce((total, part) => total * 60 + Number(part), 0);
  return seconds < 60 ? "less than 1 min left" : `${duration(seconds)} left`;
}

export function progressText(item: Pick<QueueItem, "pct" | "eta" | "note">) {
  if (item.note) return item.pct == null ? item.note : `${Math.floor(item.pct)} %, ${item.note}`;
  if (item.pct == null) return "Starting …";
  return [`${Math.floor(item.pct)} %`, remaining(item.eta)].filter(Boolean).join(", ");
}

export const ageRating = (rating: string | null | undefined) =>
  /^\d+$/.test(rating ?? "") ? `${rating}+` : "";

/** An episode's own name; "S01E02 - Titel" loses the code, an empty title becomes "Episode 2". */
export function episodeName(episode: Pick<Episode, "title" | "number">) {
  const title = String(episode.title ?? "")
    .replace(/^S\d+\s*[:：]?\s*E\d+\s*[-–:]\s*/i, "")
    .trim();
  return title || (episode.number != null ? `Episode ${episode.number}` : "Untitled");
}

export function cardMeta(show: Show) {
  return [
    providerName(show.provider),
    show.us_only ? "US only" : "",
    show.count ? count(show.count, "item", "items") : show.year ? String(show.year) : "",
    ageRating(show.rating),
  ]
    .filter(Boolean)
    .join(", ");
}

const normalized = (text: string) =>
  text
    .normalize("NFKD")
    .replace(/[̀-ͯ]/g, "")
    .toLowerCase()
    .replace(/['’‘`ʼ]/g, "")
    .match(/[\p{L}\p{N}]+/gu)
    ?.join(" ") ?? "";

/** 0 exact, 1 starts with the query, 2 every word matches a word start, 3 anything else. */
export function relevance(title: string, query: string) {
  const t = normalized(title);
  const q = normalized(query);
  if (t === q) return 0;
  if (t.startsWith(`${q} `)) return 1;
  const words = t.split(" ");
  return q.split(" ").every((part) => words.some((word) => word.startsWith(part))) ? 2 : 3;
}

/** All providers in one list: best match first, ties in provider order, each provider's own order kept. */
export function mergeShows(results: { provider: string; shows: Show[] }[], query: string) {
  return results
    .flatMap(({ shows }, providerIndex) =>
      shows.map((show, index) => ({ show, key: [relevance(show.title, query), providerIndex, index] })),
    )
    .sort((a, b) => a.key[0] - b.key[0] || a.key[1] - b.key[1] || a.key[2] - b.key[2])
    .map(({ show }) => show);
}

/** Pasted text: several links per line or separated by spaces count one by one, duplicates once. */
export function splitLinks(text: string) {
  const parts = text.split(/\s+/).filter(Boolean);
  const isLinks = parts.some((part) => /^https?:\/\//i.test(part));
  return isLinks ? [...new Set(parts)] : [];
}

export function siteOf(url: string) {
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return url;
  }
}

/** "Series" when the page numbers seasons, otherwise a playlist; long single videos count as films. */
export function linkKind(result: LinkResult) {
  if (result.kind === "collection")
    return result.collection.seasons.some((season) => season.number != null) ? "Series" : "Playlist";
  return (result.dur ?? 0) >= 40 * 60 ? "Film" : "Video";
}

export const episodeCount = (seasons: Season[]) =>
  seasons.reduce((sum, season) => sum + season.episodes.length, 0);

/** "Series from kinoger.com with 4 seasons and 44 episodes", "Film from cinejoy.pk, 2 h 4 min" */
export function linkSummary(result: LinkResult, url: string) {
  const from = `${linkKind(result)} from ${siteOf(url)}`;
  if (result.kind === "video") return [from, duration(result.dur)].filter(Boolean).join(", ");
  const seasons = result.collection.seasons.filter((season) => season.number != null).length;
  const episodes = count(episodeCount(result.collection.seasons), "episode", "episodes");
  return seasons
    ? `${from} with ${count(seasons, "season", "seasons")} and ${episodes}`
    : `${from} with ${episodes}`;
}

export function recentDetail(item: RecentLink, present: boolean) {
  const what = item.kind === "collection" ? count(item.episodes ?? 0, "episode", "episodes") : "";
  return [siteOf(item.url), present ? "downloaded" : what].filter(Boolean).join(", ");
}

/** Last two parts of the target folder, enough to recognise it ("Downloads\Getem"). */
export const folderLabel = (folder: string) => folder.split(/[/]/).filter(Boolean).slice(-2).join("\\");

export function formatHint(format: string) {
  if (format.startsWith("MP3")) return "as MP3, audio only";
  if (format === "MP4") return "as MP4, subtitles as .srt files next to it";
  return `as ${format} with embedded subtitles`;
}
