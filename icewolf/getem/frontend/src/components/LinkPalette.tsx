import { type UseQueryResult, useMutation, useQueryClient } from "@tanstack/react-query";
import {
  CircleAlertIcon,
  ClapperboardIcon,
  LinkIcon,
  LoaderCircleIcon,
  SearchIcon,
  TvIcon,
  XIcon,
} from "lucide-react";
import { Dialog as DialogPrimitive } from "radix-ui";
import { type ClipboardEvent, type KeyboardEvent, useEffect, useState } from "react";
import type { LinkResult, QueueEntry } from "@/lib/bridge";
import * as bridge from "@/lib/bridge";
import { count, episodeName, linkKind, linkSummary, recentDetail, siteOf, splitLinks } from "@/lib/format";
import { useHave, useLinks, useRecent } from "@/lib/queries";
import { cn } from "@/lib/utils";
import { Thumb } from "./Thumb";
import { Button } from "./ui/button";
import { Kbd } from "./ui/kbd";

type Props = {
  initial: string;
  container: HTMLElement | null;
  onOpenChange: (open: boolean) => void;
  onSearch: (query: string) => void;
  /** Opens the Getem page of a recognised link (series or film). */
  onChoose: (result: LinkResult, url: string) => void;
  onQueued: () => void;
};

