import { cva, type VariantProps } from "class-variance-authority";
import * as React from "react";

import { cn } from "@/lib/utils";

const alertVariants = cva("rounded-md px-3 py-2 text-sm", {
  variants: {
    variant: {
      danger: "bg-danger-muted text-danger-muted-foreground",
      success: "bg-success-muted text-success-muted-foreground",
      info: "bg-muted text-foreground",
      warning: "bg-warning-muted text-warning-muted-foreground",
    },
  },
  defaultVariants: { variant: "danger" },
});

export function Alert({
  className,
  variant,
  ...props
}: React.HTMLAttributes<HTMLDivElement> & VariantProps<typeof alertVariants>) {
  const role = variant === "danger" || variant === undefined ? "alert" : "status";
  return <div role={role} className={cn(alertVariants({ variant }), className)} {...props} />;
}
