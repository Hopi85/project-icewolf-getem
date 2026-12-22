/* ICEWOLF-CORE
 * No automatic "pin to taskbar / Start menu" offers from the engine: it would create its own
 * shortcut under the engine's built-in name. Pin Icewolf yourself via its Start menu entry
 * (right-click > Pin to taskbar) - that uses the Icewolf name and logo.
 */
try {
  (function () {
    const Svc = (typeof Services !== "undefined") ? Services : null;
    if (!Svc) return;
    function neutralizePinning() {
      for (const url of ["resource:///modules/ShellService.sys.mjs",
                         "moz-src:///browser/components/shell/ShellService.sys.mjs"]) {
        try {
          const ShellService = ChromeUtils.importESModule(url).ShellService;
          if (!ShellService) continue;
          ShellService.doesAppNeedPin = async () => false;
          ShellService.doesAppNeedStartMenuPin = async () => false;
          ShellService.pinCurrentAppToTaskbarAsync = async () => { };
          ShellService.pinToStartMenu = async () => false;
          return url;
        } catch (e) { }
      }
      return null;
    }
    let pinResult = null;   // logged once the profile folder is available (see below)
    // Policies run after the config file and unlock the settings they touch: lock these (off) again.
    function relock() {
      const def = Svc.prefs.getDefaultBranch("");
      for (const n of ["browser.ml.chat.enabled", "browser.ml.chat.page", "browser.ml.linkPreview.enabled",
                       "browser.tabs.groups.smart.userEnabled", "pdfjs.enableAltText",
                       "browser.urlbar.suggest.quicksuggest.sponsored", "browser.translations.enable"]) {
        try { Svc.prefs.unlockPref(n); def.setBoolPref(n, false); Svc.prefs.lockPref(n); } catch (e) { }
      }
    }
    Svc.obs.addObserver({ observe() {
      try { pinResult = neutralizePinning(); } catch (e) { }
      relock();
    } }, "final-ui-startup");

    // ---- DuckDuckGo: make sure it exists and is the default (once - you can change it later).
    // Added here instead of by policy: a policy engine with the same name as a built-in one can
    // stop the whole search list from loading. Steps are logged to icewolf-search-log.txt (profile).
    function slog(msg) {
      try {
        const f = Svc.dirsvc.get("ProfD", Ci.nsIFile); f.append("icewolf-search-log.txt");
        if (f.exists() && f.fileSize > 64 * 1024) f.remove(false);
        const fos = Cc["@mozilla.org/network/file-output-stream;1"].createInstance(Ci.nsIFileOutputStream);
        fos.init(f, 0x02 | 0x08 | 0x10, 0o600, 0);
        const out = Cc["@mozilla.org/intl/converter-output-stream;1"].createInstance(Ci.nsIConverterOutputStream);
        out.init(fos, "UTF-8"); out.writeString(new Date().toISOString() + "  " + msg + "\r\n"); out.close();
      } catch (e) { }
    }
    // The search service moved around in newer engine versions - find it wherever it is.
    function findSearchService(win) {
      const tries = [
        () => Svc.search,
        () => win && win.Services && win.Services.search,
        () => ChromeUtils.importESModule("moz-src:///toolkit/components/search/SearchService.sys.mjs").SearchService,
        () => ChromeUtils.importESModule("resource://gre/modules/SearchService.sys.mjs").SearchService,
        () => Cc["@mozilla.org/browser/search-service;1"].getService(Ci.nsISearchService)
      ];
      for (let i = 0; i < tries.length; i++) {
        try {
          const s = tries[i]();
          if (s && typeof s.init === "function" && typeof s.getEngines === "function") { slog("search service found (way " + (i + 1) + ")"); return s; }
        } catch (e) { }
      }
      return null;
    }
    // Diagnostics for the search engine list (written to icewolf-search-log.txt)
    async function diagnoseSearch(win) {
      const pref = (n) => {
        try {
          const t = Svc.prefs.getPrefType(n);
          if (t === Svc.prefs.PREF_STRING) return JSON.stringify(Svc.prefs.getStringPref(n));
          if (t === Svc.prefs.PREF_BOOL) return String(Svc.prefs.getBoolPref(n));
          if (t === Svc.prefs.PREF_INT) return String(Svc.prefs.getIntPref(n));
          return "(not set)";
        } catch (e) { return "(error " + e + ")"; }
      };
      for (const n of ["general.config.filename", "librewolf.cfg.version", "services.settings.server",
                       "services.settings.load_dump", "browser.search.region", "intl.locale.requested"])
        slog("pref " + n + " = " + pref(n));
      try {
        const U = ChromeUtils.importESModule("resource://services-settings/Utils.sys.mjs").Utils;
        slog("RS server " + U.SERVER_URL + " | load dumps " + U.LOAD_DUMPS);
        try { slog("RS dump search-config-v2: " + await U.hasLocalDump("main", "search-config-v2")); } catch (e) { slog("hasLocalDump: " + e); }
      } catch (e) { slog("RS Utils: " + e); }
      try {
        const r = await win.fetch("resource://app-defaults/settings/main/search-config-v2.json");
        const t = await r.text();
        slog("dump file readable: " + r.ok + ", " + t.length + " chars");
      } catch (e) { slog("dump file NOT readable: " + e); }
      try {
        const RS = ChromeUtils.importESModule("resource://services-settings/remote-settings.sys.mjs").RemoteSettings;
        const recs = await RS("search-config-v2").get({ syncIfEmpty: false });
        slog("RS search-config-v2 records: " + recs.length);
      } catch (e) { slog("RS get failed: " + e + (e && e.stack ? "\n" + e.stack : "")); }
    }

    async function ensureDuckDuckGo(win) {
      slog("pin-to-taskbar prompts: " + (pinResult ? "switched off (" + pinResult + ")" : "NOT switched off - engine module not found"));
      try { await diagnoseSearch(win); } catch (e) { slog("diagnose: " + e); }
      const search = findSearchService(win);
      if (!search) { slog("ERROR search service not found"); return; }
      slog("Icewolf search check started (" + Svc.appinfo.version + ")");
      // init() normally takes milliseconds; if it hangs, say so instead of waiting forever
      await Promise.race([
        search.init(),
        new Promise((_, reject) => ChromeUtils.importESModule("resource://gre/modules/Timer.sys.mjs")
          .setTimeout(() => reject(new Error("search service did not start within 30 s")), 30000))
      ]);
      slog("search service ready");
      let engines = [];
      try { engines = await search.getEngines(); } catch (e) { slog("getEngines failed: " + e); }
      slog("engines: " + (engines.map((x) => x.name).join(", ") || "(none)"));
      const find = () => engines.find((x) => x.name === "DuckDuckGo") ||
                         engines.find((x) => /^duckduckgo/i.test(x.name) && !/lite|html/i.test(x.name)) ||
                         engines.find((x) => /duckduckgo/i.test(x.name));
      let ddg = find();
      if (!ddg) {
        const url = "https://duckduckgo.com/?q={searchTerms}";
        const tries = [
          () => search.addUserEngine({ name: "DuckDuckGo", url, alias: "@ddg" }),
          () => search.addUserEngine("DuckDuckGo", url, "@ddg")
        ];
        for (const t of tries) {
          try { await t(); break; } catch (e) { slog("addUserEngine: " + e); }
        }
        try { engines = await search.getEngines(); } catch (e) { }
        ddg = find();
        slog(ddg ? "added DuckDuckGo" : "could not add DuckDuckGo");
      }
      if (!ddg) return;
      const done = "icewolf.search.duckduckgo.default";
      if (Svc.prefs.getBoolPref(done, false) && search.defaultEngine) return;
      const reason = (Ci.nsISearchService && Ci.nsISearchService.CHANGE_REASON_USER) || 0;
      try { await search.setDefault(ddg, reason); } catch (e) { try { search.defaultEngine = ddg; } catch (e2) { slog("setDefault: " + e2); } }
      try { await search.setDefaultPrivate(ddg, reason); } catch (e) { try { search.defaultPrivateEngine = ddg; } catch (e2) { } }
      Svc.prefs.setBoolPref(done, true);
      slog("default engine: " + (search.defaultEngine && search.defaultEngine.name));
    }
    // ---- Only ONE "delete browsing data" button on the toolbar.
    // "panic-button" is the engine's built-in "Forget" widget; Icewolf's userChrome.css gives it the
    // colored flame icon. Earlier Icewolf versions placed it next to the other (white) delete-data
    // button, so it is removed from the toolbar once. If you add it again yourself (Customize
    // toolbar), it stays. The toolbar's widget ids are logged 5 s after start (icewolf-search-log.txt),
    // which shows the id of the remaining white button.
    function removeExtraFlame(win, final) {
      try {
        let CUI = null;
        for (const url of ["resource:///modules/CustomizableUI.sys.mjs",
                           "moz-src:///browser/components/customizableui/CustomizableUI.sys.mjs"]) {
          try { CUI = ChromeUtils.importESModule(url).CustomizableUI; if (CUI) break; } catch (e) { }
        }
        if (!CUI) { slog("toolbar check: CustomizableUI not found"); return; }
        const done = "icewolf.toolbar.extraFlameRemoved.1";
        if (!Svc.prefs.getBoolPref(done, false)) {
          if (CUI.getPlacementOfWidget("panic-button")) {
            CUI.removeWidgetFromArea("panic-button");
            slog("toolbar: removed Icewolf's extra flame button (the browser's own one stays)");
          }
          Svc.prefs.setBoolPref(done, true);
        }
        if (final) {
          try { slog("toolbar: " + CUI.getWidgetIdsInArea(CUI.AREA_NAVBAR).join(", ")); } catch (e) { }
        }
      } catch (e) { slog("toolbar check: " + e); }
    }

    // ---- Tell the user when a security update is waiting or updates keep failing.
    // The updater writes update-status.json next to the engine folder (only administrators can change it in
    // the installed version). Its contents are treated as data: the version must look like a version.
    let laterUntil = 0;
    async function checkUpdateStatus() {
      const win = Svc.wm.getMostRecentWindow("navigator:browser");
      if (!win || !win.gNotificationBox) return;
      const file = Svc.dirsvc.get("GreD", Ci.nsIFile).parent; file.append("update-status.json");
      const box = win.gNotificationBox, id = "icewolf-update";
      let st = null;
      if (file.exists()) st = await win.IOUtils.readJSON(file.path);
      const days = (t) => { const ms = Date.parse(t || ""); return isNaN(ms) ? 0 : (Date.now() - ms) / 86400000; };
      let label = "", urgent = false, ready = false;
      if (st && /^[0-9.]{1,20}-[0-9]{1,3}$/.test(st.ready || "")) {
        ready = true;
        urgent = days(st.readySince) >= 2;
        label = (urgent ? "Icewolf has been missing security fixes for " + Math.floor(days(st.readySince)) + " days. " : "") +
                "Update " + st.ready + " is ready. It installs by itself within seconds after you close Icewolf.";
      } else if (st && days(st.failingSince) >= 3) {
        urgent = true;
        label = "Icewolf could not update itself for " + Math.floor(days(st.failingSince)) + " days. Please install the newest version from its download page.";
      }
      const shown = box.getNotificationWithValue(id);
      if (!label) { if (shown) box.removeNotification(shown); return; }
      if (shown || Date.now() < laterUntil) return;
      const buttons = [{ label: "Later", accessKey: "L", callback: () => { laterUntil = Date.now() + 86400000; } }];
      if (ready) buttons.unshift({ label: "Close Icewolf now", accessKey: "C",
        callback: () => { Svc.startup.quit(Ci.nsIAppStartup.eAttemptQuit); } });
      await box.appendNotification(id, { label, priority: urgent ? box.PRIORITY_WARNING_HIGH : box.PRIORITY_INFO_HIGH }, buttons);
      slog("update notice shown: " + label);
    }
    // ---- Settings > About Icewolf: update status + "Check for updates", and the switches most people need.
    // Replaces the engine's "Updates are managed by your operating system". Everything is built from fixed
    // texts with DOM methods; the status file is only ever shown as text.
    const appDir = () => Svc.dirsvc.get("GreD", Ci.nsIFile).parent;
    const inApp = (name) => { const f = appDir(); f.append(name); return f; };
    const isInstalled = () => inApp("Icewolf-Updater.exe").exists();        // otherwise: portable
    const okVersion = (v) => /^[0-9.]{1,20}-[0-9]{1,3}$/.test(v || "");
    function runHidden(path, args) {
      const f = Cc["@mozilla.org/file/local;1"].createInstance(Ci.nsIFile); f.initWithPath(path);
      const pr = Cc["@mozilla.org/process/util;1"].createInstance(Ci.nsIProcess);
      pr.init(f); pr.startHidden = true;
      return new Promise((done) => pr.runwAsync(args, args.length, { observe(sub, topic) {
        done(topic === "process-finished" ? 0 : (pr.exitValue || -1)); } }));   // "failed" = any exit code but 0
    }
    const winDir = () => Svc.dirsvc.get("WinD", Ci.nsIFile).path;
    const getB = (n, d) => Svc.prefs.getBoolPref(n, d), setB = (n, v) => Svc.prefs.setBoolPref(n, v);
    const SWITCHES = [
      { id: "logins", label: "Stay signed in to websites",
        text: "Off: Icewolf signs you out everywhere when you close it. On: more convenient, but websites can recognise you again.",
        get: () => !getB("privacy.sanitize.sanitizeOnShutdown", true),
        set: (on) => setB("privacy.sanitize.sanitizeOnShutdown", !on) },
      { id: "video", label: "Play protected video (Netflix, Spotify and others)",
        text: "Downloads Google's Widevine component. It can take a few minutes and a restart until videos play.",
        get: () => getB("media.eme.enabled", false) && getB("media.gmp-widevinecdm.enabled", false),
        set: (on) => { for (const n of ["media.gmp-manager.updateEnabled", "media.gmp-widevinecdm.visible",
                                        "media.gmp-widevinecdm.enabled", "media.eme.enabled"]) setB(n, on);
                       if (on) { try { Svc.prefs.clearUserPref("media.gmp-manager.lastCheck"); } catch (e) { }
                                 fetchVideoComponent().catch((e) => slog("protected video: " + e)); } } },
      { id: "notify", label: "Let websites ask to send notifications",
        text: "Off: all requests are refused. On: each website has to ask you first. Notifications only arrive while the website is open.",
        get: () => Svc.prefs.getIntPref("permissions.default.desktop-notification", 2) === 0,
        set: (on) => Svc.prefs.setIntPref("permissions.default.desktop-notification", on ? 0 : 2) },
      { id: "dns", label: "Strict phishing and malware protection",
        text: "Icewolf always asks Quad9, which blocks known dangerous websites. If Quad9 can't be reached, your normal internet provider is asked instead. On: never do that. Some hotel or train Wi-Fi may then not work.",
        get: () => Svc.prefs.getIntPref("network.trr.mode", 0) === 3,
        set: (on) => Svc.prefs.setIntPref("network.trr.mode", on ? 3 : 2) }
    ];
    async function fetchVideoComponent() {
      const { GMPInstallManager } = ChromeUtils.importESModule("resource://gre/modules/GMPInstallManager.sys.mjs");
      const m = new GMPInstallManager();
      try { const r = await m.simpleCheckAndInstall(); slog("protected video: " + (r && r.status)); } finally { m.uninit(); }
    }

    async function readStatus(win) {
      const f = inApp("update-status.json");
      if (!f.exists()) return {};
      try { return (await win.IOUtils.readJSON(f.path)) || {}; } catch (e) { return {}; }   // just being rewritten
    }
    function statusText(st) {
      if (okVersion(st.preparing)) return "Downloading and checking update " + st.preparing + "...";
      if (okVersion(st.ready)) return "Update " + st.ready + " is ready. It installs within seconds after you close Icewolf.";
      if (st.error) return "The last update check failed: " + String(st.error).slice(0, 200);
      const t = Date.parse(st.lastCheck || "");
      if (!isNaN(t)) return "Icewolf is up to date. Last checked: " + new Date(t).toLocaleString() + ".";
      return isInstalled() ? "Icewolf updates itself automatically." : "Icewolf Portable looks for updates after you close it.";
    }

    function buildPanel(doc) {
      const win = doc.defaultView;
      const el = (tag, props, ...kids) => {
        const e = doc.createElementNS("http://www.w3.org/1999/xhtml", tag);
        for (const [k, v] of Object.entries(props || {})) { if (k === "style") e.style.cssText = v; else if (k === "text") e.textContent = v; else e.setAttribute(k, v); }
        e.append(...kids); return e;
      };
      const row = "display:flex;align-items:center;justify-content:space-between;gap:16px;padding:12px 16px;border-top:1px solid rgba(95,180,255,0.2);";
      const button = (id, label, onClick) => { const b = el("button", { id, text: label, style: "flex:none;margin:0;" }); b.addEventListener("click", onClick); return b; };
      const small = "font-size:0.87em;opacity:0.8;margin-top:3px;";
      const panel = el("section", { id: "icewolf-panel", "aria-label": "Icewolf",
        style: "border:1px solid rgba(95,180,255,0.35);border-radius:8px;margin:0 0 24px;overflow:hidden;" });

      // --- updates
      const status = el("div", { id: "icewolf-update-text", role: "status", style: small });
      let watching = false;
      const show = async () => { const st = await readStatus(win); if (status.isConnected || !watching) status.textContent = statusText(st); return st; };
      const check = button("icewolf-check", "Check for updates", async () => {
        if (watching) return;
        watching = true; check.disabled = true; status.textContent = "Checking for updates...";
        try {
          if (!isInstalled()) {
            const f = inApp("last-update-check.txt");
            await win.IOUtils.remove(f.path, { ignoreAbsent: true });
            status.textContent = "Icewolf Portable will look for updates as soon as you close it.";
            return;
          }
          const before = (await readStatus(win)).lastTry || "";
          const code = await runHidden(winDir() + "\\System32\\schtasks.exe", ["/Run", "/TN", "Icewolf Updater"]);
          slog("check for updates: schtasks returned " + code);
          if (code !== 0) { status.textContent = "The updater could not be started. Reinstalling Icewolf fixes this."; return; }
          const started = Date.now();
          while (doc.defaultView && Date.now() - started < 600000) {
            await new Promise((r) => win.setTimeout(r, 1000));
            const st = await readStatus(win);
            if (okVersion(st.ready)) { await show(); return; }                    // may already be waiting
            if (okVersion(st.preparing)) { status.textContent = statusText(st); continue; }
            if ((st.lastTry || "") !== before) { await show(); return; }
            if (Date.now() - started > 45000) status.textContent = "Still trying to reach the update server...";
          }
        } catch (e) { slog("check for updates: " + e); status.textContent = "The check did not work: " + e; }
        finally { watching = false; check.disabled = false; }
      });
      panel.append(el("div", { style: row + "border-top:none;" },
        el("div", { style: "margin:0;" }, el("strong", { text: "Updates" }), status), check));
      show();

      // --- switches
      for (const sw of SWITCHES) {
        const id = "icewolf-" + sw.id;
        const box = el("input", { type: "checkbox", id, "aria-describedby": id + "-text", style: "flex:none;margin:0;" });
        box.checked = sw.get();
        box.addEventListener("change", () => { try { sw.set(box.checked); } catch (e) { slog(sw.id + ": " + e); } box.checked = sw.get(); });
        panel.append(el("div", { style: row },
          el("div", { style: "margin:0;" }, el("label", { for: id, text: sw.label }), el("div", { id: id + "-text", text: sw.text, style: small })), box));
      }

      // --- default browser (Windows only lets the user choose it, in its own settings) + password manager
      if (isInstalled())
        panel.append(el("div", { style: row },
          el("div", { style: "margin:0;" }, el("strong", { text: "Default browser" }), el("div", { text: "Opens Windows Settings. Choose \"Set default\" there.", style: small })),
          button("icewolf-default", "Make default...", () => {
            runHidden(winDir() + "\\explorer.exe", ["ms-settings:defaultapps?registeredAppMachine=Icewolf"]); })));
      panel.append(el("div", { style: row },
        el("div", { style: "margin:0;" }, el("strong", { text: "Passwords" }), el("div", { text: "Icewolf doesn't save passwords itself. A separate password manager such as Bitwarden is safer.", style: small })),
        button("icewolf-bitwarden", "Get Bitwarden", () => {
          Svc.wm.getMostRecentWindow("navigator:browser").openTrustedLinkIn("https://addons.mozilla.org/firefox/addon/bitwarden-password-manager/", "tab"); })));
      return panel;
    }

    function insertPanel(doc) {
      let tries = 0;
      const attempt = () => {
        const win = doc.defaultView;
        if (!win || doc.getElementById("icewolf-panel")) return;
        const old = doc.getElementById("updatesManagedByOS") || doc.getElementById("updatesDisabled");
        const group = old && (old.closest("setting-group") || old.closest("[data-category]"));
        if (!group || !group.parentNode) { if (++tries < 60) win.setTimeout(attempt, 250); else slog("settings panel: place not found"); return; }
        const panel = buildPanel(doc);
        if (group.dataset.category) panel.dataset.category = group.dataset.category;     // shown/hidden with its page
        panel.hidden = group.hidden;
        group.parentNode.insertBefore(panel, group);
        group.style.setProperty("display", "none", "important");
      };
      attempt();
    }
    let settingsWatcher = null;
    function watchSettingsPage() {
      settingsWatcher = { observe(doc) {
        try {
          if (!doc || !/^about:(preferences|settings)\b/.test(doc.documentURI || "")) return;
          doc.addEventListener("DOMContentLoaded", () => { try { insertPanel(doc); } catch (e) { slog("settings panel: " + e); } }, { once: true });
        } catch (e) { slog("settings panel: " + e); }
      } };
      Svc.obs.addObserver(settingsWatcher, "document-element-inserted");
    }
    // Once per profile: open that page, so the switches are found without searching.
    function firstStart(win) {
      const done = "icewolf.setup.shown.1";
      if (getB(done, false)) return;
      setB(done, true);
      win.openTrustedLinkIn("about:preferences#about", "tab");
    }

    let updateTimer = null;      // kept here so it is not garbage-collected
    function watchUpdates() {
      const run = () => checkUpdateStatus().catch((e) => slog("update notice: " + e));
      updateTimer = Cc["@mozilla.org/timer;1"].createInstance(Ci.nsITimer);
      updateTimer.initWithCallback({ notify: run }, 60000, Ci.nsITimer.TYPE_REPEATING_SLACK);
    }

    Svc.obs.addObserver({
      observe(subject, topic) {
        Svc.obs.removeObserver(this, topic);
        removeExtraFlame(subject, false);
        try { watchUpdates(); } catch (e) { slog("update notice: " + e); }
        try { watchSettingsPage(); firstStart(subject); } catch (e) { slog("settings panel: " + e); }
        // log the toolbar once everything (incl. extension buttons) is in place
        try {
          ChromeUtils.importESModule("resource://gre/modules/Timer.sys.mjs")
            .setTimeout(() => removeExtraFlame(subject, true), 5000);
        } catch (e) { }
        ensureDuckDuckGo(subject).catch((e) => slog("ERROR " + (e && e.stack ? e.message + "\n" + e.stack : e)));
      }
    }, "browser-delayed-startup-finished");
  })();
} catch (e) { }
/* ICEWOLF-CORE-END */