/** One field for both: a title searches every provider, links are recognised right away. */
export function LinkPalette({ initial, container, onOpenChange, onSearch, onChoose, onQueued }: Props) {
  const client = useQueryClient();
  const [text, setText] = useState(initial);
  const typed = splitLinks(text);
  // Erst nach einer kurzen Tipppause prüfen; ein Einfügen ist sofort vollständig.
  const links = splitLinks(useDebounced(text, 250));
  const checks = useLinks(links);
  const recognised = checks.filter((check) => check.isSuccess).length;
  useEffect(() => {
    if (recognised) void client.invalidateQueries({ queryKey: ["recent"] });
  }, [client, recognised]);
  const have = useHave();
  const isHave = (id?: string | null) => id != null && Boolean(have.data?.has(String(id)));

  const ready = checks.flatMap((check, index) =>
    check.data ? [{ url: links[index] as string, result: check.data }] : [],
  );
  const settled = links.length > 0 && checks.every((check) => !check.isPending);
  const entries: QueueEntry[] = ready.flatMap(({ url, result }) =>
    result.kind === "video"
      ? [{ url: result.url, title: result.title, show: "", img: result.img, page: null }]
      : result.collection.seasons.flatMap((season) =>
          season.episodes
            .filter((episode) => !isHave(episode.id))
            .map((episode) => ({
              url: episode.url,
              title: episodeName(episode),
              show: result.collection.title || siteOf(url),
              img: episode.img ?? result.collection.img,
              page: episode.page ?? null,
            })),
        ),
  );
  const queue = useMutation({
    mutationFn: () => bridge.enqueue(entries),
    onSuccess: () => {
      onOpenChange(false);
      onQueued();
    },
  });
  const loadAll = () => settled && entries.length > 0 && !queue.isPending && queue.mutate();
  const single = links.length === 1 ? ready[0] : undefined;

  const onKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key !== "Enter") return;
    event.preventDefault();
    if (!typed.length) {
      const query = text.trim();
      if (query) {
        onSearch(query);
        onOpenChange(false);
      }
    } else if (event.ctrlKey || event.metaKey || !single) loadAll();
    else onChoose(single.result, single.url);
  };
  // Ein Eingabefeld verschluckt Zeilenumbrüche; eingefügte Links bleiben so getrennt.
  const onPaste = (event: ClipboardEvent<HTMLInputElement>) => {
    const pasted = event.clipboardData.getData("text");
    if (!/\s/.test(pasted.trim())) return;
    event.preventDefault();
    const field = event.currentTarget;
    const start = field.selectionStart ?? text.length;
    const end = field.selectionEnd ?? text.length;
    setText(`${text.slice(0, start)}${pasted.trim().split(/\s+/).join(" ")}${text.slice(end)}`);
  };

  return (
    <DialogPrimitive.Root open onOpenChange={onOpenChange}>
      <DialogPrimitive.Portal container={container}>
        <DialogPrimitive.Overlay className="absolute inset-0 z-40 bg-scrim" />
        <DialogPrimitive.Content
          aria-describedby={undefined}
          className="absolute top-[72px] left-1/2 z-40 flex max-h-[calc(100%-96px)] w-[min(680px,calc(100%-24px))] -translate-x-1/2 flex-col overflow-hidden rounded-xl border border-line-2 bg-s1 shadow-float"
        >
          <DialogPrimitive.Title className="sr-only">Search or paste a link</DialogPrimitive.Title>
          <div className="flex flex-none items-center gap-2.5 px-[18px] py-3.5 text-faint">
            {typed.length ? (
              <LinkIcon className="size-[18px] shrink-0" strokeWidth={2} aria-hidden />
            ) : (
              <SearchIcon className="size-[18px] shrink-0" strokeWidth={2} aria-hidden />
            )}
            <input
              value={text}
              onChange={(event) => setText(event.target.value)}
              onKeyDown={onKeyDown}
              onPaste={onPaste}
              onFocus={(event) => event.currentTarget.select()}
              aria-label="Search a title or paste a link"
              placeholder="Search a title or paste a link"
              autoComplete="off"
              spellCheck={false}
              className="min-w-0 flex-1 bg-transparent text-ink outline-none placeholder:text-mute"
            />
          </div>
          <div className="min-h-0 overflow-auto">
            {links.length === 1 && checks[0] && (
              <Found
                url={links[0] as string}
                check={checks[0]}
                isHave={isHave}
                busy={queue.isPending}
                onLoad={loadAll}
                onChoose={onChoose}
              />
            )}
            {links.length > 1 && (
              <FoundList
                links={links}
                checks={checks}
                loadable={entries.length}
                settled={settled}
                busy={queue.isPending}
                onLoad={loadAll}
                onChoose={onChoose}
              />
            )}
            {queue.isError && (
              <p className="mx-[18px] mb-2 text-sm text-warn">
                Could not be added to the downloads. Please try again.
              </p>
            )}
            {!typed.length && text.trim() && (
              <div className="px-2.5 pt-1">
                <button
                  type="button"
                  onClick={() => {
                    onSearch(text.trim());
                    onOpenChange(false);
                  }}
                  className="flex w-full cursor-pointer items-center gap-2.5 rounded-lg bg-s2 px-3 py-2.5 text-left hover:bg-s3"
                >
                  <SearchIcon className="size-4 shrink-0 text-mute" strokeWidth={2} aria-hidden />
                  <span className="min-w-0 flex-1 truncate">Search all providers for “{text.trim()}”</span>
                  <Kbd>Enter</Kbd>
                </button>
              </div>
            )}
            <Recent onPick={setText} isHave={isHave} />
          </div>
        </DialogPrimitive.Content>
      </DialogPrimitive.Portal>
    </DialogPrimitive.Root>
  );
}

type FoundProps = {
  url: string;
  check: UseQueryResult<LinkResult>;
  isHave: (id?: string | null) => boolean;
  busy: boolean;
  onLoad: () => void;
  onChoose: Props["onChoose"];
};

