# Getem

Search series and shows, check video links and download them. This is Getem 0.7.2 as built into
**Icewolf Getem Edition**: it runs inside an Icewolf tab, in English and in Icewolf's colours.

## Start

- **Red G button** (next to uBlock Origin): on a video or series page it opens Getem and checks that page;
  on any other page it just opens Getem.
- **Main menu (☰) → Getem** opens Getem in a tab.
- **Start menu → Getem** (installed version) opens Getem in its own window.

Getem brings everything it needs in its folder: its own Python, all packages, ffmpeg and Deno (the
JavaScript runtime yt-dlp uses, e.g. for YouTube). Nothing has to be installed.
Settings are kept in `config.json` in the Getem folder (installed: `%LOCALAPPDATA%\Icewolf\Getem`,
portable: the `getem` folder next to `Icewolf.exe`).

**Keeping yt-dlp current:** after the start, Getem asks PyPI in the background whether there is a newer
yt-dlp. If there is, a notice with **Update now** appears. Getem first installs yt-dlp together with the
matching `yt-dlp-ejs` into a side folder, tests it and only then swaps it in; the next download uses the
new version without a restart. A running download finishes first, new ones wait until after the update.
If anything fails, the current version stays as it is.

## Using Getem

On the left the sidebar (Discover, Downloads, Open folder, the running download, Settings), at the top a
field for searching and links.

1. Click the field at the top (or press Ctrl+K), type a name and press Enter. Tubi, Pluto TV, ORF ON, ARD,
   ZDF and 3sat are searched at the same time; the line under the heading shows each provider's number of
   results, a running search or an error (clicking an error searches that provider again).
2. Click a result: the series opens with its picture, a season switch and the episodes.
3. Tick episodes; **Whole season** selects all of them, Shift+click selects a range. Episodes you already
   have are marked **Downloaded**.
4. The bar at the bottom shows the number, format and quality; **Download N episodes** adds them to the
   queue. Esc or **Discover** goes back to the results.

**Links:** paste a link (YouTube, TikTok, series pages, direct media links …) into the same field, also
several at once, separated by spaces or lines; pasting a link anywhere opens the field too. Getem checks
each link with yt-dlp (at most 60 seconds) and shows what is behind it: film, video, series or playlist,
the site and the seasons/episodes. For a series, Enter opens the episode selection and Ctrl+Enter downloads
every episode you don't have yet; for a single video, Enter opens it. Broken links show their own error.
**Recently pasted** (below the field) remembers the last 20 recognised links in `.cache/recent.json`; each
entry can be removed, **Clear all** empties the list.

If yt-dlp does not know a site, Getem opens it invisibly in Chrome, Edge or Brave and takes the HLS
playlist that the site's video player loads. Picture and sound are merged correctly. This takes a few
seconds per link (at most about 40) and only works without copy protection (DRM) and without signing in.

**Series and playlists:** if a link delivers a whole series or playlist, the same episode selection as for
search results opens (expand seasons, tick episodes, "Downloaded" is recognised). If the link names a season
("season-2", "staffel-2"), that season is opened right away.

**Series pages with several hosters:** if a page lists every episode at several player hosters (like
Kinoger), Getem recognises that without special rules for the site: it looks for script lists made only of
player links (hoster → seasons → episodes) and takes, per episode, the first hoster that works. A page only
counts as a series from two episodes on, and only with lists whose links all belong to the same hoster;
single videos work as before.

If that does not work for a page, a file `sites.json` next to `config.json` can describe it (not shipped,
only create it when needed). A matching entry takes precedence:

```json
{
  "sites": [
    {
      "address": "series.example/show/",
      "pattern": "data-season=\"(?P<season>\\d+)\" data-episode=\"(?P<episode>\\d+)\" href=\"(?P<url>[^\"]+)\"",
      "hosters": ["dropload.co", "voe.sx"]
    }
  ]
}
```

- `address`: the start of the page address without `https://` and `www.`.
- `pattern`: a regular expression, either per episode link with the group `(?P<url>…)` and optionally
  `(?P<season>…)`, `(?P<episode>…)` (without a number the order counts), or per hoster with `(?P<lists>…)`
  for a list `[[season 1 …], [season 2 …]]`. In JSON every `\` and `"` in the pattern is written with `\`.
- `hosters` (optional): preferred hosters first; the others follow in Getem's default order.

A faulty entry is reported with its number and the error as a warning in the log and skipped; valid entries
and the general detection still apply.

