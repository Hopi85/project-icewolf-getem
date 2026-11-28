// Typisierte Hülle um window.pywebview.api (getem/app.py, Klasse Api). Die Fachlogik bleibt in Python;
// langsame Aufrufe antworten nicht direkt, sondern als Ereignis über poll() – hier werden daraus Promises.

/** US-Zugang (STORY-12): Zustand des Tunnels, wie ihn getem/tunnel.py meldet. */
export type Tunnel = {
  state: "off" | "starting" | "ready" | "error";
  route: Route | null;
  message: string;
};
export type Route = "tor" | "wireguard";

export type Settings = {
  folder: string;
  quality: string;
  format: string;
  qualities: string[];
  formats: string[];
  providers: string[];
  us_access: boolean;
  us_route: Route;
  /** Eine eigene WireGuard-Datei liegt in Getems Daten (ihr Inhalt kommt nie zurück). */
  wireguard: boolean;
  wireguard_error?: string;
  tunnel: Tunnel;
};

export type Show = {
  id: string;
  provider: string;
  title: string;
  year?: number | null;
  rating?: string | null;
  desc?: string;
  detail?: string;
  wide?: string | null;
  poster?: string | null;
  page?: string | null;
  count?: number;
  /** Pluto: only the US catalogue has this series; it loads through the US access. */
  us_only?: boolean;
};

export type Episode = {
  url: string;
  id?: string | null;
  title: string;
  season?: number | null;
  number?: number | null;
  dur?: number | null;
  desc?: string;
  img?: string | null;
  page?: string | null;
};

export type Season = { number: number | null; title: string; episodes: Episode[] };
/** ``film``: a single pasted film; the page then shows it with its own actions instead of a season list. */
export type ShowData = { title: string; seasons: Season[]; notice?: string; film?: Episode };
export type SearchResult = { shows: Show[]; notice?: string };

export type QueueItem = {
  id: number;
  url: string;
  title: string;
  show: string;
  img: string | null;
  page: string | null;
  status: "wait" | "run" | "done" | "failed" | "cancelled";
  pct: number | null;
  speed: string;
  eta: string;
  note: string;
  error: string;
  file: string;
  format: string;
  quality: string;
  /** Schon geladene Teile im Zwischenordner – dann setzt „Fortsetzen“ dort an. */
  parts: boolean;
};
export type QueueSnapshot = { items: QueueItem[]; log: string[] };
export type QueueEntry = {
  url: string;
  title: string;
  show: string;
  img: string | null;
  page: string | null;
};

/** A recognised link: a single video or a collection (series, playlist) with seasons. */
export type Collection = {
  url: string;
  title: string;
  seasons: Season[];
  open: number;
  img: string | null;
  desc?: string;
  year?: number | null;
};
export type LinkResult =
  | {
      kind: "video";
      url: string;
      title: string;
      img: string | null;
      id: string | null;
      dur: number | null;
      desc?: string;
      year?: number | null;
    }
  | { kind: "collection"; collection: Collection };
export type RecentLink = {
  url: string;
  title: string;
  kind: "video" | "collection";
  id?: string | null;
  episodes?: number;
};
export type Ytdlp = {
  state: "checking" | "current" | "available" | "updating" | "done" | "failed" | "error";
  installed: string | null;
  latest: string | null;
  message: string;
};

type BridgeEvent =
  | {
      type: "provider";
      token: number;
      provider: string;
      shows?: Show[];
      notice?: string;
      error?: string;
      needs_us?: boolean;
    }
  | { type: "show"; token: number; data?: ShowData; error?: string; needs_us?: boolean }
  | { type: "thumb"; page: string; image: string | null }
  | ({ type: "link"; token: number; error?: string; collection?: Collection } & Partial<
      Omit<Extract<LinkResult, { kind: "video" }>, "kind">
    >)
  | ({ type: "ytdlp" } & Ytdlp)
  | ({ type: "tunnel" } & Tunnel)
  | { type: "icewolf-link"; url: string }
  | { type: string; [key: string]: unknown };