/** The recognised content: the most important part of the window, with poster and both actions. */
function Found({ url, check, isHave, busy, onLoad, onChoose }: FoundProps) {
  const result = check.data;
  const box = "m-2.5 flex gap-[18px] rounded-lg bg-s2 p-[18px]";
  const poster = "aspect-[2/3] w-[92px] flex-none rounded-md bg-s3";
  if (check.isPending)
    return (
      <div className={box} role="status">
        <div className={cn(poster, "motion-safe:animate-pulse")} />
        <div className="min-w-0">
          <h2 className="font-display font-semibold text-xl [overflow-wrap:anywhere]">{siteOf(url)}</h2>
          <p className="mt-1 flex items-center gap-2 text-mute">
            <LoaderCircleIcon className="size-4 motion-safe:animate-spin" aria-hidden />
            Checking the link …
          </p>
          <p className="mt-1 text-faint text-sm">Unknown sites can take up to a minute.</p>
        </div>
      </div>
    );
  if (check.isError || !result)
    return (
      <div className={box}>
        <div className={cn(poster, "grid place-items-center")}>
          <CircleAlertIcon className="size-6 text-warn" strokeWidth={1.8} aria-hidden />
        </div>
        <div className="min-w-0">
          <h2 className="font-display font-semibold text-xl">This link cannot be loaded</h2>
          <p className="mt-1 text-mute">{check.error?.message}</p>
          <p className="mt-1 truncate text-faint text-sm">{url}</p>
          <Button className="mt-4" onClick={() => void check.refetch()} disabled={check.isFetching}>
            Check again
          </Button>
        </div>
      </div>
    );
  const collection = result.kind === "collection" ? result.collection : null;
  const title = collection ? collection.title : result.kind === "video" ? result.title : "";
  const image = collection ? collection.img : result.kind === "video" ? result.img : null;
  const open = collection
    ? collection.seasons.flatMap((season) => season.episodes).filter((episode) => !isHave(episode.id)).length
    : 0;
  const present = result.kind === "video" && isHave(result.id);
  return (
    <div className={box}>
      <Thumb src={image} className={poster} />
      <div className="min-w-0">
        <h2 className="font-display font-semibold text-xl [overflow-wrap:anywhere]">{title}</h2>
        <p className="mt-1 text-mute">
          {linkSummary(result, url)}
          {present && <span className="text-ok">, already downloaded</span>}
        </p>
        <div className="mt-4 flex flex-wrap gap-2">
          {result.kind === "collection" ? (
            <>
              <Button variant="primary" onClick={() => onChoose(result, url)}>
                Choose episodes <Kbd onLight>Enter</Kbd>
              </Button>
              <Button onClick={onLoad} disabled={busy || open === 0}>
                {busy && <LoaderCircleIcon className="size-4 motion-safe:animate-spin" aria-hidden />}
                {open === 0 ? "All episodes downloaded" : `Download all ${open}`} <Kbd>Ctrl Enter</Kbd>
              </Button>
            </>
          ) : (
            <>
              {/* Wie bei Serien: Enter öffnet die Getem-Seite, Strg+Enter lädt gleich. */}
              <Button variant="primary" onClick={() => onChoose(result, url)}>
                Open <Kbd onLight>Enter</Kbd>
              </Button>
              <Button onClick={onLoad} disabled={busy}>
                {busy && <LoaderCircleIcon className="size-4 motion-safe:animate-spin" aria-hidden />}
                {present ? "Download again" : `Download ${linkKind(result).toLowerCase()}`}{" "}
                <Kbd>Ctrl Enter</Kbd>
              </Button>
            </>
          )}
        </div>
      </div>
    </div>
  );
}

type FoundListProps = {
  links: string[];
  checks: UseQueryResult<LinkResult>[];
  loadable: number;
  settled: boolean;
  busy: boolean;
  onLoad: () => void;
  onChoose: Props["onChoose"];
};

