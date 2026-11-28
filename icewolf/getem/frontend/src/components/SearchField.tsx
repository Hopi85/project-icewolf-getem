import { DownloadIcon, SearchIcon, SettingsIcon, XIcon } from "lucide-react";
import { useEffect } from "react";
import { cn } from "@/lib/utils";
import { UsToggle } from "./UsToggle";
import { Kbd } from "./ui/kbd";

export type View = "search" | "show" | "downloads" | "settings";

type Props = {
  query: string;
  view: View;
  onOpen: (text: string) => void;
  onNavigate: (view: View) => void;
  onClear: () => void;
};

/** The field at the top opens the search/link window. Ctrl+K opens it from anywhere, so does pasting a link. */
export function SearchField({ query, view, onOpen, onNavigate, onClear }: Props) {
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        onOpen(query);
      }
    };
    const onPaste = (event: ClipboardEvent) => {
      const target = event.target as HTMLElement | null;
      if (target?.closest("input, textarea, [contenteditable=true], [role=dialog]")) return;
      const text = event.clipboardData?.getData("text").trim() ?? "";
      if (/^https?:\/\//i.test(text)) {
        event.preventDefault();
        onOpen(text.split(/\s+/).join(" "));
      }
    };
    window.addEventListener("keydown", onKey);
    window.addEventListener("paste", onPaste);
    return () => {
      window.removeEventListener("keydown", onKey);
      window.removeEventListener("paste", onPaste);
    };
  }, [onOpen, query]);

  return (
    <div className="flex flex-none items-center gap-2 px-7 py-3.5 desk:gap-3">
      {/* Das „x“ liegt neben dem Feldknopf (ein Knopf darf keinen Knopf enthalten), optisch im Feld. */}
      <div className="relative flex min-w-0 max-w-[640px] flex-1">
        <button
          type="button"
          onClick={() => onOpen(query)}
          className={cn(
            "flex h-10 min-w-0 flex-1 cursor-text items-center gap-2.5 rounded-lg border bg-s1 px-3 text-left text-mute transition-colors hover:border-line-2",
            query && "pr-11",
          )}
        >
          <SearchIcon className="size-4 shrink-0" strokeWidth={2} aria-hidden />
          <span className={cn("min-w-0 flex-1 truncate", query && "text-ink")}>
            {query || (
              <>
                <span className="desk:hidden">Search</span>
                <span className="hidden desk:inline">Search a title or paste a link</span>
              </>
            )}
          </span>
          {/* Auf schmalen Geräten gibt es meist keine Tastatur; der Platz gehört dem Feld. */}
          <Kbd className="hidden desk:inline">Ctrl K</Kbd>
        </button>
        {query && (
          <button
            type="button"
            aria-label="Clear search"
            onClick={onClear}
            className="absolute top-1 right-1 grid size-8 cursor-pointer place-items-center rounded-md text-mute hover:bg-s2 hover:text-ink"
          >
            <XIcon className="size-4" strokeWidth={2} aria-hidden />
          </button>
        )}
      </div>
      <UsToggle />
      {/* Schmal fehlt die Seitenleiste; die Bereiche bleiben über diese Knöpfe erreichbar. */}
      <nav aria-label="Sections" className="flex gap-1 desk:hidden">
        {(
          [
            ["search", "Discover", SearchIcon],
            ["downloads", "Downloads", DownloadIcon],
            ["settings", "Settings", SettingsIcon],
          ] as const
        ).map(([target, label, Icon]) => {
          const current = view === target || (target === "search" && view === "show");
          return (
            <button
              key={target}
              type="button"
              aria-label={label}
              aria-current={current ? "page" : undefined}
              onClick={() => onNavigate(target)}
              className={cn(
                "grid size-10 cursor-pointer place-items-center rounded-md text-mute hover:bg-s1 hover:text-ink",
                current && "bg-s2 text-ink hover:bg-s2",
              )}
            >
              <Icon className="size-[18px]" strokeWidth={1.8} aria-hidden />
            </button>
          );
        })}
      </nav>
    </div>
  );
}
