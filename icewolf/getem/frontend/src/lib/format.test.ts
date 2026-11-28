import { describe, expect, it } from "vitest";
import type { Show } from "./bridge";
import {
  cardMeta,
  duration,
  episodeName,
  linkKind,
  linkSummary,
  mergeShows,
  progressText,
  relevance,
  remaining,
  splitLinks,
  tunnelText,
} from "./format";

describe("Karten", () => {
  it("nennt reine US-Serien, damit klar ist, dass sie den US-Zugang brauchen", () => {
    expect(cardMeta({ ...show("pluto", "Star Trek: The Next Generation"), us_only: true, year: 1987 })).toBe(
      "Pluto TV, US only, 1987",
    );
    expect(cardMeta({ ...show("pluto", "Star Trek: Voyager"), year: 1995 })).toBe("Pluto TV, 1995");
  });
});

describe("US-Zugang", () => {
  it("nennt Zustand und Weg, ein Fehler bringt seinen Grund mit", () => {
    expect(tunnelText({ state: "ready", route: "tor", message: "" }, false)).toBe(
      "Off. Getem connects directly.",
    );
    expect(tunnelText({ state: "starting", route: "wireguard", message: "" }, true)).toBe(
      "Connecting via WireGuard …",
    );
    expect(tunnelText({ state: "ready", route: "tor", message: "" }, true)).toBe("Connected via USA (Tor).");
    expect(tunnelText({ state: "error", route: "tor", message: "Tor cannot connect." }, true)).toBe(
      "Tor cannot connect.",
    );
  });
});

const show = (provider: string, title: string): Show => ({ id: title, provider, title });

describe("Zeiten", () => {
  it("rundet auf Minuten und nennt Stunden erst ab 60 Minuten", () => {
    expect(duration(3060)).toBe("51 min");
    expect(duration(5880)).toBe("1 h 38 min");
    expect(duration(7200)).toBe("2 h");
    expect(duration(null)).toBe("");
  });

  it("liest die Restzeit von yt-dlp und ignoriert Platzhalter", () => {
    expect(remaining("06:12")).toBe("6 min left");
    expect(remaining("1:02:03")).toBe("1 h 2 min left");
    expect(remaining("00:40")).toBe("less than 1 min left");
    expect(remaining("estimating")).toBe("");
  });

  it("zeigt Fortschritt, Hinweis oder Start", () => {
    expect(progressText({ pct: 42.7, eta: "06:12", note: "" })).toBe("42 %, 6 min left");
    expect(progressText({ pct: 100, eta: "", note: "Merging" })).toBe("100 %, Merging");
    expect(progressText({ pct: null, eta: "", note: "" })).toBe("Starting …");
  });
});

describe("Folgennamen", () => {
  it("entfernt den Folgencode und fällt auf die Nummer zurück", () => {
    expect(episodeName({ title: "S01E02 - Das Urteil", number: 2 })).toBe("Das Urteil");
    expect(episodeName({ title: "", number: 3 })).toBe("Episode 3");
  });
});

describe("Treffer mehrerer Anbieter", () => {
  it("bewertet genaue Treffer vor Anfängen und Wortanfängen", () => {
    expect(relevance("Star Trek", "star trek")).toBe(0);
    expect(relevance("Star Trek: Discovery", "Star Trek")).toBe(1);
    expect(relevance("Trek Star Wars", "star trek")).toBe(2);
    expect(relevance("Café Größenwahn", "cafe grossen")).toBe(3);
    expect(relevance("Café Größenwahn", "cafe gro")).toBe(2);
  });

  it("sortiert nach Treffergüte, dann Anbieter-Reihenfolge, dann Reihenfolge des Anbieters", () => {
    const merged = mergeShows(
      [
        { provider: "tubi", shows: [show("tubi", "Star Trek: Picard"), show("tubi", "Star Trek")] },
        { provider: "pluto", shows: [show("pluto", "Star Trek: Discovery"), show("pluto", "Trek Star")] },
      ],
      "Star Trek",
    );
    expect(merged.map((s) => `${s.provider}:${s.title}`)).toEqual([
      "tubi:Star Trek",
      "tubi:Star Trek: Picard",
      "pluto:Star Trek: Discovery",
      "pluto:Trek Star",
    ]);
  });
});

describe("Eingefügte Links", () => {
  it("trennt mehrere Links pro Zeile und erkennt reine Suchbegriffe", () => {
    expect(splitLinks(" https://a.example/1 https://b.example/2\nhttps://a.example/1 ")).toEqual([
      "https://a.example/1",
      "https://b.example/2",
    ]);
    expect(splitLinks("https://a.example/1 kein-link")).toEqual(["https://a.example/1", "kein-link"]);
    expect(splitLinks("Star Trek")).toEqual([]);
  });

  it("beschreibt Serie, Film und Video samt Seite", () => {
    const season = (number: number | null, n: number) => ({
      number,
      title: "",
      episodes: Array.from({ length: n }, (_, i) => ({ url: `u${number}${i}`, title: "" })),
    });
    const series = {
      kind: "collection" as const,
      collection: {
        url: "",
        title: "Mr. Robot",
        seasons: [season(1, 10), season(2, 12)],
        open: 0,
        img: null,
      },
    };
    expect(linkSummary(series, "https://kinoger.com/stream/3172")).toBe(
      "Series from kinoger.com with 2 seasons and 22 episodes",
    );
    const playlist = { ...series, collection: { ...series.collection, seasons: [season(null, 3)] } };
    expect(linkSummary(playlist, "https://www.youtube.com/playlist?list=x")).toBe(
      "Playlist from youtube.com with 3 episodes",
    );
    const film = { kind: "video" as const, url: "", title: "", img: null, id: "1", dur: 7440 };
    expect(linkSummary(film, "https://cinejoy.pk/watch/movie/2657")).toBe("Film from cinejoy.pk, 2 h 4 min");
    expect(linkKind({ ...film, dur: 19 })).toBe("Video");
  });
});
