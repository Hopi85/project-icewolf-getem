<div align="center">

<img src="setup/assets/logo512.png" alt="Icewolf logo" width="150">

# Project Icewolf – Getem Edition

**A private, fast and debloated browser with a frost-blue look.**<br>
Built on the LibreWolf engine, with the **Getem** video downloader built in.<br>No telemetry, no AI, no accounts, no clutter.

![Platform: Windows](https://img.shields.io/badge/platform-Windows%2010%20%7C%2011-1f6feb)
![Engine: LibreWolf](https://img.shields.io/badge/engine-LibreWolf-3d8bfd)
![License: MPL 2.0](https://img.shields.io/badge/license-MPL%202.0-0b3d91)
![Telemetry: none](https://img.shields.io/badge/telemetry-none-2ea043)
![Getem: built in](https://img.shields.io/badge/Getem-built%20in-e3242b)

**[⬇ Download the latest version](../../releases/latest)**

<sub>Just want the browser? Use the main <a href="https://github.com/Hopi85/project-icewolf"><b>Project Icewolf</b></a> repository, which has no Getem.</sub>

</div>

---

## ❄ Why Icewolf?

Most browsers send usage data home, push accounts and AI features, and fill the start page with news and sponsored tiles. Icewolf takes the privacy-focused **LibreWolf** browser and strips it down even further:

| | |
|---|---|
| 🔒 **Zero telemetry** | Built out of the engine by LibreWolf and locked off a second time by Icewolf. |
| 🧹 **Debloated** | No AI, no Mozilla account or Sync, no password manager, no translation, no Pocket, no promos. |
| 🛡 **Ad & tracker blocking** | uBlock Origin built in, strict tracking protection, HTTPS-only, encrypted DNS. |
| 🔍 **DuckDuckGo** | Default search, straight from the address bar. |
| 🧊 **Empty start page** | Just the Icewolf logo. No shortcuts, sponsors, news or ads. |
| 🌙 **Dark mode** | One click in the main menu. |
| 🔥 **Forget button** | A flame in the toolbar wipes your recent browsing data. |
| 💼 **Portable version** | Runs from any folder or USB stick, no installation needed. |
| 🔄 **Automatic updates** | New LibreWolf security updates are checked, verified and installed automatically. |
| 🎬 **Getem built in** | Search series on Tubi, Pluto TV, ORF, ARD, ZDF and 3sat, or paste a link, and download inside a browser tab. One click on the red **G** sends the current page to Getem. |

---

## ⬇ Download & install

Go to **[Releases](../../releases/latest)** and pick one:

| File | For |
|---|---|
| `IcewolfSetup-Getem-v<version>.exe` | **Installer**: installs Icewolf with Getem, a Start menu entry and automatic updates. |
| `IcewolfPortable-Getem-v<version>.zip` | **Portable**: extract anywhere and start `Icewolf.exe`. Nothing is installed. |

Want Icewolf without Getem? Download it from the main <a href="https://github.com/Hopi85/project-icewolf"><b>Project Icewolf</b></a> repository.

> **"Windows protected your PC"?** The setup isn't code-signed (a certificate costs money), so Windows warns about it. Click **More info → Run anyway**. On PCs with Windows 11 *Smart App Control* switched on, unsigned programs are blocked outright and Icewolf can't run there until it has a code-signing certificate. Each file has a `.sha256` checksum so you can check that your download wasn't altered.

**Import your bookmarks** from Chrome, Edge, Brave, Opera or Vivaldi: *Settings → General → Import browser data*.

---

## 🎬 Getem: video search & download

Both versions include Getem 0.7.2, a video search and download tool that lives right inside Icewolf, in Icewolf's frost-blue look.

| | |
|---|---|
| <img src="setup/assets/getem-g@2x.png" width="28" alt="G"> **One-click button** | On a video page (YouTube, TikTok, a series page, …), click the red **G** next to uBlock Origin. Getem opens in a tab and checks the page: a single video or film can be downloaded right away, a series opens with its seasons and episodes to choose from. On any other page (new tab, settings) the button simply opens Getem. |
| 🔎 **Search** | Type a title at the top (or press Ctrl+K): Tubi, Pluto TV, ORF ON, ARD, ZDF and 3sat are searched at the same time. Pick episodes, choose MP4, MKV or MP3 and the quality, and download. |
| 📑 **Getem in a tab** | **Main menu (☰) → Getem** opens Getem inside Icewolf. The Start menu entry opens it in its own window. |
| 📁 **Downloads** | Installer: saved to `Downloads\Getem`. Portable: saved to `getem\downloads` inside the portable folder, so they stay on your USB stick. You can change the folder in Getem's settings. |
| 📦 **Nothing to install** | Getem brings its own Python, ffmpeg and tools. No Python installation, no setup window on first use. yt-dlp (the part that follows website changes) can be updated from Getem's settings. |
| 🇺🇸 **Load via USA (optional)** | Tubi and Pluto TV's US catalogue are blocked in Europe. A switch in Getem (off by default) routes only Getem's own connections through Tor or your own WireGuard file. Check that this is allowed for you and by the service. |
| 🔐 **Safe by design** | Getem runs as a small local server that is only reachable from your own PC (`127.0.0.1`) and needs a new random key on every start. Websites can't talk to it, and the key never appears in the address bar or your history (the Getem tab is opened with a one-time code). It stops by itself when it's no longer used, and at once when Icewolf closes. Every component is checked when Icewolf is built: fixed versions with SHA256 checksums, and digital signatures where the maker signs (Python, Deno). |

> ⚖ **Use responsibly.** Getem is meant for private copies of content you're allowed to download. Respect copyright and each service's terms. Getem can't download DRM-protected content such as Netflix or Disney+. Downloading from some sites may still be restricted by law in your country (e.g. if it works around a site's technical protection), so check what applies to you.

---

## 🧹 What's removed

| Area | Status |
|---|---|
| Telemetry | Removed by LibreWolf and locked off by Icewolf (Glean, studies, crash reports, region lookup, attribution) |
| Mozilla account / Sync | Removed: disabled, locked and hidden |
| Password manager & autofill | Removed: disabled, locked and hidden |
| AI | Removed: chatbot, link previews, smart tab groups, AI history search, Google Lens |
| Start page & new tab | Empty except for the Icewolf logo |
| Translation, "More tools", default-browser prompt | Removed and hidden |
| Other bloat | Firefox View, Pocket, screenshots, shopping checker, Reader View, promos, push notifications, autostart |
| Branding | Icewolf everywhere: window, taskbar, About, Settings and Windows prompts |

Telemetry, ads and AI settings are **locked**, so updates can't bring them back. Everything else can be changed in the settings, and your choice is kept.

---

## 🛡 Privacy & security

- **Blocking:** uBlock Origin (with malware and phishing lists) plus strict tracking protection.
- **Connections:** HTTPS-only mode, encrypted DNS (Quad9), no WebRTC IP leaks, TLS 1.2+.
- **Hardening:** strict certificate pinning, no JavaScript in PDFs, add-ons injected by other programs are blocked.
- **Fingerprinting:** Firefox's fingerprinting protection is on. LibreWolf's stricter "resist fingerprinting" mode is off, because it breaks dark mode and time zones.
- **Verified engine:** every build and every update checks LibreWolf's OpenPGP signature over the complete package (including the browser's own program code in `omni.ja`), the checksum, the announced version, and the Windows signature of every program file. LibreWolf's main key is built in; only keys approved by it are accepted. If anything doesn't match, nothing is installed. Note: `icewolf.exe` itself is a rebranded copy of LibreWolf's signed `librewolf.exe`, so it carries no signature (Windows may warn about it, see the note on the setup above).
- **Updates that arrive:** the installed version prepares updates in the background, even while the browser is open, and installs them within seconds after you close it. Icewolf shows a bar when an update is waiting, and warns if updates keep failing.
- **Phishing and malware protection:** encrypted DNS goes to Quad9, which blocks known dangerous websites. If Quad9 can't be reached, your normal DNS is used, so the browser keeps working on networks that block it; *Strict protection* in the Icewolf settings switches that off.
- **Deliberate trade-offs (inherited from LibreWolf):** Google Safe Browsing is off. It can't be switched on, because LibreWolf has no access key for Google's service. Certificate revocation is checked with CRLite instead of OCSP (OCSP tells the certificate authority which sites you visit).
- **The only connections left:** engine updates (including LibreWolf's public key from keys.openpgp.org), uBlock filter lists, security blocklists and encrypted DNS. None of them sends browsing or usage data.
- **Getem** connects only while it runs: to the sites and catalogues you search or download from, and to PyPI to check for a new yt-dlp. With "Load via USA" on, Getem's own connections to Tubi and Pluto go through Tor or your WireGuard server.

---

## 💡 Good to know

- **The most useful switches** are in *Settings → About Icewolf*: check for updates, stay signed in, protected video, notifications, strict protection and default browser. The page opens once after the installation.
- **Logged out after closing?** Cookies are deleted when Icewolf closes. Switch on *Stay signed in to websites* there.
- **Your own `librewolf.overrides.cfg` is not used.** Icewolf's settings are part of its program files, and LibreWolf's per-user overrides file is switched off: Icewolf runs its own browser scripts with full rights, and that file would run the same way, so any program on the PC could have used it to change the browser. Change settings in the browser or in `about:config` instead.
- **Netflix / Spotify don't play?** Switch on *Play protected video* there (it downloads Google's Widevine component), wait a few minutes and restart Icewolf.
- **A 3D site or game doesn't load?** WebGL is off for privacy. Set `webgl.disabled` to `false` in `about:config`.
- **Pin to taskbar:** open the Start menu, right-click **Icewolf**, choose **Pin to taskbar**.
- **Getem problem?** Errors appear in a message box. For details, send `getem-button-log.txt` (browser profile folder) plus `host-log.txt` and `server-log.txt` from Getem's `.cache` folder (installer: `%LOCALAPPDATA%\Icewolf\Getem\.cache`, portable: `getem\.cache`), and `launcher-log.txt` from `%APPDATA%\Icewolf` (installer).
- **First start after installing or updating:** Icewolf unpacks Getem for your Windows account in the background (about 250 MB, a few seconds to a minute). If you click Getem during that time, it opens as soon as it's ready.

---

## 🔧 Build it yourself

Only Windows' built-in tools and an internet connection are needed:

1. Download this repository (**Code → Download ZIP**) and extract it.
2. Double-click **`Build-Icewolf-Setup.bat`**.
3. The `dist` folder opens with the installer and the portable version, both with Getem.

The build downloads the newest signed LibreWolf release from LibreWolf's official servers and **stops unless** the checksum matches and every program file is validly signed by LibreWolf's publisher (or, for Microsoft's C++ runtime files, by Microsoft). The installer checks the signatures again on each PC. If something fails, `build-log.txt` explains why.

For Getem, the build also downloads its embedded Python (python.org), Deno, Tor, wireproxy and the Python packages (PyPI), each with a fixed version and SHA256 checksum, and builds Getem's interface with Node.js (if Node.js isn't installed, a fixed portable version is downloaded and checked). Downloads are kept in `build-cache\getem`, so the next build is faster.

GitHub also builds Icewolf automatically every week and for every version tag (`v1.0`, `v1.1`, …), see [`.github/workflows`](.github/workflows).

<details>
<summary>Project layout</summary>

| Path | Contents |
|---|---|
| `build.ps1`, `Build-Icewolf-Setup.bat` | Build script and one-click starter |
| `setup/` | Installer, portable launcher and updater (C#) |
| `icewolf/config/` | Browser settings: defaults, policies, locked prefs, theme (`userChrome.css`, `userContent.css`) |
| `icewolf/getem/` | Getem 0.7.2 (Python + React interface in `frontend/`), English, Icewolf colours |
| `icewolf/getem-tab/` | Getem's browser-tab server, `build_runtime.py` (builds Getem's runtime) and `requirements-locked.txt` (package checksums) |
| `setup/GetemHost.cs`, `setup/getem-tab.js` | Getem launcher and the in-browser button / menu entry |
| `icewolf/branding/`, `setup/assets/` | Logo and artwork |

</details>

---

## 📜 License & credits

- **Project Icewolf** is licensed under the **[Mozilla Public License 2.0](LICENSE)**.
- **Browser engine:** [LibreWolf](https://librewolf.net), based on Mozilla Firefox (MPL 2.0). The release files contain LibreWolf's signed program files. Source code: <https://codeberg.org/librewolf>.
- **Ad blocker:** uBlock Origin (GPLv3), bundled by LibreWolf.
- **Getem** includes [Python](https://www.python.org) (PSF License), [yt-dlp](https://github.com/yt-dlp/yt-dlp) (Unlicense) and other open-source Python packages, [ffmpeg](https://ffmpeg.org) (from [imageio-ffmpeg](https://github.com/imageio/imageio-ffmpeg); GPL, source code at ffmpeg.org), [Deno](https://deno.com) (MIT), [Tor](https://www.torproject.org) (BSD) and [wireproxy](https://github.com/windtf/wireproxy) (ISC), each under its own license.

Icewolf is an independent project and not affiliated with LibreWolf or Mozilla. Firefox is a trademark of the Mozilla Foundation.

---

<div align="center">

## ☕ Support the project

If you like Icewolf and Getem and want to support their development, you can buy me a coffee:

<a href='https://ko-fi.com/H0K72BCG8V' target='_blank'><img height='36' style='border:0px;height:36px;' src='https://storage.ko-fi.com/cdn/kofi6.png?v=6' border='0' alt='Buy Me a Coffee at ko-fi.com' /></a>

</div>
