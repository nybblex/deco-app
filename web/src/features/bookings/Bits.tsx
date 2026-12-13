import { Link } from "@tanstack/react-router";
import { Clock, TriangleAlert } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { Badge } from "@/components/ui/badge";
import { formatDateTime } from "@/lib/format";
import { cn } from "@/lib/utils";

import type { BookingStatus, Usage } from "./api";
import {
  STATUS_VARIANT,
  availabilityLevel,
  quoteExpiry,
  topUsages,
  type AvailabilityLevel,
  type ExpiryLevel,
} from "./logic";
import { msToZoned } from "./time";
import { useBookings } from "./useBookings";

export function StatusBadge({ status }: { status: BookingStatus }) {
  const { t } = useTranslation();
  return (
    <Badge variant={STATUS_VARIANT[status]} data-status={status}>
      {t(`bookings.status.${status}`)}
    </Badge>
  );
}

const EXPIRY_VARIANT: Record<ExpiryLevel, "outline" | "warning" | "danger"> = {
  ok: "outline",
  soon: "warning",
  expired: "danger",
};

/** "Vence el 16/12" de una cotizada: ámbar si vence hoy o mañana, rojo si ya venció. */
export function ExpiryBadge({ expiresAt }: { expiresAt: string }) {
  const { t } = useTranslation();
  const { tz, locale } = useBookings();
  const [now] = useState(() => Date.now());
  const level = quoteExpiry(expiresAt, tz, now);
  const date = formatDateTime(expiresAt, locale, tz, { day: "2-digit", month: "2-digit" });
  return (
    <Badge variant={EXPIRY_VARIANT[level]} data-testid="quote-expiry" data-level={level}>
      {t(level === "expired" ? "bookings.expiry.expired" : "bookings.expiry.expires", { date })}
    </Badge>
  );
}

/** "Horario de El Salvador": solo si el navegador está en otra hora que el negocio. */
export function ZoneNote({ className }: { className?: string }) {
  const { t } = useTranslation();
  const { otherZone, place } = useBookings();
  if (!otherZone) return null;
  return (
    <span className={cn("inline-flex items-center gap-1 text-xs text-muted-foreground", className)}>
      <Clock className="size-3 shrink-0" aria-hidden />
      {t("bookings.time.zone_note", { place })}
    </span>
  );
}

/** Íconito de conflicto de stock (listados). */
export function ConflictIcon() {
  const { t } = useTranslation();
  return (
    <span className="inline-flex items-center text-danger" title={t("bookings.conflict")}>
      <TriangleAlert className="size-4" aria-hidden />
      <span className="sr-only">{t("bookings.conflict")}</span>
    </span>
  );
}

const LEVEL_VARIANT: Record<AvailabilityLevel, "success" | "warning" | "danger"> = {
  ok: "success",
  tight: "warning",
  none: "danger",
};

/**
 * "3 disponibles" (verde), "1 de 3 disponible" (ámbar: otras reservas usan parte) o
 * "Sin stock: R-0008 usa 2" (rojo, con link a la reserva).
 */
export function AvailabilityBadge({
  needed,
  available,
  stock,
  usages,
  name,
}: {
  needed: number;
  available: number;
  stock: number;
  usages: Usage[];
  /** Para el texto accesible en los packs ("Arco: 1 de 3 disponible"). */
  name?: string;
}) {
  const { t } = useTranslation();
  const { slug } = useBookings();
  const level = availabilityLevel(needed, available, stock);
  const free = Math.max(available, 0);
  const text =
    level === "ok"
      ? t("bookings.availability.ok", { count: free })
      : level === "tight"
        ? t("bookings.availability.tight", { count: free, stock })
        : t("bookings.availability.none");
  return (
    <span className="inline-flex flex-wrap items-center gap-1" data-level={level} data-testid="availability">
      <Badge variant={LEVEL_VARIANT[level]}>
        {name ? `${name}: ` : ""}
        {text}
      </Badge>
      {level === "none"
        ? topUsages(usages).map((u) => (
            <Link
              key={u.booking_id}
              to="/$slug/bookings/$bookingId"
              params={{ slug, bookingId: u.booking_id }}
              className="text-xs text-danger underline underline-offset-2"
            >
              {t("bookings.availability.used_by", { code: u.code, count: u.quantity })}
            </Link>
          ))
        : null}
    </span>
  );
}

/**
 * Fecha y horas en la zona del negocio: "sáb 19 dic · 16:00 – 23:00"; si el fin cae otro día,
 * también su fecha ("jue 17 dic · 07:00 – vie 18 dic · 20:00").
 */
export function EventWhen({ start, end, className }: { start: string; end?: string; className?: string }) {
  const { locale, tz } = useBookings();
  const day = (iso: string) => formatDateTime(iso, locale, tz, DAY);
  const hour = (iso: string) => formatDateTime(iso, locale, tz, HOUR);
  const sameDay = end ? msToZoned(Date.parse(end), tz).date === msToZoned(Date.parse(start), tz).date : true;
  return (
    <span className={cn("tabular-nums", className)}>
      {day(start)} · {hour(start)}
      {end ? (sameDay ? ` – ${hour(end)}` : ` – ${day(end)} · ${hour(end)}`) : ""}
    </span>
  );
}

const DAY: Intl.DateTimeFormatOptions = { weekday: "short", day: "numeric", month: "short" };
const HOUR: Intl.DateTimeFormatOptions = { hour: "numeric", minute: "2-digit" };
