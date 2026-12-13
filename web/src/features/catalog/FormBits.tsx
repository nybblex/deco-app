import { useBlocker } from "@tanstack/react-router";
import { useEffect, useId, useRef, type ReactNode, type RefObject } from "react";
import { useTranslation } from "react-i18next";

import { ConfirmDialog } from "@/components/ConfirmDialog";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import { Textarea } from "@/components/ui/textarea";
import { cn } from "@/lib/utils";

import type { Warning } from "./api";

/** Sección de la ficha: título + contenido, en una tarjeta. */
export function Section({
  title,
  description,
  children,
  actions,
  id,
}: {
  title: string;
  description?: ReactNode;
  children: ReactNode;
  actions?: ReactNode;
  id?: string;
}) {
  const headingId = useId();
  return (
    <section
      id={id}
      aria-labelledby={headingId}
      className="flex flex-col gap-4 rounded-lg border border-border bg-surface p-4 shadow-sm sm:p-5"
    >
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <h2 id={headingId} className="text-xl font-semibold">
            {title}
          </h2>
          {description ? <p className="mt-1 text-sm text-muted-foreground">{description}</p> : null}
        </div>
        {actions}
      </div>
      {children}
    </section>
  );
}

export function TextAreaField({
  label,
  value,
  onChange,
  readOnly,
  hint,
  rows = 3,
}: {
  label: string;
  value: string;
  onChange: (v: string) => void;
  readOnly?: boolean;
  hint?: string;
  rows?: number;
}) {
  const id = useId();
  return (
    <div className="flex flex-col gap-1.5">
      <Label htmlFor={id}>{label}</Label>
      <Textarea
        id={id}
        rows={rows}
        value={value}
        readOnly={readOnly}
        aria-describedby={hint ? `${id}-hint` : undefined}
        onChange={(e) => onChange(e.target.value)}
      />
      {hint ? (
        <p id={`${id}-hint`} className="text-sm text-muted-foreground">
          {hint}
        </p>
      ) : null}
    </div>
  );
}

/** Avisos de la API (`warnings`): la operación se hizo igual, pero conviene revisar algo. */
export function Warnings({ warnings }: { warnings: Warning[] }) {
  if (!warnings.length) return null;
  return (
    <div className="flex flex-col gap-2">
      {warnings.map((w) => (
        <Alert key={w.code} variant="info" className="border border-border">
          {w.message}
        </Alert>
      ))}
    </div>
  );
}

/**
 * Barra de guardar: fija abajo en el celular (siempre a mano), al pie del formulario en desktop.
 */
export function SaveBar({
  dirty,
  saving,
  onSave,
  onDiscard,
  label,
  isNew,
}: {
  dirty: boolean;
  saving: boolean;
  onSave: () => void;
  onDiscard?: () => void;
  label?: string;
  /** Alta: el botón está siempre habilitado (valida al tocarlo) y no hay "Todo guardado". */
  isNew?: boolean;
}) {
  const { t } = useTranslation();
  return (
    <div
      className={cn(
        "sticky bottom-0 z-20 -mx-4 flex items-center justify-end gap-2 border-t border-border bg-surface/95 px-4 py-3 backdrop-blur sm:-mx-6 sm:px-6",
      )}
    >
      <span className="mr-auto text-sm text-muted-foreground" aria-live="polite">
        {saving
          ? t("common.saving")
          : dirty
            ? t("catalog.form.unsaved")
            : isNew
              ? ""
              : t("catalog.form.saved")}
      </span>
      {onDiscard && dirty ? (
        <Button type="button" variant="ghost" onClick={onDiscard} disabled={saving}>
          {t("catalog.form.discard")}
        </Button>
      ) : null}
      <Button type="button" onClick={onSave} disabled={saving || (!dirty && !isNew)}>
        {label ?? t("common.save")}
      </Button>
    </div>
  );
}

/** Aviso al salir con cambios sin guardar (navegación interna y cierre de pestaña). */
export function UnsavedGuard({ when, skip }: { when: boolean; skip?: RefObject<boolean> }) {
  const { t } = useTranslation();
  // Refs: el guardado navega en el mismo tick (sin re-render) y no tiene que preguntar.
  const whenRef = useRef(when);
  useEffect(() => {
    whenRef.current = when;
  }, [when]);
  const blocker = useBlocker({
    shouldBlockFn: ({ current, next }) =>
      whenRef.current && !skip?.current && current.pathname !== next.pathname,
    enableBeforeUnload: () => whenRef.current && !skip?.current,
    withResolver: true,
  });
  return (
    <ConfirmDialog
      open={blocker.status === "blocked"}
      onOpenChange={(o) => {
        if (!o) blocker.reset?.();
      }}
      title={t("catalog.form.leave_title")}
      description={t("catalog.form.leave_description")}
      confirmLabel={t("catalog.form.leave")}
      danger
      onConfirm={() => blocker.proceed?.()}
    />
  );
}

/** Ficha cargando (catálogo y reservas). */
export function FormSkeleton() {
  return (
    <div className="mx-auto flex max-w-3xl flex-col gap-4" aria-busy="true">
      <Skeleton className="h-10 w-2/3" />
      <Skeleton className="h-48 w-full" />
      <Skeleton className="h-64 w-full" />
    </div>
  );
}
