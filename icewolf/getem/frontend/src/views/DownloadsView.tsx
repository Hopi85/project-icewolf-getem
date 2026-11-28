import { ChevronDownIcon, DownloadIcon, LoaderCircleIcon, XIcon } from "lucide-react";
import { Collapsible } from "radix-ui";
import { type ReactNode, useState } from "react";
import { Thumb } from "@/components/Thumb";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogTitle,
  AlertDialogTrigger,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import type { QueueItem, Ytdlp } from "@/lib/bridge";
import * as bridge from "@/lib/bridge";
import { count, folderLabel, formatHint, remaining } from "@/lib/format";
import { useQueue, useSettings, useYtdlp } from "@/lib/queries";
import { cn } from "@/lib/utils";

const isOpen = (item: QueueItem) => item.status === "wait" || item.status === "run";
const shortFormat = (item: QueueItem) =>
  item.format.startsWith("MP3") ? "MP3" : `${item.format}, ${item.quality.replace("Up to ", "up to ")}`;

export function DownloadsView() {
  const { items, log } = useQueue();
  const settings = useSettings();
  const active = items.filter(isOpen);
  // Laufender zuerst, dann wartende in ihrer Reihenfolge, Erledigtes zuletzt (neueste oben).
  const ordered = [
    ...active.filter((item) => item.status === "run"),
    ...active.filter((item) => item.status === "wait"),
    ...items.filter((item) => !isOpen(item)).reverse(),
  ];
  const finished = items.filter((item) => item.status === "done").length;
  const unfinished = items.length - active.length - finished;
  const title = active.length
    ? `${count(active.length, "download", "downloads")} in progress`
    : unfinished
      ? `${count(unfinished, "download", "downloads")} unfinished`
      : items.length
        ? "All done"
        : "No downloads yet";

  return (
    <div className="px-7 pt-2 pb-10">
      <div className="flex flex-wrap items-start justify-between gap-x-6 gap-y-3">
        <div className="min-w-0">
          <h1 className="font-display font-semibold text-3xl leading-[1.15] tracking-[-0.015em]">{title}</h1>
          {settings.data && (
            <p className="mt-1.5 text-mute [overflow-wrap:anywhere]">
              Saved to {folderLabel(settings.data.folder)} {formatHint(settings.data.format)}.
            </p>
          )}
        </div>
        <div className="flex flex-wrap gap-2">
          {finished > 0 && (
            <Button variant="ghost" onClick={() => void bridge.clearFinished()}>
              Remove finished
            </Button>
          )}
          {active.length > 0 && <CancelAll />}
        </div>
      </div>
      <YtdlpNotice />
      {items.length === 0 ? (
        <p className="mt-6 max-w-[60ch] text-mute">
          Choose episodes on a series page or paste a link at the top; everything you download appears here.
        </p>
      ) : (
        <ul className="mt-[18px]">
          {ordered.map((item) => (
            <Row key={item.id} item={item} />
          ))}
        </ul>
      )}
      {log.length > 0 && <Log lines={log} />}
    </div>
  );
}

function Row({ item }: { item: QueueItem }) {
  const [missing, setMissing] = useState(false);
  const run = item.status === "run";
  const sub = {
    run: [item.show, item.note].filter(Boolean).join(", ") || shortFormat(item),
    wait: [item.show, "Waiting"].filter(Boolean).join(", "),
    done: missing ? "File no longer found" : `Done, ${shortFormat(item)}`,
    failed: item.error || "Failed",
    cancelled: "Cancelled",
  }[item.status];
  const actions =
    item.status === "done" ? (
      <>
        <Button onClick={async () => setMissing(!(await bridge.play(item.id)))}>Play</Button>
        <Button variant="ghost" onClick={() => void bridge.reveal(item.id)}>
          Show in folder
        </Button>
      </>
    ) : item.status === "failed" || item.status === "cancelled" ? (
      <Button onClick={() => void bridge.retry(item.id)}>{item.parts ? "Resume" : "Restart"}</Button>
    ) : (
      <Button variant="ghost" onClick={() => void bridge.cancel(item.id)}>
        Cancel
      </Button>
    );
  const left = remaining(item.eta);
  return (
    <li className="grid grid-cols-[80px_minmax(0,1fr)] items-center gap-x-[18px] gap-y-3 border-t px-1 py-4 desk:grid-cols-[120px_minmax(0,1fr)_150px_auto]">
      <Thumb src={item.img} page={item.page} className="aspect-video rounded-md" />
      <div className="min-w-0">
        <h3
          className={cn(
            "font-semibold text-md [overflow-wrap:anywhere]",
            item.status === "wait" && "text-mute",
          )}
        >
          {item.title}
        </h3>
        <p
          className={cn(
            "mt-0.5 text-sm",
            item.status === "done" && !missing
              ? "text-ok"
              : item.status === "failed"
                ? "text-warn"
                : "text-mute",
          )}
        >
          {sub}
        </p>
        {run && (
          <div
            role="progressbar"
            aria-label={`Progress ${item.title}`}
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={item.pct ?? undefined}
            className="mt-2.5 h-1 overflow-hidden rounded-[3px] bg-s3"
          >
            <i
              className={cn(
                "block h-full rounded-[3px] bg-accent transition-[width] duration-500",
                item.pct == null && "w-1/4 motion-safe:animate-pulse",
              )}
              style={item.pct == null ? undefined : { width: `${item.pct}%` }}
            />
          </div>
        )}
        {run && (
          <p className="mt-1.5 text-mute text-sm tabular-nums desk:hidden">
            {[item.pct == null ? "" : `${Math.floor(item.pct)} %`, item.speed, left]
              .filter(Boolean)
              .join(", ")}
          </p>
        )}
      </div>
      <div className="hidden text-right text-desc text-mute leading-[1.4] tabular-nums desk:block">
        {run && (
          <>
            <b className="block font-semibold text-ink">
              {item.pct == null ? "Starting …" : `${Math.floor(item.pct)} %, ${item.speed}`}
            </b>
            {left}
          </>
        )}
      </div>
      <div className="col-span-2 flex flex-wrap gap-1 desk:col-span-1">
        {actions}
        <Remove item={item} />
      </div>
    </li>
  );
}