**Speed:** Getem downloads with 20 connections at once, because many streaming servers throttle each single
connection. If a site blocks that, the download restarts automatically with 8, then 4 connections; what was
already downloaded is kept.

If a site encrypts its video data itself, the download stops at once with a DRM message instead of
downloading unusable data.

**Audio tracks and subtitles** (MP4 and MKV, for all sites): if there is German, it becomes the first audio
track and English is added as the second, both labelled with their language in the player. MP4 stays MP4
when all tracks fit safely, otherwise it becomes MKV. Otherwise the site's usual audio track is kept.
Subtitles in English, German and Croatian are embedded in MKV (the default): switchable in the player, with
language names and hidden at first. With MP4 they are saved as `.srt` next to the video (e.g.
`Film [123].de.srt`), because many players don't show subtitles embedded in MP4. If Croatian is missing,
Bosnian or Serbian is used. Older subtitle files are converted to UTF-8 so that umlauts and č, ć, š, ž, đ are
right. A successful check does not guarantee a later download: availability, format choice and access can
still change.

TikTok videos are downloaded without the extra download watermark: Getem leaves out TikTok's download copies
and uses the playback versions. If none is available, an error appears instead of a file with a watermark.
Logos that are part of the original stay; existing files are not changed afterwards. MP3 is unaffected.

Keyboard: Ctrl+K (search and links), Enter / Ctrl+Enter (choose episodes / download at once), Esc (back).

### Queue

The **Downloads** page shows progress, speed and remaining time for each entry. One download runs at a time.
**Cancel** stops only the current one, the next starts at once; **Remove** takes waiting ones out.
**Cancel all** stops the current one and empties the waiting ones (after asking). **Resume** / **Restart**
continues cancelled or failed entries, partial files are kept. Finished ones can be **played** and
**shown in folder**; **Remove finished** tidies the list, **Log** shows yt-dlp's output.
If there is a yt-dlp update, the notice with **Update now** is at the top of this page.

**Settings** (sidebar): download folder, format (MP4, MKV, MP3) and quality; saved in `config.json`.

Episodes you already have are marked **Downloaded** by the ID in the file name. Tubi and Pluto TV deliver
the episode ID for this, which is also in the file name.

### Thumbnails

Tubi delivers pictures directly. MediathekView has no picture fields, so the picture comes from the
`og:image` of the item's page as soon as a row becomes visible. Found addresses are kept in
`.cache/thumbs.json`. For ARD this only partly works; if a picture is missing, a neutral picture appears.

### Search

The results of all providers are shown together, best match first. Unrelated Tubi recommendations are
hidden. Apostrophes, upper/lower case and accents are normalised: `hells kitchen` also finds
`Hell’s Kitchen`.

**Pluto TV:** search in the regional on-demand series catalogue, season/episode selection and its own
download resolver with a fresh guest token. Live TV recordings are not included. Categories are loaded page
by page and series are de-duplicated. Pluto may limit titles within a category; the provider note in the
tooltip then points out possibly missing results. No guarantee of completeness.

ARTE is not in the search, because `Mediathek.search` does not recognise the channels `ARTE.DE`, `ARTE.FR`
etc. as `ARTE`.

Connected catalogues: Tubi and Pluto TV, and ORF ON, ARD, ZDF, ARTE and 3sat through MediathekView. Tubi uses
the anonymous guest access, the season index and paged episode queries. Tokens stay in memory and are
neither saved nor logged.

MediathekView delivers currently listed topics and items, no guarantee of complete seasons. Only clear
SxxExx information is used as a season number; other items are listed under **No season**. Results can
also be magazines and documentaries. The search is limited to 1,000 items, the episode list to 10,000; a
notice appears when that is reached.

YouTube and TikTok work through links in the search field. More providers can be added as a class with
`search(name)` / `episodes(show)` in `getem/providers/`. There is no universal search interface for all
streaming sites.

### Load via USA (Tubi, Pluto TV)

Tubi and Pluto TV's US catalogue are blocked from Europe. Under **Settings → Load via USA** a switch turns
the US access on and off (off by default). Then **only Getem's own connections** go through the USA: search
and episode lists of Tubi and Pluto, link checks, downloads and the hidden browser of the player fallback,
each including name resolution. The broadcasters' libraries (ORF, ARD, ZDF, ARTE, 3sat) stay direct, because
they often block US access. The rest of the PC is not affected.

