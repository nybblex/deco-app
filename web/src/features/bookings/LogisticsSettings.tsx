import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowDown, ArrowUp, Pencil, Plus, Trash2 } from "lucide-react";
import { useState, type FormEvent, type ReactNode } from "react";
import { useTranslation } from "react-i18next";

import { ApiError } from "@/api/client";
import { ConfirmDialog } from "@/components/ConfirmDialog";
import { ErrorMessage } from "@/components/ErrorMessage";
import { Field } from "@/components/Field";
import { MoneyInput } from "@/components/MoneyInput";
import { useToast } from "@/components/toast";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { Skeleton } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { formatMoney } from "@/lib/money";

import {
  bookingKeys,
  CONCEPTS,
  createSurcharge,
  createZone,
  deleteSurcharge,
  deleteZone,
  invalidateBookings,
  reorderZones,
  SURCHARGE_OVERLAP,
  surchargesQuery,
  updateSurcharge,
  updateZone,
  zonesQuery,
  type LogisticsConcept,
  type Surcharge,
  type Zone,
} from "./api";
import {
  crossesMidnight,
  surchargeBody,
  surchargeForm,
  surchargeHasErrors,
  validateSurcharge,
  validateZone,
  zoneBody,
  zoneForm,
  zoneHasErrors,
  type Amounts,
  type SurchargeForm,
  type ZoneForm,
} from "./logisticsForm";

interface Fmt {
  slug: string;
  currency: string;
  locale: string;
}

/** "Ida $25 · Montaje $40 · ..." (solo los conceptos con monto). */
function AmountsLine({ values, fmt }: { values: Record<LogisticsConcept, string>; fmt: Fmt }) {
  const { t } = useTranslation();
  const parts = CONCEPTS.filter((c) => Number(values[c]) > 0).map(
    (c) => `${t(`bookings.concept.${c}`)} ${formatMoney(values[c], fmt.currency, fmt.locale)}`,
  );
  return (
    <p className="text-sm text-muted-foreground tabular-nums">
      {parts.length ? parts.join(" · ") : t("bookings.zones.no_amounts")}
    </p>
  );
}

/** Los cuatro montos (precio de la zona o extra de la franja), con su validación. */
function AmountFields({
  label,
  values,
  errors,
  fmt,
  onChange,
}: {
  label: (c: LogisticsConcept) => string;
  values: Amounts;
  errors: Partial<Record<LogisticsConcept, true>>;
  fmt: Fmt;
  onChange: (c: LogisticsConcept, value: string | null, valid: boolean) => void;
}) {
  const { t } = useTranslation();
  return (
    <div className="grid grid-cols-2 gap-3">
      {CONCEPTS.map((c) => (
        <MoneyInput
          key={c}
          label={label(c)}
          value={values[c]}
          currency={fmt.currency}
          locale={fmt.locale}
          error={errors[c] ? t("validation.money") : undefined}
          onChange={({ value, valid }) => onChange(c, value, valid)}
        />
      ))}
    </div>
  );
}

function ActiveSwitch({ checked, onChange }: { checked: boolean; onChange: (v: boolean) => void }) {
  const { t } = useTranslation();
  return (
    <label className="flex items-center justify-between gap-3 text-sm">
      <span className="font-medium">{t("bookings.zones.active")}</span>
      <Switch checked={checked} onCheckedChange={onChange} aria-label={t("bookings.zones.active")} />
    </label>
  );
}

function Sheet({
  open,
  onOpenChange,
  title,
  description,
  children,
}: {
  open: boolean;
  onOpenChange: (o: boolean) => void;
  title: string;
  description?: string;
  children: ReactNode;
}) {
  const { t } = useTranslation();
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent closeLabel={t("common.close")} className="max-h-[85dvh] overflow-y-auto">
        <DialogTitle>{title}</DialogTitle>
        {description ? <DialogDescription className="mt-1">{description}</DialogDescription> : null}
        <div className="mt-4">{children}</div>
      </DialogContent>
    </Dialog>
  );
}