/** Takes the row off the list; downloaded parts are lost for good, so ask first. */
function Remove({ item }: { item: QueueItem }) {
  if (!item.parts && item.status !== "run")
    return (
      <Button variant="ghost" onClick={() => void bridge.remove(item.id)}>
        Remove
      </Button>
    );
  return (
    <AlertDialog>
      <AlertDialogTrigger asChild>
        <Button variant="ghost">Remove</Button>
      </AlertDialogTrigger>
      <AlertDialogContent>
        <AlertDialogTitle>Remove “{item.title}”?</AlertDialogTitle>
        <AlertDialogDescription>
          {item.status === "run" ? "The download stops, and the" : "The"} parts downloaded so far are deleted
          for good. A new download then starts from the beginning.
        </AlertDialogDescription>
        <AlertDialogFooter>
          <AlertDialogCancel>Keep</AlertDialogCancel>
          <AlertDialogAction onClick={() => void bridge.remove(item.id)}>Remove</AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}

function CancelAll() {
  return (
    <AlertDialog>
      <AlertDialogTrigger asChild>
        <Button>Cancel all</Button>
      </AlertDialogTrigger>
      <AlertDialogContent>
        <AlertDialogTitle>Cancel all downloads?</AlertDialogTitle>
        <AlertDialogDescription>
          The running download stops, waiting ones count as cancelled. Parts downloaded so far are kept, so
          every download can be resumed later.
        </AlertDialogDescription>
        <AlertDialogFooter>
          <AlertDialogCancel>Keep downloading</AlertDialogCancel>
          <AlertDialogAction onClick={() => void bridge.cancelAll()}>Cancel all</AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}

/** yt-dlp update from STORY-3: only shown when there is something to do or to report. */
function YtdlpNotice() {
  const status = useYtdlp();
  const [closed, setClosed] = useState("");
  const shown = status && ["available", "updating", "done", "failed", "error"].includes(status.state);
  if (!status || !shown || closed === status.state + status.message) return null;
  const text: Record<string, ReactNode> = {
    available: (
      <>
        <b className="font-semibold text-ink">yt-dlp {status.latest} is available.</b> New versions often fix
        sites that stopped working.
      </>
    ),
    updating: (
      <>
        <b className="font-semibold text-ink">Updating yt-dlp to {status.latest} …</b> {status.message}
      </>
    ),
    done: (
      <>
        <b className="font-semibold text-ink">yt-dlp is now at {status.installed}.</b> The next download uses
        the new version.
      </>
    ),
    failed: status.message,
    error: status.message,
  };
  return (
    <div
      role="status"
      className="mt-[18px] mb-2 flex flex-wrap items-center gap-2.5 rounded-lg border bg-s1 px-3.5 py-3 text-mute"
    >
      {status.state === "updating" ? (
        <LoaderCircleIcon className="size-[18px] flex-none motion-safe:animate-spin" aria-hidden />
      ) : (
        <DownloadIcon className="size-[18px] flex-none" strokeWidth={1.8} aria-hidden />
      )}
      <span className="min-w-48 flex-1">{text[status.state]}</span>
      <YtdlpAction status={status} />
      {status.state !== "updating" && (
        <Button
          variant="ghost"
          className="px-2.5"
          aria-label="Close notice"
          onClick={() => setClosed(status.state + status.message)}
        >
          <XIcon className="size-4" strokeWidth={2} aria-hidden />
        </Button>
      )}
    </div>
  );
}

export function YtdlpAction({ status }: { status: Ytdlp }) {
  if (status.state === "available")
    return <Button onClick={() => void bridge.updateYtdlp()}>Update now</Button>;
  if (status.state === "failed") return <Button onClick={() => void bridge.updateYtdlp()}>Try again</Button>;
  if (status.state === "error") return <Button onClick={() => void bridge.checkYtdlp()}>Check again</Button>;
  return null;
}

function Log({ lines }: { lines: string[] }) {
  return (
    <Collapsible.Root className="mt-8">
      <Collapsible.Trigger asChild>
        <Button variant="ghost" className="group -ml-3.5">
          Log
          <ChevronDownIcon
            className="size-4 transition-transform group-data-[state=open]:rotate-180"
            strokeWidth={2}
            aria-hidden
          />
        </Button>
      </Collapsible.Trigger>
      <Collapsible.Content>
        <pre className="mt-2 max-h-72 overflow-auto whitespace-pre-wrap rounded-lg bg-s1 p-3.5 font-mono text-mute text-sm [overflow-wrap:anywhere]">
          {lines.join("\n")}
        </pre>
      </Collapsible.Content>
    </Collapsible.Root>
  );
}
