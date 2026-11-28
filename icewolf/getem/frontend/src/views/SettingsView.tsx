import { useMutation, useQueryClient } from "@tanstack/react-query";
import { CircleAlertIcon, LoaderCircleIcon } from "lucide-react";
import { type DragEvent, type ReactNode, useId, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";
import type { Route, Settings } from "@/lib/bridge";
import * as bridge from "@/lib/bridge";
import { tunnelText } from "@/lib/format";
import { refreshUsProviders, useSettings, useTunnel, useYtdlp } from "@/lib/queries";
import { cn } from "@/lib/utils";
import { YtdlpAction } from "./DownloadsView";

const FORMAT_HINTS: Record<string, string> = {
  MP4: "Plays on practically every device; subtitles are saved as .srt files next to it.",
  MKV: "Subtitles and audio tracks in one file; not every device plays it.",
};

/** Everything here is saved at once to config.json in the Getem folder. */
export function SettingsView() {
  const client = useQueryClient();
  const settings = useSettings();
  const saved = (data: Settings) => client.setQueryData(["settings"], data);
  const folder = useMutation({ mutationFn: bridge.chooseFolder, onSuccess: saved });
  const format = useMutation({ mutationFn: bridge.setFormat, onSuccess: saved });
  const quality = useMutation({ mutationFn: bridge.setQuality, onSuccess: saved });
  const current = settings.data;
  if (!current) return null;
  const audioOnly = current.format.startsWith("MP3");
  return (
    <div className="max-w-[760px] px-7 pt-2 pb-10">
      <h1 className="font-display font-semibold text-3xl leading-[1.15] tracking-[-0.015em]">Settings</h1>
      <p className="mt-1.5 text-mute">Changes apply at once and are saved in the Getem folder.</p>
      <div className="mt-8 flex flex-col gap-8">
        <Setting title="Download folder" hint="All downloads are saved here.">
          <p className="font-medium [overflow-wrap:anywhere]">{current.folder}</p>
          <div className="mt-3 flex flex-wrap gap-2">
            <Button onClick={() => folder.mutate()} disabled={folder.isPending}>
              Choose another folder
            </Button>
            <Button variant="ghost" onClick={() => void bridge.openFolder()}>
              Open folder
            </Button>
          </div>
        </Setting>
        <Setting
          title="Format"
          hint={audioOnly ? "Only the audio is downloaded." : FORMAT_HINTS[current.format]}
        >
          <ToggleGroup
            type="single"
            aria-label="Format"
            value={current.format}
            onValueChange={(value) => value && format.mutate(value)}
          >
            {current.formats.map((item) => (
              <ToggleGroupItem key={item} value={item}>
                {item}
              </ToggleGroupItem>
            ))}
          </ToggleGroup>
        </Setting>
        <Setting
          title="Quality"
          hint={
            audioOnly
              ? "No effect for audio only."
              : "At most this resolution; if it is not available, the next smaller one."
          }
        >
          <Select
            value={current.quality}
            onValueChange={(value) => quality.mutate(value)}
            disabled={audioOnly}
          >
            <SelectTrigger aria-label="Quality" className="min-w-44 justify-between">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {current.qualities.map((item) => (
                <SelectItem key={item} value={item}>
                  {item}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </Setting>
        <UsAccessSetting settings={current} onSaved={saved} />
        <YtdlpSetting />
      </div>
    </div>
  );
}

/** Switch for the US route: Tor without any account, or a WireGuard file of one's own (faster). */
function UsAccessSetting({ settings, onSaved }: { settings: Settings; onSaved: (data: Settings) => void }) {
  const tunnel = useTunnel(settings.tunnel);
  const switchId = useId();
  const picker = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);
  const [fileError, setFileError] = useState("");
  const client = useQueryClient();
  const done = (data: Settings) => {
    setFileError(data.wireguard_error ?? "");
    onSaved(data);
    refreshUsProviders(client);
  };
  const access = useMutation({ mutationFn: bridge.setUsAccess, onSuccess: done });
  const route = useMutation({ mutationFn: bridge.setUsRoute, onSuccess: done });
  const store = useMutation({ mutationFn: bridge.setWireguard, onSuccess: done });
  const remove = useMutation({ mutationFn: bridge.removeWireguard, onSuccess: done });
  const on = settings.us_access;
  const state = on ? tunnel?.state : "off";

  const takeFile = async (file: File | undefined) => {
    if (!file) return;
    if (file.size > 20_000) return setFileError("This is not a WireGuard file.");
    store.mutate(await file.text());
  };
  const drop = (event: DragEvent) => {
    event.preventDefault();
    setDragging(false);
    void takeFile(event.dataTransfer.files[0]);
  };

  return (
    <Setting
      title="Load via USA"
      hint="Needed for Tubi; Pluto TV also shows US series with it. ORF, ARD, ZDF and 3sat always connect directly."
    >
      {/* Schalter und Zustand in einer Zeile: der Zustand ist zugleich die Beschriftung. */}
      <div className="flex items-start gap-3">
        <Switch
          id={switchId}
          aria-label="Load via USA"
          checked={on}
          onCheckedChange={(value) => access.mutate(value)}
          disabled={access.isPending}
        />
        <label
          htmlFor={switchId}
          className={cn(
            "flex min-h-6 cursor-pointer items-center gap-2",
            state === "error" ? "text-warn" : state === "ready" ? "text-ink" : "text-mute",
          )}
          aria-live="polite"
        >
          {state === "starting" && (
            <LoaderCircleIcon className="size-4 motion-safe:animate-spin" aria-hidden />
          )}
          {state === "error" && <CircleAlertIcon className="size-4 shrink-0" strokeWidth={2} aria-hidden />}
          {state === "ready" && <span className="size-2 shrink-0 rounded-full bg-ok" aria-hidden />}
          <span>{tunnelText(tunnel, on)}</span>
        </label>
      </div>

      <div className="mt-5">
        <ToggleGroup
          type="single"
          aria-label="Route to the USA"
          value={settings.us_route}
          onValueChange={(value) => value && route.mutate(value as Route)}
        >
          <ToggleGroupItem value="tor">Tor</ToggleGroupItem>
          <ToggleGroupItem value="wireguard" disabled={!settings.wireguard}>
            WireGuard
          </ToggleGroupItem>
        </ToggleGroup>
        <p className="mt-2 text-mute text-sm">
          {settings.us_route === "tor"
            ? "Tor needs no account but is slow (about 1 MB/s), and providers sometimes block it."
            : "Your WireGuard file is usually much faster than Tor."}
        </p>
      </div>

      {/* Ablegen auf der ganzen Fläche; der Knopf öffnet die Dateiauswahl ohne Browser-Standardoptik. */}
      <section
        aria-label="Your own WireGuard file"
        onDragOver={(event) => {
          event.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={drop}
        className={cn(
          "mt-5 rounded-lg border border-line-2 border-dashed px-4 py-3.5 transition-colors",
          dragging && "border-accent bg-accent-soft",
        )}
      >
        <p className="font-medium">
          {settings.wireguard ? "Your own WireGuard file is stored" : "Your own WireGuard file (optional)"}
        </p>
        <p className="mt-0.5 text-mute text-sm">
          {settings.wireguard
            ? "Kept only in Getem's data. Do not share it: it contains a secret key."
            : "A .conf file with a US server, e.g. from Proton VPN or Mullvad. Drag it here or choose it."}
        </p>
        {fileError && (
          <p className="mt-2 flex items-center gap-2 text-sm text-warn" role="alert">
            <CircleAlertIcon className="size-4" strokeWidth={2} aria-hidden />
            {fileError}
          </p>
        )}
        <div className="mt-3 flex flex-wrap gap-2">
          <Button onClick={() => picker.current?.click()} disabled={store.isPending}>
            {store.isPending && <LoaderCircleIcon className="size-4 motion-safe:animate-spin" aria-hidden />}
            {settings.wireguard ? "Choose another file" : "Choose file"}
          </Button>
          {settings.wireguard && (
            <Button variant="ghost" onClick={() => remove.mutate()} disabled={remove.isPending}>
              Remove
            </Button>
          )}
        </div>
        <input
          ref={picker}
          type="file"
          accept=".conf,text/plain"
          className="hidden"
          tabIndex={-1}
          onChange={(event) => {
            void takeFile(event.target.files?.[0]);
            event.target.value = "";
          }}
        />
      </section>
    </Setting>
  );
}

function YtdlpSetting() {
  const status = useYtdlp();
  const text = !status
    ? "Checking …"
    : {
        checking: "Looking for a new version …",
        current: "Up to date.",
        available: `Version ${status.latest} is available.`,
        updating: `Updating to ${status.latest} …`,
        done: "Updated; the next download uses the new version.",
        failed: status.message,
        error: status.message,
      }[status.state];
  return (
    <Setting title="yt-dlp" hint="Downloads the videos. New versions often fix sites that stopped working.">
      <p className="tabular-nums">
        <span className="font-medium">
          {status?.installed ? `Version ${status.installed}` : "Version unknown"}
        </span>
        <span className="text-mute">. {text}</span>
      </p>
      <div className="mt-3 flex flex-wrap gap-2">
        {status && ["available", "failed", "error"].includes(status.state) ? (
          <YtdlpAction status={status} />
        ) : (
          <Button
            onClick={() => void bridge.checkYtdlp()}
            disabled={!status || status.state === "checking" || status.state === "updating"}
          >
            Check for update
          </Button>
        )}
      </div>
    </Setting>
  );
}

function Setting({ title, hint, children }: { title: string; hint?: string; children: ReactNode }) {
  return (
    <section className="grid gap-x-8 gap-y-3 desk:grid-cols-[200px_minmax(0,1fr)]">
      <div>
        <h2 className="font-semibold text-md">{title}</h2>
        {hint && <p className="mt-0.5 text-mute text-sm">{hint}</p>}
      </div>
      <div className="min-w-0">{children}</div>
    </section>
  );
}
