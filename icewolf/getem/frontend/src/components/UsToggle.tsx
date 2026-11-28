import { useMutation, useQueryClient } from "@tanstack/react-query";
import { CircleAlertIcon, GlobeIcon, LoaderCircleIcon } from "lucide-react";
import { useId } from "react";
import { Switch } from "@/components/ui/switch";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import * as bridge from "@/lib/bridge";
import { tunnelText } from "@/lib/format";
import { refreshUsProviders, useSettings, useTunnel } from "@/lib/queries";
import { cn } from "@/lib/utils";

/** The US route at a glance next to the search field: switch it from any view; details stay in the settings. */
export function UsToggle() {
  const client = useQueryClient();
  const settings = useSettings();
  const tunnel = useTunnel(settings.data?.tunnel);
  const id = useId();
  const access = useMutation({
    mutationFn: bridge.setUsAccess,
    onSuccess: (data) => {
      client.setQueryData(["settings"], data);
      refreshUsProviders(client);
    },
  });
  if (!settings.data) return null;
  const on = settings.data.us_access;
  const state = on ? tunnel?.state : "off";
  const text = tunnelText(tunnel, on);

  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <div
          className={cn(
            // Schmal ohne eigene Fläche, damit das Suchfeld genug Platz behält.
            "flex h-10 flex-none items-center gap-2 rounded-lg px-1 transition-colors",
            "desk:gap-2.5 desk:border desk:bg-s1 desk:px-3",
            state === "error" && "desk:border-warn/50",
          )}
        >
          <label htmlFor={id} className="flex cursor-pointer items-center gap-2 font-medium">
            <span className="grid size-4 place-items-center" aria-hidden>
              {state === "starting" ? (
                <LoaderCircleIcon className="size-4 text-mute motion-safe:animate-spin" />
              ) : state === "error" ? (
                <CircleAlertIcon className="size-4 text-warn" strokeWidth={2} />
              ) : (
                <GlobeIcon
                  className={cn("size-4", state === "ready" ? "text-ok" : "text-mute")}
                  strokeWidth={2}
                />
              )}
            </span>
            {/* Schmal ist neben Feld und Bereichsknöpfen kein Platz für das Wort; die Weltkugel bleibt. */}
            <span className={cn("hidden desk:inline", state === "ready" ? "text-ink" : "text-mute")}>
              USA <span className="font-normal text-mute">· needed for Tubi</span>
            </span>
          </label>
          <Switch
            id={id}
            aria-label="Load via USA"
            aria-describedby={`${id}-status`}
            checked={on}
            onCheckedChange={(value) => access.mutate(value)}
            disabled={access.isPending}
          />
          <span id={`${id}-status`} className="sr-only" aria-live="polite">
            {text}
          </span>
        </div>
      </TooltipTrigger>
      <TooltipContent side="bottom">{text}</TooltipContent>
    </Tooltip>
  );
}
