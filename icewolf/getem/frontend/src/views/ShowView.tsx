import { useMutation } from "@tanstack/react-query";
import { ArrowLeftIcon, CheckIcon, DownloadIcon, LoaderCircleIcon } from "lucide-react";
import { type ReactNode, useRef, useState } from "react";
import { EpisodeRow } from "@/components/EpisodeRow";
import { SelectionDock } from "@/components/SelectionDock";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";
import type { Episode, QueueEntry, Season, Show } from "@/lib/bridge";
import * as bridge from "@/lib/bridge";
import { ageRating, count, duration, providerName } from "@/lib/format";
import { LINK_PROVIDER, useHave, useShow, useThumb } from "@/lib/queries";

type Props = { show: Show; initialSeason?: number; onBack: () => void };

export function ShowView({ show, initialSeason = 0, onBack }: Props) {
  const episodes = useShow(show);
  const have = useHave();
  const [seasonIndex, setSeasonIndex] = useState(initialSeason);
  const [selected, setSelected] = useState<Map<string, Episode>>(() => new Map());

  const seasons = episodes.data?.seasons ?? [];
  const current = Math.min(seasonIndex, seasons.length - 1);
  const season: Season | undefined = seasons[current];
  const isHave = (episode: Episode) => episode.id != null && Boolean(have.data?.has(String(episode.id)));
  const selectable = season?.episodes.filter((episode) => !isHave(episode)) ?? [];
  const chosenHere = selectable.filter((episode) => selected.has(episode.url)).length;

  const last = useRef<number | null>(null);
  const change = (list: Episode[], on: boolean) =>
    setSelected((before) => {
      const next = new Map(before);
      for (const episode of list) {
        if (on) next.set(episode.url, episode);
        else next.delete(episode.url);
      }
      return next;
    });

  const film = episodes.data?.film;
  const back = (
    // Zurück zu den Treffern (wie Esc); liegt über dem Bild, darum als Fläche.
    <Button className="absolute top-4 left-7 z-[3]" onClick={onBack}>
      <ArrowLeftIcon className="size-4" strokeWidth={2} aria-hidden />
      Back
    </Button>
  );
  if (film) {
    return (
      <div className="absolute inset-0 overflow-auto">
        <div className="relative">
          {back}
          <Hero show={show} seasons={seasons} film={film}>
            <FilmActions show={show} film={film} have={isHave(film)} />
          </Hero>
        </div>
      </div>
    );
  }

  return (
    <>
      <div className="absolute inset-0 overflow-auto">
        <div className="relative">
          {back}
          <Hero show={show} seasons={seasons} />
        </div>
        <div className="sticky top-0 z-[2] flex flex-wrap items-center gap-3.5 border-b bg-bg px-7 py-3.5">
          {seasons.length > 0 ? (
            <ToggleGroup
              type="single"
              aria-label="Season"
              value={String(current)}
              onValueChange={(value) => {
                if (!value) return;
                setSeasonIndex(Number(value));
                last.current = null;
              }}
            >
              {seasons.map((item, index) => (
                <ToggleGroupItem key={item.title} value={String(index)} aria-label={item.title}>
                  {item.number == null ? "No season" : index === current ? item.title : item.number}
                </ToggleGroupItem>
              ))}
            </ToggleGroup>
          ) : (
            <div className="h-9 w-64 rounded-md bg-s1 motion-safe:animate-pulse" aria-hidden />
          )}
          <label className="ml-auto flex cursor-pointer items-center gap-2 text-mute has-disabled:cursor-default">
            <Checkbox
              disabled={selectable.length === 0}
              checked={chosenHere === 0 ? false : chosenHere === selectable.length ? true : "indeterminate"}
              onCheckedChange={() => change(selectable, chosenHere < selectable.length)}
            />
            Whole season
          </label>
        </div>
        <div className="px-5 pt-2 pb-[120px]">
          {episodes.isPending ? (
            <EpisodeSkeleton />
          ) : episodes.isError ? (
            <div className="max-w-[60ch] px-2 py-6">
              <h2 className="font-display font-semibold text-xl tracking-[-0.01em]">
                Episodes could not be loaded
              </h2>
              <p className="mt-1.5 text-mute">{episodes.error.message}</p>
              <Button className="mt-4" onClick={() => void episodes.refetch()} disabled={episodes.isFetching}>
                Try again
              </Button>
            </div>
          ) : (
            season?.episodes.map((episode) => (
              <EpisodeRow
                key={episode.url}
                episode={episode}
                have={isHave(episode)}
                selected={selected.has(episode.url)}
                onToggle={(on, range) => {
                  const list = season.episodes;
                  const index = list.indexOf(episode);
                  const from = range && last.current != null ? Math.min(last.current, index) : index;
                  const to = range && last.current != null ? Math.max(last.current, index) : index;
                  last.current = index;
                  change(
                    list.slice(from, to + 1).filter((item) => !isHave(item)),
                    on,
                  );
                }}
              />
            ))
          )}
        </div>
      </div>
      {selected.size > 0 && (
        <SelectionDock
          show={show}
          episodes={[...selected.values()]}
          onQueued={() => setSelected(new Map())}
        />
      )}
    </>
  );
}