type PyApi = {
  settings(): Promise<Settings>;
  poll(): Promise<{ events: BridgeEvent[]; queue: QueueSnapshot }>;
  search_provider(token: number, provider: string, query: string): Promise<boolean>;
  load_show(token: number, show: Show): Promise<boolean>;
  thumbnail(page: string): Promise<boolean>;
  have(): Promise<string[]>;
  enqueue(entries: QueueEntry[]): Promise<number>;
  set_format(format: string): Promise<Settings>;
  set_quality(quality: string): Promise<Settings>;
  open_folder(): Promise<void>;
  choose_folder(): Promise<Settings>;
  check_link(token: number, url: string): Promise<boolean>;
  recent(): Promise<RecentLink[]>;
  forget_recent(url: string): Promise<RecentLink[]>;
  clear_recent(): Promise<RecentLink[]>;
  cancel(id: number): Promise<void>;
  cancel_all(): Promise<void>;
  retry(id: number): Promise<void>;
  clear_finished(): Promise<void>;
  remove(id: number): Promise<void>;
  play(id: number): Promise<boolean>;
  reveal(id: number): Promise<boolean>;
  ytdlp_status(): Promise<Ytdlp>;
  check_ytdlp(): Promise<Ytdlp>;
  update_ytdlp(): Promise<Ytdlp>;
  set_us_access(on: boolean): Promise<Settings>;
  set_us_route(route: Route): Promise<Settings>;
  set_wireguard(text: string): Promise<Settings>;
  remove_wireguard(): Promise<Settings>;
};

declare global {
  interface Window {
    pywebview?: { api: PyApi };
  }
}

const POLL_MS = 350;
let ready: Promise<PyApi> | null = null;
let tokens = 0;
const waiters = new Map<string, Set<(event: BridgeEvent) => void>>();

let queue: QueueSnapshot = { items: [], log: [] };
let ytdlp: Ytdlp | null = null;
let tunnel: Tunnel | null = null;
// Ein Satz Abonnenten für alles, was poll() laufend nachliefert (Warteschlange, yt-dlp-Status).
const liveListeners = new Set<() => void>();
// Icewolf Getem Edition: pages sent by the browser's Getem button arrive as "icewolf-link" events.
const linkListeners = new Set<(url: string) => void>();
const pendingLinks: string[] = []; // arrived before the interface listened
const notify = () => {
  for (const listener of liveListeners) listener();
};

function api(): Promise<PyApi> {
  ready ??= new Promise<PyApi>((resolve, reject) => {
    const start = () => {
      const bridge = window.pywebview?.api;
      if (!bridge) return reject(new Error("No connection to Getem. Please restart Getem."));
      resolve(bridge);
      void pollLoop(bridge);
    };
    if (window.pywebview?.api) start();
    else window.addEventListener("pywebviewready", start, { once: true });
  });
  return ready;
}

async function pollLoop(bridge: PyApi) {
  for (;;) {
    try {
      const result = await bridge.poll();
      for (const event of result.events) {
        if (event.type === "ytdlp") ytdlp = event as Ytdlp;
        if (event.type === "tunnel") tunnel = event as Tunnel;
        if (event.type === "icewolf-link" && typeof event.url === "string") {
          if (linkListeners.size === 0) pendingLinks.push(event.url);
          for (const listener of linkListeners) listener(event.url);
        }
        const key = keyOf(event);
        const listeners = key ? waiters.get(key) : undefined;
        if (key && listeners) {
          waiters.delete(key);
          for (const listener of listeners) listener(event);
        }
      }
      queue = result.queue;
      notify();
    } catch (error) {
      console.error("Polling the progress failed", error);
    }
    await new Promise((resolve) => setTimeout(resolve, POLL_MS));
  }
}

function keyOf(event: BridgeEvent): string | null {
  if (event.type === "provider") return `provider:${event.token}:${event.provider}`;
  if (event.type === "show") return `show:${event.token}`;
  if (event.type === "thumb") return `thumb:${event.page}`;
  if (event.type === "link") return `link:${event.token}`;
  return null;
}

/** Waits for the poll() event with this key; an aborted query simply stops listening. */
function waitFor<T extends BridgeEvent>(key: string, signal?: AbortSignal): Promise<T> {
  return new Promise<T>((resolve, reject) => {
    const listener = (event: BridgeEvent) => {
      signal?.removeEventListener("abort", abort);
      resolve(event as T);
    };
    const abort = () => {
      waiters.get(key)?.delete(listener);
      reject(signal?.reason);
    };
    if (!waiters.has(key)) waiters.set(key, new Set());
    waiters.get(key)?.add(listener);
    signal?.addEventListener("abort", abort, { once: true });
  });
}

export async function searchProvider(provider: string, query: string, signal?: AbortSignal) {
  const bridge = await api();
  const token = ++tokens;
  const answer = waitFor<Extract<BridgeEvent, { type: "provider" }>>(`provider:${token}:${provider}`, signal);
  await bridge.search_provider(token, provider, query);
  const event = await answer;
  if (event.error) throw new ProviderError(event.error, Boolean(event.needs_us));
  return { shows: event.shows ?? [], notice: event.notice } satisfies SearchResult;
}