// ============================================================================ zonas

/** Configuración › Reservas › Zonas (MANAGE): lista ordenable con los cuatro precios. */
export function ZonesCard(fmt: Fmt) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const toast = useToast();
  const zones = useQuery(zonesQuery(fmt.slug));
  const [editing, setEditing] = useState<Zone | "new" | null>(null);
  const [deleting, setDeleting] = useState<Zone | null>(null);
  const refresh = () => invalidateBookings(qc, fmt.slug);

  const reorder = useMutation({
    mutationFn: (ids: string[]) => reorderZones(fmt.slug, ids),
    onSuccess: (rows) => qc.setQueryData(bookingKeys.zones(fmt.slug), rows),
    onError: () => void refresh(),
  });
  const toggle = useMutation({
    mutationFn: (z: Zone) => updateZone(fmt.slug, z.id, { active: !z.active }),
    onSuccess: (z) => {
      toast(t(z.active ? "bookings.zones.activated" : "bookings.zones.deactivated", { name: z.name }));
      void refresh();
    },
  });
  const remove = useMutation({
    mutationFn: (z: Zone) => deleteZone(fmt.slug, z.id),
    onSuccess: () => {
      setDeleting(null);
      toast(t("bookings.zones.deleted"));
      void refresh();
    },
  });
  const rows = zones.data ?? [];
  const move = (i: number, d: -1 | 1) => {
    const ids = rows.map((z) => z.id);
    const [x] = ids.splice(i, 1);
    if (x) ids.splice(i + d, 0, x);
    reorder.mutate(ids);
  };

  return (
    <Card data-testid="zones-card">
      <CardHeader className="flex-row flex-wrap items-start justify-between gap-2">
        <div>
          <CardTitle>{t("bookings.zones.title")}</CardTitle>
          <p className="mt-1 text-sm text-muted-foreground">{t("bookings.zones.description")}</p>
        </div>
        <Button type="button" size="sm" onClick={() => setEditing("new")}>
          <Plus aria-hidden />
          {t("bookings.zones.new")}
        </Button>
      </CardHeader>
      <CardContent className="flex flex-col gap-2">
        {zones.isPending ? <Skeleton className="h-24 w-full" /> : null}
        {zones.data && !rows.length ? (
          <p className="text-sm text-muted-foreground">{t("bookings.zones.empty")}</p>
        ) : null}
        <ul className="flex flex-col gap-2">
          {rows.map((z, i) => (
            <li
              key={z.id}
              className="flex flex-col gap-2 rounded-md border border-border p-3 sm:flex-row sm:items-center"
              data-testid="zone-row"
            >
              <div className="min-w-0 flex-1">
                <p className="flex flex-wrap items-center gap-2 font-medium">
                  {z.name}
                  {z.active ? null : <Badge>{t("bookings.zones.inactive")}</Badge>}
                </p>
                <AmountsLine
                  fmt={fmt}
                  values={{
                    transport_out: z.transport_out_price,
                    transport_back: z.transport_back_price,
                    setup: z.setup_price,
                    teardown: z.teardown_price,
                  }}
                />
              </div>
              <div className="-my-1 flex items-center justify-end">
                <Button
                  type="button"
                  variant="ghost"
                  size="icon"
                  aria-label={t("bookings.lines.up", { name: z.name })}
                  disabled={i === 0 || reorder.isPending}
                  onClick={() => move(i, -1)}
                >
                  <ArrowUp aria-hidden />
                </Button>
                <Button
                  type="button"
                  variant="ghost"
                  size="icon"
                  aria-label={t("bookings.lines.down", { name: z.name })}
                  disabled={i === rows.length - 1 || reorder.isPending}
                  onClick={() => move(i, 1)}
                >
                  <ArrowDown aria-hidden />
                </Button>
                <Switch
                  checked={z.active}
                  disabled={toggle.isPending}
                  onCheckedChange={() => toggle.mutate(z)}
                  aria-label={t("bookings.zones.active_of", { name: z.name })}
                />
                <Button
                  type="button"
                  variant="ghost"
                  size="icon"
                  aria-label={t("bookings.zones.edit", { name: z.name })}
                  onClick={() => setEditing(z)}
                >
                  <Pencil aria-hidden />
                </Button>
                <Button
                  type="button"
                  variant="ghost"
                  size="icon"
                  aria-label={t("bookings.zones.delete", { name: z.name })}
                  title={z.in_use ? t("bookings.zones.in_use") : undefined}
                  disabled={z.in_use}
                  onClick={() => setDeleting(z)}
                >
                  <Trash2 aria-hidden />
                </Button>
              </div>
            </li>
          ))}
        </ul>
        {rows.some((z) => z.in_use) ? (
          <p className="text-xs text-muted-foreground">{t("bookings.zones.in_use")}</p>
        ) : null}
        <ErrorMessage error={reorder.error ?? toggle.error} />
      </CardContent>
      <Sheet
        open={!!editing}
        onOpenChange={(o) => !o && setEditing(null)}
        title={editing === "new" ? t("bookings.zones.new") : t("bookings.zones.edit_title")}
      >
        {editing ? (
          <ZoneFormView
            key={editing === "new" ? "new" : editing.id}
            fmt={fmt}
            zone={editing === "new" ? undefined : editing}
            zones={rows}
            onDone={() => {
              setEditing(null);
              void refresh();
            }}
          />
        ) : null}
      </Sheet>
      <ConfirmDialog
        open={!!deleting}
        onOpenChange={(o) => !o && setDeleting(null)}
        title={t("bookings.zones.delete_title", { name: deleting?.name ?? "" })}
        confirmLabel={t("bookings.zones.delete_confirm")}
        danger
        pending={remove.isPending}
        error={remove.error}
        onConfirm={() => deleting && remove.mutate(deleting)}
      />
    </Card>
  );
}

