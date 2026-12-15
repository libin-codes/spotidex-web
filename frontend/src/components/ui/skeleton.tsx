import * as React from "react";

import { cn } from "@/lib/utils";

function Skeleton({ className, ...props }: React.ComponentProps<"div">) {
  return (
    <div
      data-slot="skeleton"
      className={cn(
        "animate-pulse rounded-xl bg-foreground/[0.08] dark:bg-white/[0.09]",
        className
      )}
      {...props}
    />
  );
}

export { Skeleton };
