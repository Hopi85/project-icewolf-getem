import { Switch as SwitchPrimitive } from "radix-ui";
import type * as React from "react";
import { cn } from "@/lib/utils";

/** On/off for one setting; Radix handles keyboard (Space) and the switch role. */
function Switch({ className, ...props }: React.ComponentProps<typeof SwitchPrimitive.Root>) {
  return (
    <SwitchPrimitive.Root
      data-slot="switch"
      className={cn(
        "inline-flex h-6 w-10 shrink-0 cursor-pointer items-center rounded-full border-[1.5px] border-faint p-0.5 transition-colors",
        "data-[state=checked]:border-accent data-[state=checked]:bg-accent",
        "disabled:cursor-default disabled:opacity-40",
        className,
      )}
      {...props}
    >
      <SwitchPrimitive.Thumb
        className={cn(
          "block size-4 rounded-full bg-faint transition-transform motion-reduce:transition-none",
          "data-[state=checked]:translate-x-4 data-[state=checked]:bg-on-accent",
        )}
      />
    </SwitchPrimitive.Root>
  );
}

export { Switch };
