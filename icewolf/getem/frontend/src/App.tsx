import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useState } from "react";
import { LinkPalette } from "@/components/LinkPalette";
import { SearchField, type View } from "@/components/SearchField";
import { Sidebar } from "@/components/Sidebar";
import type { LinkResult, Show, ShowData } from "@/lib/bridge";
import * as bridge from "@/lib/bridge";
import { siteOf } from "@/lib/format";
import { LINK_PROVIDER, useQueue, useSettings } from "@/lib/queries";
import { DownloadsView } from "@/views/DownloadsView";
import { SearchView } from "@/views/SearchView";
import { SettingsView } from "@/views/SettingsView";
import { ShowView } from "@/views/ShowView";

export function App() {
  const client = useQueryClient();
  const settings = useSettings();
  const [query, setQuery] = useState("");
  const [view, setView] = useState<View>("search");
  const [show, setShow] = useState<{ show: Show; season: number } | null>(null);
  const [palette, setPalette] = useState<string | null>(null);
  const [main, setMain] = useState<HTMLElement | null>(null);
  useHaveRefresh();

  useEffect(() => {
    void bridge.loadYtdlp();
  }, []);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      // Esc führt von der Serie zurück zu den Treffern, solange kein Fenster oder Menü offen ist.
      if (
        event.key === "Escape" &&
        !document.querySelector("[role=dialog], [role=alertdialog], [data-radix-popper-content-wrapper]")
      )
        setView((current) => (current === "show" ? "search" : current));
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  // A new key opens the window afresh with the new text, even when it is already open.
  const [paletteKey, setPaletteKey] = useState(0);
  const openPalette = useCallback((text: string) => {
    setPalette(text);
    setPaletteKey((key) => key + 1);
  }, []);
  const navigate = (target: View) => setView(target);

  // Icewolf: the browser's Getem button sends the current page; it is checked like a pasted link.
  useEffect(() => bridge.subscribeBrowserLinks(openPalette), [openPalette]);

  /** A pasted link opens the same Getem page as a search result: a series with its seasons, a film on its own. */
  const openLink = (result: LinkResult, url: string) => {
    const page =
      result.kind === "collection"
        ? {
            ...result.collection,
            data: { title: result.collection.title, seasons: result.collection.seasons },
          }
        : {
            ...result,
            open: 0,
            data: {
              title: result.title,
              seasons: [],
              film: { url: result.url, id: result.id, title: result.title, dur: result.dur, img: result.img },
            },
          };
    client.setQueryData<ShowData>(["show", LINK_PROVIDER, url], page.data);
    setShow({
      show: {
        id: url,
        provider: LINK_PROVIDER,
        title: page.title,
        wide: page.img,
        desc: page.desc,
        year: page.year,
        detail: siteOf(url),
      },
      season: page.open,
    });
    setView("show");
    setPalette(null);
  };

  return (
    <div className="flex h-full bg-bg">
      <Sidebar view={view} onNavigate={navigate} />
      <main ref={setMain} className="relative flex min-w-0 flex-1 flex-col">
        <SearchField
          query={query}
          view={view}
          onOpen={openPalette}
          onNavigate={navigate}
          onClear={() => {
            setQuery("");
            setView("search");
          }}
        />
        <div className="relative min-h-0 flex-1">
          {/* Die Treffer bleiben eingehängt, damit Bildlaufposition und Bilder beim Zurückgehen erhalten sind. */}
          <div className="absolute inset-0 overflow-auto" hidden={view !== "search"}>
            <SearchView
              query={query}
              providers={settings.data?.providers ?? []}
              onOpen={(picked) => {
                setShow({ show: picked, season: 0 });
                setView("show");
              }}
            />
          </div>
          {view === "show" && show && (
            <ShowView
              key={`${show.show.provider}|${show.show.id}`}
              show={show.show}
              initialSeason={show.season}
              onBack={() => setView("search")}
            />
          )}
          {view === "downloads" && (
            <div className="absolute inset-0 overflow-auto">
              <DownloadsView />
            </div>
          )}
          {view === "settings" && (
            <div className="absolute inset-0 overflow-auto">
              <SettingsView />
            </div>
          )}
        </div>
        {palette !== null && (
          <LinkPalette
            key={paletteKey}
            initial={palette}
            container={main}
            onOpenChange={(open) => !open && setPalette(null)}
            onSearch={(text) => {
              setQuery(text);
              setView("search");
            }}
            onChoose={openLink}
            onQueued={() => setView("downloads")}
          />
        )}
      </main>
    </div>
  );
}

/** Finished downloads change what counts as "Vorhanden"; reload that list when one completes. */
function useHaveRefresh() {
  const client = useQueryClient();
  const { items } = useQueue();
  const done = items.filter((item) => item.status === "done").length;
  useEffect(() => {
    if (done > 0) void client.invalidateQueries({ queryKey: ["have"] });
  }, [client, done]);
}
