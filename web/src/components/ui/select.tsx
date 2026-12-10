import * as React from "react";

import { cn } from "@/lib/utils";

/** Select nativo con el estilo de los inputs: accesible y cómodo en el celular. */
export const Select = React.forwardRef<HTMLSelectElement, React.SelectHTMLAttributes<HTMLSelectElement>>(
  ({ className, ...props }, ref) => (
    <select
      ref={ref}
      className={cn(
        "flex min-h-11 w-full rounded-md border border-input bg-surface px-3 py-2 text-base text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none disabled:opacity-50 sm:text-sm",
        className,
      )}
      {...props}
    />
  ),
);
Select.displayName = "Select";
