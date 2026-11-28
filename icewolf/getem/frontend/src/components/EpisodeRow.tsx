import { useRef } from "react";
import type { Episode } from "@/lib/bridge";
import { duration, episodeName } from "@/lib/format";
import { cn } from "@/lib/utils";
import { Thumb } from "./Thumb";
import { Checkbox } from "./ui/checkbox";

type Props = {
  episode: Episode;
  have: boolean;
  selected: boolean;
  onToggle: (on: boolean, range: boolean) => void;
};

export function EpisodeRow({ episode, have, selected, onToggle }: Props) {
  // Umschalt+Klick wählt einen Bereich; die Taste steht nur am Klick, nicht an onCheckedChange.
  const range = useRef(false);
  const name = episodeName(episode);
  const right = have ? <span className="font-semibold text-ok">Downloaded</span> : duration(episode.dur);
  return (
    <label
      onClickCapture={(event) => {
        range.current = event.shiftKey;
      }}
      className={cn(
        "grid grid-cols-[24px_112px_minmax(0,1fr)] items-center gap-4 rounded-lg px-2 py-3 desk:grid-cols-[24px_176px_minmax(0,1fr)_auto]",
        have ? "cursor-default" : "cursor-pointer hover:bg-s1",
        selected && "bg-accent-soft hover:bg-accent-soft",
      )}
    >
      <Checkbox
        checked={selected}
        disabled={have}
        onCheckedChange={(state) => onToggle(state === true, range.current)}
        aria-label={`Select ${name}`}
      />
      <Thumb
        src={episode.img}
        page={episode.page}
        className={cn("aspect-video rounded-md", have && "opacity-55")}
      />
      <div className="min-w-0">
        <h3 className="font-semibold text-md [overflow-wrap:anywhere]">
          {episode.number != null && (
            <span className="mr-1.5 font-normal text-faint tabular-nums">{episode.number}</span>
          )}
          {name}
        </h3>
        {episode.desc && (
          <p className="mt-0.5 line-clamp-2 max-w-[70ch] text-desc text-mute">{episode.desc}</p>
        )}
        {/* Schmal fällt die rechte Spalte weg; Laufzeit bzw. „Vorhanden“ stehen dann hier. */}
        {right && <div className="mt-1 text-faint text-sm tabular-nums desk:hidden">{right}</div>}
      </div>
      <div className="hidden min-w-[72px] text-right text-faint text-sm tabular-nums desk:block">{right}</div>
    </label>
  );
}