- **Tor** (default): Getem brings the official Tor and only uses US exits. No account, no file. But slow
  (about 1 MB/s; the Pluto search can take over a minute), and providers sometimes block Tor addresses. The
  Tor network is run by volunteers – please use it in moderation.
- **Your own WireGuard file** (optional, faster): a `.conf` file with a US server, e.g. from Proton VPN or
  Mullvad. Choose it in the settings or drag it there, then switch between Tor and WireGuard. Getem uses it
  through wireproxy. The file is kept only in `.cache/tunnel/` in the Getem folder and contains a secret key:
  don't share it. Getem never shows or logs its content.

If the access cannot be established or a provider blocks it, Getem says so. It never silently falls back to
the direct connection. Thumbnails are still loaded directly by the interface.

A VPN client that is already installed (e.g. Proton VPN for the whole PC) keeps working; then leave the
switch off. Please check that using a service this way is allowed for you and by the service.

## Downloads

Errors don't stop the following downloads. Not every website is supported.

Default folder in Icewolf: `Downloads\Getem` (installed) or `getem\downloads` (portable). Folder, format and
quality stay saved in `config.json` (a folder inside the Getem folder is stored relative to it, so it moves
along with a copied portable folder). Formats: **MP4** (preferably H.264 for all devices; if a video doesn't
fit, it becomes MKV), **MKV** (the default: best available version regardless of devices) or
**MP3 (audio only)**. Format and quality apply to everything added to the queue afterwards.
Quality is an upper limit; if there is no version below it, the smallest one is downloaded. Progress, speed
and remaining time apply to the current video/audio part. For segmented downloads up to four sections are
downloaded at once.

## Limits

Region, sign-in, DRM, expired content and changes by the providers can limit catalogues and downloads.
Getem imports no browser cookies and decrypts no DRM. A catalogue result is no guarantee of a download.
Use Getem only for private copies of content you are allowed to download.

## Structure

| Part | Contents |
|---|---|
| `getem/app.py` | Window (pywebview), queue, link check; `Api` = everything the interface calls |
| `getem/updater.py` | yt-dlp update (PyPI query, install into a side folder, swap with fallback) |
| `getem/config.py` | Settings in `config.json` (defaults, checks when reading, takes over the old file) |
| `getem/downloader.py` | the one yt-dlp start script (`python -m getem.downloader`) for every download and link check; registers Getem's own extractors before yt-dlp's and handles subtitles, audio tracks, MP4/MKV |
| `getem/providers/` | search and episode lists without yt-dlp: `tubi`, `pluto`, `mediathek` (ORF, ARD, ZDF, 3sat), shared helpers in `common` |
| `getem/extractors/` | yt-dlp extractors: `player_fallback` (unknown sites through their video player), `episode_lists` (series pages with episode lists of several hosters, `sites.json`), `pluto` (Pluto episodes), `tiktok` (without watermark) |
| `getem/tunnel.py` | US access: Tor or wireproxy, SOCKS + HTTP on 127.0.0.1 only |
| `frontend/` | interface: React + Vite + TypeScript + Tailwind + shadcn/ui, built into `getem/web/` |
| `tests/` | unit tests (`python -m unittest discover -s tests -t .`) |
| `build.py` | Getem's own build; Icewolf uses its pinned downloads (versions + SHA256) and its frontend build |

In Icewolf, `icewolf/getem-tab/` adds the tab mode (`server.py`, `icewolf_server.py`) and builds the runtime
folder (`build_runtime.py`).

Which extractor takes a link is decided by yt-dlp from the address. The app turns on the TikTok filter for
video downloads with `--extractor-args "tiktok:watermark=skip"`; link checks and MP3 run without it.

## Technical sources

- [yt-dlp](https://github.com/yt-dlp/yt-dlp)
- [MediathekViewWeb API](https://github.com/mediathekview/mediathekviewweb/blob/master/server/app.ts)
- [Tubi catalogue protocol](https://github.com/Breezyslasher/Kodi-Addons/blob/main/plugin.video.tubitv/resources/lib/tubi_api.py)
- [Tubi guest access protocol](https://github.com/Breezyslasher/Kodi-Addons/blob/main/plugin.video.tubitv/resources/lib/tubi_auth.py)
- [Pluto boot and playback protocol in Streamlink](https://github.com/streamlink/streamlink/blob/master/src/streamlink/plugins/pluto.py)
- [Pluto catalogue protocol in OpenViX](https://github.com/OpenViX/PlutoTV/blob/master/src/PlutoDownload.py)