function ZoneFormView({
  fmt,
  zone,
  zones,
  onDone,
}: {
  fmt: Fmt;
  zone?: Zone;
  zones: Zone[];
  onDone: () => void;
}) {
  const { t } = useTranslation();
  const toast = useToast();
  const [form, setForm] = useState<ZoneForm>(() => zoneForm(zone));
  const [submitted, setSubmitted] = useState(false);
  const errors = validateZone(form, zones, zone?.id);
  const save = useMutation({
    mutationFn: () =>
      zone ? updateZone(fmt.slug, zone.id, zoneBody(form)) : createZone(fmt.slug, zoneBody(form)),
    onSuccess: (z) => {
      toast(t("bookings.zones.saved", { name: z.name }));
      onDone();
    },
  });
  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    setSubmitted(true);
    if (!zoneHasErrors(errors)) save.mutate();
  };
  const show = submitted || form.name !== (zone?.name ?? "");
  return (
    <form className="flex flex-col gap-4" onSubmit={onSubmit} noValidate data-testid="zone-form">
      <Field
        label={t("bookings.zones.name")}
        value={form.name}
        maxLength={200}
        placeholder={t("bookings.zones.name_placeholder")}
        error={show && errors.name ? t(`bookings.zones.name_${errors.name}`) : undefined}
        onChange={(e) => setForm((f) => ({ ...f, name: e.target.value }))}
      />
      <AmountFields
        fmt={fmt}
        label={(c) => t(`bookings.concept.${c}`)}
        values={form.prices}
        errors={errors.prices}
        onChange={(c, value, valid) =>
          setForm((f) => ({ ...f, prices: { ...f.prices, [c]: value }, valid: { ...f.valid, [c]: valid } }))
        }
      />
      <ActiveSwitch checked={form.active} onChange={(active) => setForm((f) => ({ ...f, active }))} />
      <ErrorMessage error={save.error} />
      <Button type="submit" className="self-end" disabled={save.isPending}>
        {save.isPending ? t("common.saving") : t("common.save")}
      </Button>
    </form>
  );
}