type HeroProps = { show: Show; seasons: Season[]; film?: Episode; children?: ReactNode };

function Hero({ show, seasons, film, children }: HeroProps) {
  const thumb = useThumb(show.wide || show.poster ? null : show.page, true);
  const image = show.wide || show.poster || thumb.data;
  const total = seasons.reduce((sum, season) => sum + season.episodes.length, 0);
  const numbered = seasons.filter((season) => season.number != null).length;
  const meta = [
    show.provider === LINK_PROVIDER ? show.detail : providerName(show.provider),
    show.year ? String(show.year) : "",
    numbered ? count(numbered, "season", "seasons") : "",
    total ? count(total, "episode", "episodes") : "",
    film ? duration(film.dur) : "",
    ageRating(show.rating),
  ]
    .filter(Boolean)
    .join(", ");
  return (
    <div className={image ? "relative h-[360px] overflow-hidden" : "relative pt-16"}>
      {image && (
        <>
          <img src={image} alt="" className="absolute inset-0 size-full object-cover object-[center_30%]" />
          {/* Verlauf nur für die Lesbarkeit des Textes auf dem Bild (wie in der Vorlage). */}
          <div className="absolute inset-0 bg-[linear-gradient(90deg,var(--bg)_0%,rgba(7,22,45,.85)_38%,rgba(7,22,45,.1)_75%),linear-gradient(0deg,var(--bg)_0%,rgba(7,22,45,0)_45%)]" />
        </>
      )}
      <div
        className={image ? "absolute right-7 bottom-7 left-7 z-[1] max-w-[520px]" : "max-w-[520px] px-7 pb-7"}
      >
        <h1 className="font-display font-semibold text-3xl leading-[1.05] tracking-[-0.015em] desk:text-5xl">
          {show.title}
        </h1>
        <div className="mt-2.5 mb-2 text-mute tabular-nums">{meta}</div>
        {show.desc && <p className="line-clamp-3 text-ink-2">{show.desc}</p>}
        {children}
      </div>
    </div>
  );
}

type FilmProps = { show: Show; film: Episode; have: boolean };

/** A single pasted film: load it right where its title is. */
function FilmActions({ show, film, have }: FilmProps) {
  const entry: QueueEntry = {
    url: film.url,
    title: film.title || show.title,
    show: "",
    img: film.img ?? null,
    page: null,
  };
  const queue = useMutation({ mutationFn: () => bridge.enqueue([entry]) });
  return (
    <div className="mt-5 flex flex-wrap items-center gap-2">
      <Button variant="primary" onClick={() => queue.mutate()} disabled={queue.isPending || queue.isSuccess}>
        {queue.isPending ? (
          <LoaderCircleIcon className="size-4 motion-safe:animate-spin" aria-hidden />
        ) : queue.isSuccess ? (
          <CheckIcon className="size-4" strokeWidth={2} aria-hidden />
        ) : (
          <DownloadIcon className="size-4" strokeWidth={2} aria-hidden />
        )}
        {queue.isSuccess ? "In the downloads" : have ? "Download again" : "Download"}
      </Button>
      {have && !queue.isSuccess && <span className="font-semibold text-ok">Downloaded</span>}
      {queue.isError && <span className="text-sm text-warn">Could not be added to the downloads.</span>}
    </div>
  );
}

function EpisodeSkeleton() {
  return (
    <div role="status" aria-label="Loading episodes">
      {Array.from({ length: 5 }, (_, index) => (
        <div
          key={index}
          className="grid grid-cols-[24px_112px_minmax(0,1fr)] items-center gap-4 px-2 py-3 desk:grid-cols-[24px_176px_minmax(0,1fr)_auto]"
        >
          <div className="size-[18px] rounded-[5px] bg-s1" />
          <div className="aspect-video rounded-md bg-s1 motion-safe:animate-pulse" />
          <div>
            <div className="h-4 w-1/3 rounded-sm bg-s1 motion-safe:animate-pulse" />
            <div className="mt-2 h-3 w-4/5 rounded-sm bg-s1 motion-safe:animate-pulse" />
          </div>
        </div>
      ))}
    </div>
  );
}
