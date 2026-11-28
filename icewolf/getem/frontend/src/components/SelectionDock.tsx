import { useMutation, useQueryClient } from "@tanstack/react-query";
import { LoaderCircleIcon } from "lucide-react";
import type { Episode, Settings, Show } from "@/lib/bridge";
import * as bridge from "@/lib/bridge";
import { count, duration, episodeName } from "@/lib/format";
import { useSettings } from "@/lib/queries";
import { Button } from "./ui/button";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "./ui/select";

type Props = { show: Show; episodes: Episode[]; onQueued: () => void };

/** Floating bar while episodes are chosen: amount, format, quality and the one main action. */
export function SelectionDock({ show, episodes, onQueued }: Props) {
  const client = useQueryClient();
  const settings = useSettings();
  const saved = (data: Settings) => client.setQueryData(["settings"], data);
  const format = useMutation({ mutationFn: bridge.setFormat, onSuccess: saved });
  const quality = useMutation({ mutationFn: bridge.setQuality, onSuccess: saved });
  const queue = useMutation({
    mutationFn: () =>
      bridge.enqueue(
        episodes.map((episode) => ({
          url: episode.url,
          title: episodeName(episode),
          show: show.title,
          img: episode.img ?? null,
          page: episode.page ?? null,
        })),
      ),
    onSuccess: onQueued,
  });

  const known = episodes.every((episode) => episode.dur);
  const total = known ? duration(episodes.reduce((sum, episode) => sum + (episode.dur ?? 0), 0)) : "";
  const label = `Download ${count(episodes.length, "episode", "episodes")}`;
  const current = settings.data;
  const audioOnly = current?.format.startsWith("MP3") ?? false;

  return (
    <section
      aria-label="Selection"
      className="absolute right-3 bottom-5 left-3 flex flex-wrap items-center gap-3.5 rounded-xl border border-line-2 bg-s2 py-2.5 pr-2.5 pl-[18px] shadow-float motion-safe:animate-rise desk:right-auto desk:left-1/2 desk:flex-nowrap desk:-translate-x-1/2 desk:whitespace-nowrap"
    >
      <div aria-live="polite">
        <b className="font-semibold">{count(episodes.length, "episode", "episodes")}</b>
        {queue.isError ? (
          <span className="ml-2 text-warn">Could not be added to the downloads.</span>
        ) : (
          total && <span className="ml-2 text-mute tabular-nums">{total}</span>
        )}
      </div>
      <div className="hidden h-6 w-px bg-line-2 desk:block" />
      {current && (
        <>
          <Select value={current.format} onValueChange={(value) => format.mutate(value)}>
            <SelectTrigger aria-label="Format">
              <SelectValue />
            </SelectTrigger>
            <SelectContent side="top">
              {current.formats.map((item) => (
                <SelectItem key={item} value={item}>
                  {item}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          <Select
            value={current.quality}
            onValueChange={(value) => quality.mutate(value)}
            disabled={audioOnly}
          >
            <SelectTrigger aria-label={audioOnly ? "Quality (no effect for audio only)" : "Quality"}>
              <SelectValue />
            </SelectTrigger>
            <SelectContent side="top">
              {current.qualities.map((item) => (
                <SelectItem key={item} value={item}>
                  {item}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </>
      )}
      <Button variant="primary" onClick={() => queue.mutate()} disabled={queue.isPending}>
        {queue.isPending && <LoaderCircleIcon className="size-4 motion-safe:animate-spin" aria-hidden />}
        {label}
      </Button>
    </section>
  );
}