// ========================================================================= recargos

/** Configuración › Reservas › Recargos por horario (MANAGE): franjas con un extra por concepto. */
export function SurchargesCard(fmt: Fmt) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const toast = useToast();
  const bands = useQuery(surchargesQuery(fmt.slug));
  const [editing, setEditing] = useState<Surcharge | "new" | null>(null);
  const [deleting, setDeleting] = useState<Surcharge | null>(null);
  const refresh = () => invalidateBookings(qc, fmt.slug);
  const remove = useMutation({
    mutationFn: (s: Surcharge) => deleteSurcharge(fmt.slug, s.id),
    onSuccess: () => {
      setDeleting(null);
      toast(t("bookings.surcharges.deleted"));
      void refresh();
    },
  });
  const rows = bands.data ?? [];
  return (
    <Card data-testid="surcharges-card">
      <CardHeader className="flex-row flex-wrap items-start justify-between gap-2">
        <div>
          <CardTitle>{t("bookings.surcharges.title")}</CardTitle>
          <p className="mt-1 text-sm text-muted-foreground">{t("bookings.surcharges.description")}</p>
        </div>
        <Button type="button" size="sm" onClick={() => setEditing("new")}>
          <Plus aria-hidden />
          {t("bookings.surcharges.new")}
        </Button>
      </CardHeader>
      <CardContent className="flex flex-col gap-2">
        {bands.isPending ? <Skeleton className="h-24 w-full" /> : null}
        {bands.data && !rows.length ? (
          <p className="text-sm text-muted-foreground">{t("bookings.surcharges.empty")}</p>
        ) : null}
        <ul className="flex flex-col gap-2">
          {rows.map((s) => (
            <li
              key={s.id}
              className="flex flex-col gap-2 rounded-md border border-border p-3 sm:flex-row sm:items-center"
              data-testid="surcharge-row"
            >
              <div className="min-w-0 flex-1">
                <p className="flex flex-wrap items-center gap-2 font-medium">
                  {s.name}
                  <span className="text-muted-foreground tabular-nums">
                    {t("bookings.surcharges.range", { start: s.start_time, end: s.end_time })}
                  </span>
                  {s.active ? null : <Badge>{t("bookings.zones.inactive")}</Badge>}
                </p>
                <AmountsLine
                  fmt={fmt}
                  values={{
                    transport_out: s.transport_out_extra,
                    transport_back: s.transport_back_extra,
                    setup: s.setup_extra,
                    teardown: s.teardown_extra,
                  }}
                />
              </div>
              <div className="-my-1 flex items-center justify-end">
                <Button
                  type="button"
                  variant="ghost"
                  size="icon"
                  aria-label={t("bookings.zones.edit", { name: s.name })}
                  onClick={() => setEditing(s)}
                >
                  <Pencil aria-hidden />
                </Button>
                <Button
                  type="button"
                  variant="ghost"
                  size="icon"
                  aria-label={t("bookings.zones.delete", { name: s.name })}
                  onClick={() => setDeleting(s)}
                >
                  <Trash2 aria-hidden />
                </Button>
              </div>
            </li>
          ))}
        </ul>
      </CardContent>
      <Sheet
        open={!!editing}
        onOpenChange={(o) => !o && setEditing(null)}
        title={editing === "new" ? t("bookings.surcharges.new") : t("bookings.surcharges.edit_title")}
        description={t("bookings.surcharges.form_hint")}
      >
        {editing ? (
          <SurchargeFormView
            key={editing === "new" ? "new" : editing.id}
            fmt={fmt}
            band={editing === "new" ? undefined : editing}
            others={rows}
            onDone={() => {
              setEditing(null);
              void refresh();
            }}
          />
        ) : null}
      </Sheet>
      <ConfirmDialog
        open={!!deleting}
        onOpenChange={(o) => !o && setDeleting(null)}
        title={t("bookings.surcharges.delete_title", { name: deleting?.name ?? "" })}
        description={t("bookings.surcharges.delete_description")}
        confirmLabel={t("bookings.zones.delete_confirm")}
        danger
        pending={remove.isPending}
        error={remove.error}
        onConfirm={() => deleting && remove.mutate(deleting)}
      />
    </Card>
  );
}

