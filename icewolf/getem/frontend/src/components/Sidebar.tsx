import { DownloadIcon, FolderIcon, SearchIcon, SettingsIcon } from "lucide-react";
import type { ReactNode } from "react";
import * as bridge from "@/lib/bridge";
import { progressText } from "@/lib/format";
import { useQueue } from "@/lib/queries";
import { cn } from "@/lib/utils";
import type { View } from "./SearchField";
import { Thumb } from "./Thumb";

const item = "flex w-full items-center gap-2.5 rounded-md px-2.5 py-1.75 text-left text-mute";
const icon = { className: "size-[18px] shrink-0", strokeWidth: 1.8, "aria-hidden": true } as const;

export function Sidebar({ view, onNavigate }: { view: View; onNavigate: (view: View) => void }) {
  const { items } = useQueue();
  const active = items.filter((i) => i.status === "wait" || i.status === "run").length;
  const running = items.find((i) => i.status === "run");
  return (
    <nav
      aria-label="Sections"
      className="hidden w-[232px] flex-none flex-col border-r bg-side px-2.5 py-3.5 desk:flex"
    >
      <div className="flex items-center gap-2.5 px-2 pt-1 pb-[18px] font-display font-semibold text-brand leading-none tracking-[-0.01em]">
        <img src="./getem-logo.svg" alt="" className="size-[26px]" />
        Getem
      </div>
      <div className="flex flex-col gap-0.5">
        <NavButton current={view === "search" || view === "show"} onClick={() => onNavigate("search")}>
          <SearchIcon {...icon} />
          Discover
        </NavButton>
        <NavButton current={view === "downloads"} onClick={() => onNavigate("downloads")}>
          <DownloadIcon {...icon} />
          Downloads
          {active > 0 && (
            <span className="ml-auto text-faint text-sm tabular-nums">
              {active}
              <span className="sr-only"> active</span>
            </span>
          )}
        </NavButton>
        <NavButton onClick={() => void bridge.openFolder()}>
          <FolderIcon {...icon} />
          Open folder
        </NavButton>
      </div>
      <div className="mt-auto" />
      {running && (
        <section aria-label="Downloading now" className="flex flex-col gap-2 rounded-lg border bg-s1 p-3">
          <div className="flex items-center gap-2.5">
            <Thumb src={running.img} page={running.page} className="aspect-video w-14 flex-none rounded-sm" />
            <div className="min-w-0">
              <b className="block truncate font-semibold text-desc">{running.title}</b>
              <small className="block text-mute text-sm tabular-nums">{progressText(running)}</small>
            </div>
          </div>
          <div
            role="progressbar"
            aria-label={`Progress ${running.title}`}
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={running.pct ?? undefined}
            className="h-[3px] overflow-hidden rounded-[3px] bg-s3"
          >
            <i
              className="block h-full rounded-[3px] bg-accent transition-[width] duration-500"
              style={{ width: `${running.pct ?? 0}%` }}
            />
          </div>
        </section>
      )}
      <div className="mt-2.5 flex flex-col">
        <NavButton current={view === "settings"} onClick={() => onNavigate("settings")}>
          <SettingsIcon {...icon} />
          Settings
        </NavButton>
      </div>
    </nav>
  );
}

function NavButton({
  current,
  onClick,
  children,
}: {
  current?: boolean;
  onClick: () => void;
  children: ReactNode;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-current={current ? "page" : undefined}
      className={cn(
        item,
        "cursor-pointer transition-colors hover:bg-s1 hover:text-ink",
        current && "bg-s2 text-ink hover:bg-s2",
      )}
    >
      {children}
    </button>
  );
}
