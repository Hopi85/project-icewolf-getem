import { type QueryClient, useQueries, useQuery } from "@tanstack/react-query";
import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import * as bridge from "./bridge";

export function useSettings() {
  return useQuery({ queryKey: ["settings"], queryFn: bridge.settings, staleTime: Number.POSITIVE_INFINITY });
}

/** One query per provider, so every source reports its own count, loading state or error. */
export function useSearch(query: string, providers: string[]) {
  return useQueries({
    queries: providers.map((provider) => ({
      queryKey: ["search", provider, query],
      queryFn: ({ signal }: { signal: AbortSignal }) => bridge.searchProvider(provider, query, signal),
      enabled: query !== "",
    })),
  });
}

export function useShow(show: bridge.Show) {
  return useQuery({
    queryKey: ["show", show.provider, show.id],
    queryFn: ({ signal }) => bridge.loadShow(show, signal),
    // Folgen eines eingefügten Links liegen schon im Cache (siehe openCollection); nie neu laden.
    enabled: show.provider !== LINK_PROVIDER,
    staleTime: show.provider === LINK_PROVIDER ? Number.POSITIVE_INFINITY : 0,
  });
}

export const LINK_PROVIDER = "link";

export function useHave() {
  return useQuery({ queryKey: ["have"], queryFn: bridge.have, select: (ids) => new Set(ids) });
}

/** Mediathek pages bring no image; it is fetched once the tile becomes visible. */
export function useThumb(page: string | null | undefined, visible: boolean) {
  return useQuery({
    queryKey: ["thumb", page],
    queryFn: () => bridge.thumbnail(page as string),
    enabled: Boolean(page) && visible,
    staleTime: Number.POSITIVE_INFINITY,
  });
}

export function useQueue() {
  return useSyncExternalStore(bridge.subscribeLive, bridge.queueSnapshot);
}

export function useYtdlp() {
  return useSyncExternalStore(bridge.subscribeLive, bridge.ytdlpSnapshot);
}

const US_PROVIDERS = new Set(["tubi", "pluto"]);

/** A switched route changes what Tubi and Pluto return: search and load their pages again. */
export function refreshUsProviders(client: QueryClient) {
  void client.invalidateQueries({
    predicate: ({ queryKey }) =>
      (queryKey[0] === "search" || queryKey[0] === "show") && US_PROVIDERS.has(String(queryKey[1])),
  });
}

/** Live tunnel state; until the first change arrives, the one from the settings. */
export function useTunnel(initial: bridge.Tunnel | undefined) {
  return useSyncExternalStore(bridge.subscribeLive, bridge.tunnelSnapshot) ?? initial;
}

export function useRecent() {
  return useQuery({ queryKey: ["recent"], queryFn: bridge.recent });
}

/** One check per pasted link; a changed input drops the old checks (TanStack aborts the unused ones). */
export function useLinks(urls: string[]) {
  return useQueries({
    queries: urls.map((url) => ({
      queryKey: ["link", url],
      queryFn: ({ signal }: { signal: AbortSignal }) => bridge.checkLink(url, signal),
      staleTime: 10 * 60_000,
    })),
  });
}

export function useInView<T extends Element>() {
  const ref = useRef<T>(null);
  const [visible, setVisible] = useState(false);
  useEffect(() => {
    const node = ref.current;
    if (!node || visible) return;
    const observer = new IntersectionObserver(([entry]) => entry?.isIntersecting && setVisible(true), {
      rootMargin: "200px",
    });
    observer.observe(node);
    return () => observer.disconnect();
  }, [visible]);
  return [ref, visible] as const;
}