function SurchargeFormView({
  fmt,
  band,
  others,
  onDone,
}: {
  fmt: Fmt;
  band?: Surcharge;
  others: Surcharge[];
  onDone: () => void;
}) {
  const { t } = useTranslation();
  const toast = useToast();
  const [form, setForm] = useState<SurchargeForm>(() => surchargeForm(band));
  const [submitted, setSubmitted] = useState(false);
  const errors = validateSurcharge(form, others, band?.id);
  const save = useMutation({
    mutationFn: () =>
      band
        ? updateSurcharge(fmt.slug, band.id, surchargeBody(form))
        : createSurcharge(fmt.slug, surchargeBody(form)),
    onSuccess: (s) => {
      toast(t("bookings.surcharges.saved", { name: s.name }));
      onDone();
    },
  });
  // La superposición la decide la API (otra persona pudo cargar una franja): su 409 va al formulario.
  const serverOverlap =
    save.error instanceof ApiError && save.error.code === SURCHARGE_OVERLAP ? save.error.message : null;
  const rangeError =
    errors.range === "empty"
      ? t("bookings.surcharges.range_empty")
      : errors.overlap
        ? t("bookings.surcharges.overlap", { name: errors.overlap })
        : serverOverlap;
  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    setSubmitted(true);
    if (!surchargeHasErrors(errors)) save.mutate();
  };
  return (
    <form className="flex flex-col gap-4" onSubmit={onSubmit} noValidate data-testid="surcharge-form">
      <Field
        label={t("bookings.surcharges.name")}
        value={form.name}
        maxLength={200}
        placeholder={t("bookings.surcharges.name_placeholder")}
        error={submitted && errors.name ? t("validation.required") : undefined}
        onChange={(e) => setForm((f) => ({ ...f, name: e.target.value }))}
      />
      <div className="grid grid-cols-2 gap-3">
        <Field
          label={t("bookings.surcharges.start")}
          type="time"
          value={form.start}
          error={submitted && errors.start ? t("validation.required") : undefined}
          onChange={(e) => setForm((f) => ({ ...f, start: e.target.value }))}
        />
        <Field
          label={t("bookings.surcharges.end")}
          type="time"
          value={form.end}
          error={submitted && errors.end ? t("validation.required") : undefined}
          onChange={(e) => setForm((f) => ({ ...f, end: e.target.value }))}
        />
      </div>
      {rangeError ? (
        <p role="alert" className="text-sm text-danger" data-testid="surcharge-range-error">
          {rangeError}
        </p>
      ) : !errors.start && !errors.end && crossesMidnight(form.start, form.end) ? (
        <p className="text-sm text-muted-foreground">{t("bookings.surcharges.crosses_midnight")}</p>
      ) : null}
      <AmountFields
        fmt={fmt}
        label={(c) => t(`bookings.concept.${c}`)}
        values={form.extras}
        errors={errors.extras}
        onChange={(c, value, valid) =>
          setForm((f) => ({ ...f, extras: { ...f.extras, [c]: value }, valid: { ...f.valid, [c]: valid } }))
        }
      />
      <ActiveSwitch checked={form.active} onChange={(active) => setForm((f) => ({ ...f, active }))} />
      <ErrorMessage error={serverOverlap ? null : save.error} />
      <Button type="submit" className="self-end" disabled={save.isPending}>
        {save.isPending ? t("common.saving") : t("common.save")}
      </Button>
    </form>
  );
}