/** A provider's failure; ``needsUs`` = only reachable through the US route (Tubi without it). */
export class ProviderError extends Error {
  constructor(
    message: string,
    readonly needsUs = false,
  ) {
    super(message);
  }
}

export async function loadShow(show: Show, signal?: AbortSignal) {
  const bridge = await api();
  const token = ++tokens;
  const answer = waitFor<Extract<BridgeEvent, { type: "show" }>>(`show:${token}`, signal);
  await bridge.load_show(token, show);
  const event = await answer;
  if (event.error || !event.data)
    throw new ProviderError(event.error || "Episodes could not be loaded.", Boolean(event.needs_us));
  return event.data;
}

export async function thumbnail(page: string) {
  const bridge = await api();
  const answer = waitFor<Extract<BridgeEvent, { type: "thumb" }>>(`thumb:${page}`);
  await bridge.thumbnail(page);
  return (await answer).image ?? null;
}

/** Checks one pasted link with the backend's probe (yt-dlp or episode lists); errors arrive per link. */
export async function checkLink(url: string, signal?: AbortSignal): Promise<LinkResult> {
  const bridge = await api();
  const token = ++tokens;
  const answer = waitFor<Extract<BridgeEvent, { type: "link" }>>(`link:${token}`, signal);
  await bridge.check_link(token, url);
  const event = await answer;
  if (event.error) throw new Error(event.error);
  if (event.collection) return { kind: "collection", collection: event.collection };
  return {
    kind: "video",
    url: event.url ?? url,
    title: event.title ?? url,
    img: event.img ?? null,
    id: event.id ?? null,
    dur: event.dur ?? null,
    desc: event.desc ?? "",
    year: event.year ?? null,
  };
}

export const settings = async () => (await api()).settings();
export const have = async () => (await api()).have();
export const enqueue = async (entries: QueueEntry[]) => (await api()).enqueue(entries);
export const setFormat = async (format: string) => (await api()).set_format(format);
export const setQuality = async (quality: string) => (await api()).set_quality(quality);
export const openFolder = async () => (await api()).open_folder();
export const chooseFolder = async () => (await api()).choose_folder();
export const recent = async () => (await api()).recent();
export const forgetRecent = async (url: string) => (await api()).forget_recent(url);
export const clearRecent = async () => (await api()).clear_recent();
export const cancel = async (id: number) => (await api()).cancel(id);
export const cancelAll = async () => (await api()).cancel_all();
export const retry = async (id: number) => (await api()).retry(id);
export const clearFinished = async () => (await api()).clear_finished();
export const remove = async (id: number) => (await api()).remove(id);
export const play = async (id: number) => (await api()).play(id);
export const reveal = async (id: number) => (await api()).reveal(id);

async function setYtdlp(request: Promise<Ytdlp>) {
  ytdlp = await request;
  notify();
}
export const loadYtdlp = async () => setYtdlp((await api()).ytdlp_status());
export const checkYtdlp = async () => setYtdlp((await api()).check_ytdlp());
export const updateYtdlp = async () => setYtdlp((await api()).update_ytdlp());

/** Icewolf: a page the browser's Getem button sent; the listener opens it like a pasted link. */
export function subscribeBrowserLinks(listener: (url: string) => void) {
  linkListeners.add(listener);
  for (const url of pendingLinks.splice(0)) listener(url);
  void api();
  return () => {
    linkListeners.delete(listener);
  };
}

export function subscribeLive(listener: () => void) {
  liveListeners.add(listener);
  void api();
  return () => {
    liveListeners.delete(listener);
  };
}

/** Every settings answer carries the tunnel state; later changes come through poll(). */
async function withTunnel(request: Promise<Settings>) {
  const answer = await request;
  tunnel = answer.tunnel;
  notify();
  return answer;
}
export const setUsAccess = async (on: boolean) => withTunnel((await api()).set_us_access(on));
export const setUsRoute = async (route: Route) => withTunnel((await api()).set_us_route(route));
export const setWireguard = async (text: string) => withTunnel((await api()).set_wireguard(text));
export const removeWireguard = async () => withTunnel((await api()).remove_wireguard());

export const queueSnapshot = () => queue;
export const ytdlpSnapshot = () => ytdlp;
export const tunnelSnapshot = () => tunnel;