/** Several links at once: one line per link with its own result or error, one action for all. */
function FoundList({ links, checks, loadable, settled, busy, onLoad, onChoose }: FoundListProps) {
  const ok = checks.filter((check) => check.isSuccess).length;
  const failed = checks.filter((check) => check.isError).length;
  return (
    <div className="m-2.5 rounded-lg bg-s2 p-[18px]">
      <h2 className="font-display font-semibold text-xl">
        {settled
          ? failed
            ? `${ok} of ${count(links.length, "link", "links")} can be downloaded`
            : `${count(links.length, "link", "links")} recognised`
          : `Checking ${count(links.length, "link", "links")} …`}
      </h2>
      <ul className="mt-3 flex flex-col gap-3">
        {links.map((url, index) => {
          const check = checks[index];
          const result = check?.data;
          return (
            <li key={url} className="flex items-center gap-3">
              {result ? (
                <Thumb
                  src={result.kind === "collection" ? result.collection.img : result.img}
                  className="aspect-[2/3] w-9 flex-none rounded-sm bg-s3"
                />
              ) : (
                <div
                  className={cn(
                    "grid aspect-[2/3] w-9 flex-none place-items-center rounded-sm bg-s3",
                    check?.isPending && "motion-safe:animate-pulse",
                  )}
                >
                  {check?.isError && (
                    <CircleAlertIcon className="size-4 text-warn" strokeWidth={1.8} aria-hidden />
                  )}
                </div>
              )}
              <div className="min-w-0 flex-1">
                <b className="block truncate font-semibold">
                  {result
                    ? result.kind === "collection"
                      ? result.collection.title
                      : result.title
                    : siteOf(url)}
                </b>
                <span className={cn("block text-sm", check?.isError ? "text-warn" : "text-mute")}>
                  {result ? linkSummary(result, url) : check?.isError ? check.error.message : "Checking …"}
                </span>
              </div>
              {result?.kind === "collection" && (
                <Button variant="ghost" onClick={() => onChoose(result, url)}>
                  Choose episodes
                </Button>
              )}
            </li>
          );
        })}
      </ul>
      <Button
        variant="primary"
        className="mt-4"
        onClick={onLoad}
        disabled={!settled || busy || loadable === 0}
      >
        {busy && <LoaderCircleIcon className="size-4 motion-safe:animate-spin" aria-hidden />}
        {loadable ? `Download ${count(loadable, "video", "videos")}` : "Nothing to download"}{" "}
        <Kbd onLight>Enter</Kbd>
      </Button>
    </div>
  );
}

function Recent({
  onPick,
  isHave,
}: {
  onPick: (url: string) => void;
  isHave: (id?: string | null) => boolean;
}) {
  const client = useQueryClient();
  const recent = useRecent();
  const saved = (list: bridge.RecentLink[]) => client.setQueryData(["recent"], list);
  const forget = useMutation({ mutationFn: bridge.forgetRecent, onSuccess: saved });
  const clear = useMutation({ mutationFn: bridge.clearRecent, onSuccess: saved });
  const items = recent.data ?? [];
  if (!items.length) return <div className="h-2.5" />;
  return (
    <section aria-labelledby="recent-title" className="px-2.5 pt-1.5 pb-2.5">
      <div className="flex items-center justify-between px-2 py-1.5 text-faint text-sm">
        <h3 id="recent-title" className="font-normal">
          Recently pasted
        </h3>
        <button
          type="button"
          onClick={() => clear.mutate()}
          className="cursor-pointer rounded-sm px-1 py-0.5 text-mute hover:text-ink hover:underline"
        >
          Clear all
        </button>
      </div>
      <ul>
        {items.map((item) => {
          const Icon = item.kind === "collection" ? TvIcon : ClapperboardIcon;
          return (
            <li
              key={item.url}
              className="group flex items-center rounded-[6px] hover:bg-s2 focus-within:bg-s2"
            >
              <button
                type="button"
                onClick={() => onPick(item.url)}
                className="flex min-w-0 flex-1 cursor-pointer items-center gap-2.5 rounded-[6px] px-2 py-1.5 text-left text-desc"
              >
                <Icon className="size-4 shrink-0 text-faint" strokeWidth={1.8} aria-hidden />
                <b className="truncate font-medium text-mute">{item.title}</b>
                <span className="max-w-[50%] flex-none truncate text-faint">
                  {recentDetail(item, isHave(item.id))}
                </span>
              </button>
              <button
                type="button"
                onClick={() => forget.mutate(item.url)}
                aria-label={`Remove ${item.title} from the list`}
                className="mr-1 grid size-[26px] flex-none cursor-pointer place-items-center rounded-[6px] text-faint opacity-0 hover:bg-s3 hover:text-ink focus-visible:opacity-100 group-hover:opacity-100"
              >
                <XIcon className="size-3.5" strokeWidth={2} aria-hidden />
              </button>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

function useDebounced<T>(value: T, delay: number) {
  const [current, setCurrent] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => setCurrent(value), delay);
    return () => clearTimeout(timer);
  }, [value, delay]);
  return current;
}
