import type * as React from "react";
import { cn } from "@/lib/utils";

/** Tastenhinweis; "onLight" für helle Hauptknöpfe. */
function Kbd({ className, onLight, ...props }: React.ComponentProps<"kbd"> & { onLight?: boolean }) {
  return (
    <kbd
      className={cn(
        "whitespace-nowrap rounded-[5px] border px-1.5 py-px font-sans font-normal text-sm",
        onLight ? "border-on-accent/25 text-on-accent/75" : "border-line-2 text-faint",
        className,
      )}
      {...props}
    />
  );
}

export { Kbd };
