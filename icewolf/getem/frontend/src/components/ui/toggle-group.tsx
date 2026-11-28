import { ToggleGroup as ToggleGroupPrimitive } from "radix-ui";
import type * as React from "react";
import { cn } from "@/lib/utils";

// Segment-Umschalter (".seg" der Vorlage): äußerer Radius 8 px − 2 px Innenabstand = 6 px innen.
function ToggleGroup({ className, ...props }: React.ComponentProps<typeof ToggleGroupPrimitive.Root>) {
  return (
    <ToggleGroupPrimitive.Root
      data-slot="toggle-group"
      className={cn("inline-flex flex-wrap gap-0.5 rounded-md border border-line bg-s1 p-0.5", className)}
      {...props}
    />
  );
}

function ToggleGroupItem({ className, ...props }: React.ComponentProps<typeof ToggleGroupPrimitive.Item>) {
  return (
    <ToggleGroupPrimitive.Item
      data-slot="toggle-group-item"
      className={cn(
        "h-[30px] cursor-pointer rounded-[6px] px-3 font-semibold text-mute tabular-nums transition-colors hover:text-ink",
        "data-[state=on]:bg-s3 data-[state=on]:text-ink",
        className,
      )}
      {...props}
    />
  );
}

export { ToggleGroup, ToggleGroupItem };
