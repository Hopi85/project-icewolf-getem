import type { UseQueryResult } from "@tanstack/react-query";
import { Thumb } from "@/components/Thumb";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { ProviderError, type SearchResult, type Show } from "@/lib/bridge";
import { cardMeta, mergeShows, providerName, showsLabel } from "@/lib/format";
import { useSearch } from "@/lib/queries";
import { cn } from "@/lib/utils";

type Props = { query: string; providers: string[]; onOpen: (show: Show) => void };

export function SearchView({ query, providers, onOpen }: Props) {
  const results = useSearch(query, providers);
  if (!query) {
    return (
      <div className="px-7 pt-2 pb-10">
        <h1 className="font-display font-semibold text-3xl leading-[1.15] tracking-[-0.015em]">
          Which series are you looking for?
        </h1>
        <p className="mt-1.5 max-w-[60ch] text-pretty text-mute">
          {providers
            .map(providerName)
            .join(", ")
            .replace(/, ([^,]*)$/, " and $1")}{" "}
          are searched at the same time.
        </p>
      </div>
    );
  }
  const shows = mergeShows(
    providers.map((provider, index) => ({ provider, shows: results[index]?.data?.shows ?? [] })),
    query,
  );
  const loading = results.some((result) => result.isPending);
  return (
    <div className="px-7 pt-2 pb-10">
      <h1 className="font-display font-semibold text-3xl leading-[1.15] tracking-[-0.015em]">{query}</h1>
      <div className="mt-[18px] mb-[26px] flex flex-wrap gap-x-4 gap-y-1.5 text-mute text-sm">
        {providers.map((provider, index) => (
          <ProviderStatus key={provider} provider={provider} result={results[index]} />
        ))}
      </div>
      {shows.length > 0 ? (
        <div className="grid grid-cols-[repeat(auto-fill,minmax(260px,1fr))] gap-x-5 gap-y-7">
          {shows.map((show) => (
            <ShowCard key={`${show.provider}|${show.id}`} show={show} onOpen={() => onOpen(show)} />
          ))}
        </div>
      ) : loading ? (
        <div className="grid grid-cols-[repeat(auto-fill,minmax(260px,1fr))] gap-x-5 gap-y-7" aria-hidden>
          {Array.from({ length: 6 }, (_, index) => (
            <div key={index}>
              <div className="aspect-video rounded-lg bg-s1 motion-safe:animate-pulse" />
              <div className="mt-3 h-4 w-2/3 rounded-sm bg-s1 motion-safe:animate-pulse" />
              <div className="mt-2 h-3 w-1/3 rounded-sm bg-s1 motion-safe:animate-pulse" />
            </div>
          ))}
        </div>
      ) : (
        <div className="max-w-[60ch]">
          <h2 className="font-display font-semibold text-xl tracking-[-0.01em]">Nothing found</h2>
          <p className="mt-1.5 text-mute">Check the spelling or enter only part of the title.</p>
        </div>
      )}
    </div>
  );
}

function ProviderStatus({ provider, result }: { provider: string; result?: UseQueryResult<SearchResult> }) {
  const name = providerName(provider);
  const dot = "size-1.5 flex-none rounded-full";
  if (!result || result.isPending) {
    return (
      <span className="flex items-center gap-1.5">
        <i className={cn(dot, "bg-faint motion-safe:animate-pulse")} />
        {name} searching …
      </span>
    );
  }
  if (result.isError) {
    const needsUs = result.error instanceof ProviderError && result.error.needsUs;
    return (
      <Tooltip>
        <TooltipTrigger asChild>
          <button
            type="button"
            onClick={() => void result.refetch()}
            disabled={result.isFetching}
            className="flex cursor-pointer items-center gap-1.5 rounded-sm text-mute hover:text-ink disabled:cursor-default"
          >
            <i className={cn(dot, "bg-warn", result.isFetching && "motion-safe:animate-pulse")} />
            {name} {needsUs ? "only with USA" : "not reachable right now"}
          </button>
        </TooltipTrigger>
        <TooltipContent>
          {result.error.message}
          {!needsUs && " Click to try again."}
        </TooltipContent>
      </Tooltip>
    );
  }
  const found = result.data.shows.length;
  // Anbieter ohne Treffer bleiben unerwähnt; findet keiner etwas, sagt das die Überschrift darunter.
  if (!found) return null;
  return (
    <span className="flex items-center gap-1.5">
      <i className={cn(dot, "bg-ok")} />
      {name}, {showsLabel(provider, found)}
    </span>
  );
}

function ShowCard({ show, onOpen }: { show: Show; onOpen: () => void }) {
  return (
    <button type="button" onClick={onOpen} className="group cursor-pointer rounded-lg text-left">
      <Thumb
        src={show.wide || show.poster}
        page={show.page}
        className="aspect-video rounded-lg transition-transform duration-200 group-hover:scale-[1.015]"
      />
      <h3 className="mt-2.5 font-semibold text-md">{show.title}</h3>
      <p className="text-mute text-sm">{cardMeta(show)}</p>
    </button>
  );
}
