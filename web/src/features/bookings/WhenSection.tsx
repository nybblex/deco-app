import { useId } from "react";
import { useTranslation } from "react-i18next";

import { Field } from "@/components/Field";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Section } from "@/features/catalog/FormBits";
import { formatDateTime } from "@/lib/format";
import { cn } from "@/lib/utils";

import { ZoneNote } from "./Bits";
import {
  resolveWindow,
  splitMinutes,
  updateWhen,
  type Durations,
  type LocalDateTime,
  type WhenDraft,
  type WhenError,
} from "./time";
import { useBookings } from "./useBookings";

/** Título y fechas: evento (fecha, inicio y fin), montaje y retiro, en la hora del negocio. */
export function WhenSection({
  title,
  onTitle,
  when,
  onWhen,
  readOnly,
  submitted,
  durations,
}: {
  title: string;
  onTitle: (v: string) => void;
  when: WhenDraft;
  onWhen: (w: WhenDraft) => void;
  readOnly: boolean;
  submitted: boolean;
  /** Tiempos del negocio: el montaje y el retiro que se proponen. */
  durations: Durations;
}) {
  const { t } = useTranslation();
  const { tz } = useBookings();
  const set = (patch: Partial<WhenDraft>) => onWhen(updateWhen(when, patch, tz, durations));
  const duration = (total: number) => {
    const { hours, minutes } = splitMinutes(total);
    const p = { hours: String(hours), minutes: String(minutes) };
    if (!hours) return t("bookings.duration.minutes", p);
    return minutes ? t("bookings.duration.hours_minutes", p) : t("bookings.duration.hours", p);
  };
  const resolved = resolveWindow(when, tz);
  const error: WhenError | null = "error" in resolved ? resolved.error : null;
  const showError = error && (submitted || error !== "incomplete");

  return (
    <Section title={t("bookings.form.when")} actions={<ZoneNote />}>
      <Field
        label={t("bookings.form.title")}
        placeholder={t("bookings.form.title_placeholder")}
        value={title}
        maxLength={200}
        readOnly={readOnly}
        error={submitted && !title.trim() ? t("validation.required") : undefined}
        onChange={(e) => onTitle(e.target.value)}
      />
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
        <div className="col-span-2 sm:col-span-1">
          <Field
            label={t("bookings.form.event_date")}
            type="date"
            value={when.date}
            readOnly={readOnly}
            onChange={(e) => set({ date: e.target.value })}
          />
        </div>
        <Field
          label={t("bookings.form.event_start")}
          type="time"
          value={when.start}
          readOnly={readOnly}
          onChange={(e) => set({ start: e.target.value })}
        />
        <Field
          label={t("bookings.form.event_end")}
          type="time"
          value={when.end}
          readOnly={readOnly}
          onChange={(e) => set({ end: e.target.value })}
        />
      </div>
      <div className="grid gap-3 sm:grid-cols-2">
        <DateTimeField
          label={t("bookings.form.setup")}
          hint={
            when.setupAuto
              ? t("bookings.form.setup_hint", { duration: duration(durations.setupMinutes) })
              : undefined
          }
          value={when.setup}
          readOnly={readOnly}
          onChange={(v) => set({ setup: v })}
        />
        <DateTimeField
          label={t("bookings.form.pickup")}
          hint={
            when.pickupAuto
              ? t("bookings.form.pickup_hint", { duration: duration(durations.teardownMinutes) })
              : undefined
          }
          value={when.pickup}
          readOnly={readOnly}
          onChange={(v) => set({ pickup: v })}
        />
      </div>
      {showError ? (
        <p role="alert" className="text-sm text-danger">
          {t(`bookings.form.when_error.${error}`)}
        </p>
      ) : null}
      {"window" in resolved ? <Timeline window={resolved.window} /> : null}
    </Section>
  );
}

function DateTimeField({
  label,
  hint,
  value,
  onChange,
  readOnly,
}: {
  label: string;
  hint?: string;
  value: LocalDateTime;
  onChange: (v: LocalDateTime) => void;
  readOnly: boolean;
}) {
  const { t } = useTranslation();
  const id = useId();
  return (
    <fieldset className="flex flex-col gap-1.5">
      <legend className="mb-1.5 text-sm font-medium">{label}</legend>
      <div className="grid grid-cols-[1fr_7rem] gap-2">
        <Label htmlFor={`${id}-d`} className="sr-only">
          {t("bookings.form.date_of", { what: label })}
        </Label>
        <Input
          id={`${id}-d`}
          type="date"
          value={value.date}
          readOnly={readOnly}
          onChange={(e) => onChange({ ...value, date: e.target.value })}
        />
        <Label htmlFor={`${id}-t`} className="sr-only">
          {t("bookings.form.time_of", { what: label })}
        </Label>
        <Input
          id={`${id}-t`}
          type="time"
          value={value.time}
          readOnly={readOnly}
          onChange={(e) => onChange({ ...value, time: e.target.value })}
        />
      </div>
      {hint ? <p className="text-sm text-muted-foreground">{hint}</p> : null}
    </fieldset>
  );
}

/** Montaje → evento → retiro, proporcional a la duración. */
function Timeline({
  window: w,
}: {
  window: { setup_start: number; event_start: number; event_end: number; pickup_end: number };
}) {
  const { t } = useTranslation();
  const { locale, tz } = useBookings();
  const total = Math.max(w.pickup_end - w.setup_start, 1);
  const pct = (a: number, b: number) => `${Math.max(((b - a) / total) * 100, 6)}%`;
  const at = (ms: number) =>
    formatDateTime(new Date(ms), locale, tz, {
      weekday: "short",
      day: "numeric",
      hour: "numeric",
      minute: "2-digit",
    });
  const parts = [
    { key: "setup", from: w.setup_start, to: w.event_start, cls: "bg-accent text-accent-foreground" },
    { key: "event", from: w.event_start, to: w.event_end, cls: "bg-primary text-primary-foreground" },
    { key: "pickup", from: w.event_end, to: w.pickup_end, cls: "bg-accent text-accent-foreground" },
  ];
  return (
    <div className="flex flex-col gap-2" data-testid="timeline">
      <div className="flex h-8 overflow-hidden rounded-md text-xs font-medium" aria-hidden>
        {parts
          .filter((p) => p.to > p.from)
          .map((p) => (
            <div
              key={p.key}
              className={cn("flex items-center justify-center truncate px-1", p.cls)}
              style={{ width: pct(p.from, p.to) }}
            >
              {t(`bookings.timeline.${p.key}`)}
            </div>
          ))}
      </div>
      <ol className="grid gap-1 text-sm sm:grid-cols-3">
        <li>
          <span className="text-muted-foreground">{t("bookings.timeline.setup_from")}</span>{" "}
          {at(w.setup_start)}
        </li>
        <li>
          <span className="text-muted-foreground">{t("bookings.timeline.event_from")}</span>{" "}
          {at(w.event_start)} – {at(w.event_end)}
        </li>
        <li>
          <span className="text-muted-foreground">{t("bookings.timeline.pickup_until")}</span>{" "}
          {at(w.pickup_end)}
        </li>
      </ol>
    </div>
  );
}
