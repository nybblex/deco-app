import { CheckCircle2, X, XCircle } from "lucide-react";
import { useCallback, useMemo, useRef, useState, type ReactNode } from "react";
import { useTranslation } from "react-i18next";

import { cn } from "@/lib/utils";

import { ToastContext, type ToastFn, type ToastVariant } from "./toast";

interface Toast {
  id: number;
  message: string;
  variant: ToastVariant;
}

/** Avisos breves ("Se actualizaron 4 elementos"), anunciados a lectores de pantalla. */
export function ToastProvider({ children, duration = 4000 }: { children: ReactNode; duration?: number }) {
  const { t } = useTranslation();
  const [toasts, setToasts] = useState<Toast[]>([]);
  const seq = useRef(0);
  const dismiss = useCallback((id: number) => setToasts((ts) => ts.filter((x) => x.id !== id)), []);
  const toast = useCallback<ToastFn>(
    (message, variant = "success") => {
      const id = ++seq.current;
      setToasts((ts) => [...ts.slice(-2), { id, message, variant }]);
      setTimeout(() => dismiss(id), duration);
    },
    [dismiss, duration],
  );
  const value = useMemo(() => toast, [toast]);
  return (
    <ToastContext.Provider value={value}>
      {children}
      <div
        aria-live="polite"
        role="status"
        className="pointer-events-none fixed inset-x-0 top-3 z-[60] flex flex-col items-center gap-2 px-3"
      >
        {toasts.map((x) => (
          <div
            key={x.id}
            className={cn(
              "pointer-events-auto flex w-full max-w-sm items-center gap-2 rounded-md border px-3 py-2 text-sm shadow-md",
              x.variant === "success"
                ? "border-border bg-success-muted text-success-muted-foreground"
                : "border-border bg-danger-muted text-danger-muted-foreground",
            )}
          >
            {x.variant === "success" ? (
              <CheckCircle2 className="size-4 shrink-0" aria-hidden />
            ) : (
              <XCircle className="size-4 shrink-0" aria-hidden />
            )}
            <span className="flex-1">{x.message}</span>
            <button
              type="button"
              onClick={() => dismiss(x.id)}
              aria-label={t("common.close")}
              className="rounded-sm p-1 focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
            >
              <X className="size-4" aria-hidden />
            </button>
          </div>
        ))}
      </div>
    </ToastContext.Provider>
  );
}
