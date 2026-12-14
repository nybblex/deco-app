/**
 * Lógica pura de las pantallas de reservas (sin React): totales en centavos, nivel de
 * disponibilidad, el resumen para WhatsApp, la agenda por día, los bloques del calendario, la
 * agrupación de la logística y el vencimiento de las cotizaciones.
 */
import { formatDateTime } from "@/lib/format";
import { formatMoney, fromCents, toCents } from "@/lib/money";

import { isLogistics, type BookingStatus, type CalendarItem, type Usage } from "./api";
import { addDays, DAY_MS, msToZoned, todayIn, zonedToMs } from "./time";

// ------------------------------------------------------------------------- totales

export interface TotalsInput {
  /** Líneas con precio con signo ("-10.00" = descuento) y cantidad. */
  lines: { unit_price: string; quantity: number }[];
  /** Porcentaje de seña ("50.00"). */
  depositPercent: string;
  /** Seña fijada a mano, o null (se calcula con el porcentaje). */
  depositAmount: string | null;
  /** Σ pagos − devoluciones (lo pagado según la API). */
  paid: string;
}

export interface Totals {
  subtotal: string;
  discount: string;
  total: string;
  deposit: string;
  paid: string;
  balance: string;
}

/** Igual que el backend: Σ positivas, Σ |negativas|, seña al centavo con redondeo hacia arriba en .5. */
export function computeTotals(input: TotalsInput): Totals {
  let subtotal = 0n;
  let discount = 0n;
  for (const l of input.lines) {
    const amount = toCents(l.unit_price) * BigInt(l.quantity);
    if (amount >= 0n) subtotal += amount;
    else discount -= amount;
  }
  const total = subtotal - discount;
  // porcentaje en centésimas (50.00 → 5000): total × 5000 / 10000, mitad hacia arriba
  const pct = toCents(input.depositPercent);
  const auto = total > 0n ? (total * pct + 5000n) / 10000n : 0n;
  const deposit = input.depositAmount !== null ? toCents(input.depositAmount) : auto;
  const paid = toCents(input.paid);
  return {
    subtotal: fromCents(subtotal),
    discount: fromCents(discount),
    total: fromCents(total),
    deposit: fromCents(deposit),
    paid: fromCents(paid),
    balance: fromCents(total - paid),
  };
}

// ------------------------------------------------------------------ disponibilidad

export type AvailabilityLevel = "ok" | "tight" | "none";

/**
 * ok: alcanza y no hay otras reservas usando ese elemento ("3 disponibles").
 * tight: alcanza, pero otras reservas ya usan parte ("1 de 3 disponible", ámbar).
 * none: no alcanza ("Sin stock: R-0008 usa 2", rojo).
 */
export function availabilityLevel(needed: number, available: number, stock: number): AvailabilityLevel {
  if (needed > available) return "none";
  return available < stock ? "tight" : "ok";
}

/** Las reservas que más usan (para "Sin stock: R-0008 usa 2, R-0011 usa 1"). */
export function topUsages(usages: Usage[], max = 2): Usage[] {
  return [...usages].sort((a, b) => b.quantity - a.quantity || a.number - b.number).slice(0, max);
}

// ------------------------------------------------------------------- estado

export const STATUS_VARIANT: Record<BookingStatus, "neutral" | "accent" | "success" | "danger" | "outline"> =
  {
    draft: "neutral",
    quoted: "accent",
    confirmed: "success",
    completed: "outline",
    cancelled: "danger",
  };

/** Link de WhatsApp: solo con un número en formato internacional (+503…); con `text`, el mensaje. */
export function whatsappUrl(phone: string | null | undefined, text?: string): string | null {
  if (!phone) return null;
  const digits = phone.replace(/\D/g, "");
  if (!phone.trim().startsWith("+") || digits.length < 8 || digits.length > 15) return null;
  return `https://wa.me/${digits}${text ? `?text=${encodeURIComponent(text)}` : ""}`;
}

// --------------------------------------------------------------- aceptación

export type AcceptanceState = "accepted" | "invalidated" | null;

/**
 * Aceptación del cliente: "accepted" si hay una vigente; "invalidated" si el cliente aceptó una
 * versión anterior de una cotizada que después cambió; si no, null.
 */
export function acceptanceState(b: {
  status: BookingStatus;
  accepted_at?: string | null;
  last_acceptance?: { quote_version: number } | null;
}): AcceptanceState {
  if (b.accepted_at) return "accepted";
  return b.status === "quoted" && b.last_acceptance ? "invalidated" : null;
}

// ------------------------------------------------------------- resumen (WhatsApp)

export interface SummaryInput {
  code: string;
  title: string;
  customer?: string | null;
  eventStart: string;
  eventEnd: string;
  venue?: string | null;
  zone?: string | null;
  lines: { kind: string; quantity: number; description: string; line_total: string }[];
  totals: { total: string; deposit: string; paid: string; balance: string };
  /** El link público de la cotización, si hay uno activo. */
  link?: string | null;
  currency: string;
  locale: string;
  timeZone: string;
  /** Textos (i18n): el componente pasa `t`. */
  t: (key: string, params?: Record<string, string>) => string;
}

/** Texto plano para pegar en WhatsApp: fecha, zona, elementos, logística, total, seña y saldo. */
export function buildSummary(s: SummaryInput): string {
  const money = (v: string) => formatMoney(v, s.currency, s.locale);
  const day = formatDateTime(s.eventStart, s.locale, s.timeZone, {
    weekday: "long",
    day: "numeric",
    month: "long",
    year: "numeric",
  });
  const hour = (iso: string) =>
    formatDateTime(iso, s.locale, s.timeZone, { hour: "numeric", minute: "2-digit" });
  const { manual, logistics } = groupLines(s.lines);
  const out = [
    `*${s.code} · ${s.title}*`,
    ...(s.customer ? [s.t("bookings.summary.customer", { name: s.customer })] : []),
    s.t("bookings.summary.when", { day, start: hour(s.eventStart), end: hour(s.eventEnd) }),
    ...(s.venue ? [s.t("bookings.summary.venue", { venue: s.venue })] : []),
    ...(s.zone ? [s.t("bookings.summary.zone", { zone: s.zone })] : []),
    "",
    ...manual.map((l) => `• ${l.quantity} × ${l.description} — ${money(l.line_total)}`),
    ...(logistics.length
      ? [
          "",
          s.t("bookings.summary.logistics"),
          ...logistics.map((l) => `• ${l.description} — ${money(l.line_total)}`),
        ]
      : []),
    "",
    s.t("bookings.summary.total", { amount: money(s.totals.total) }),
    s.t("bookings.summary.deposit", { amount: money(s.totals.deposit) }),
  ];
  if (toCents(s.totals.paid) !== 0n) out.push(s.t("bookings.summary.paid", { amount: money(s.totals.paid) }));
  out.push(s.t("bookings.summary.balance", { amount: money(s.totals.balance) }));
  if (s.link) out.push("", s.t("bookings.summary.link", { link: s.link }));
  return out.join("\n");
}

// ---------------------------------------------------------------- agenda (celular)

export interface AgendaEvent {
  booking_id: string;
  code: string;
  title: string;
  status: BookingStatus;
  customer: string;
  setup_start: string;
  event_start: string;
  pickup_end: string;
  items: { id: string; name: string; quantity: number }[];
}

export interface AgendaDay {
  /** "2026-12-19" en el negocio. */
  date: string;
  events: AgendaEvent[];
}

/**
 * Agenda de la semana: cada reserva en el día (del negocio) en que empieza su montaje, que es
 * cuando salen los elementos, con lo que lleva. Días sin eventos no aparecen.
 */
export function buildAgenda(items: CalendarItem[], weekStart: string, tz: string): AgendaDay[] {
  const events = new Map<string, AgendaEvent>();
  for (const row of items) {
    for (const b of row.blocks) {
      let e = events.get(b.booking_id);
      if (!e) {
        e = {
          booking_id: b.booking_id,
          code: b.code,
          title: b.title,
          status: b.status,
          customer: b.customer.name,
          setup_start: b.setup_start,
          event_start: b.event_start,
          pickup_end: b.pickup_end,
          items: [],
        };
        events.set(b.booking_id, e);
      }
      e.items.push({ id: row.item.id, name: row.item.name, quantity: b.quantity });
    }
  }
  const days = Array.from({ length: 7 }, (_, i) => addDays(weekStart, i));
  const byDay = new Map<string, AgendaEvent[]>(days.map((d) => [d, []]));
  for (const e of events.values()) {
    const day = msToZoned(Date.parse(e.setup_start), tz).date;
    byDay.get(day)?.push(e);
  }
  return days
    .map((date) => ({
      date,
      events: (byDay.get(date) ?? [])
        .map((e) => ({ ...e, items: [...e.items].sort((a, b) => a.name.localeCompare(b.name)) }))
        .sort(
          (a, b) => Date.parse(a.setup_start) - Date.parse(b.setup_start) || a.code.localeCompare(b.code),
        ),
    }))
    .filter((d) => d.events.length > 0);
}

// ------------------------------------------------------------ calendario semanal

export interface PlacedBlock {
  usage: Usage;
  /** Posición y ancho en la semana (0..1). */
  left: number;
  width: number;
  /** Fila dentro del elemento (bloques que se pisan van en filas distintas). */
  lane: number;
}

/** Ubica los bloques de un elemento en la semana (del montaje al retiro), en carriles sin pisarse. */
export function placeBlocks(usages: Usage[], weekStart: string, tz: string): PlacedBlock[] {
  const start = zonedToMs(weekStart, "00:00", tz) ?? 0;
  const end = zonedToMs(addDays(weekStart, 7), "00:00", tz) ?? start + 7 * DAY_MS;
  const span = end - start;
  const lanes: number[] = []; // fin del último bloque de cada carril
  return [...usages]
    .sort((a, b) => Date.parse(a.setup_start) - Date.parse(b.setup_start))
    .map((u) => {
      const a = Math.max(Date.parse(u.setup_start), start);
      const b = Math.min(Date.parse(u.pickup_end), end);
      let lane = lanes.findIndex((last) => last <= a);
      if (lane === -1) lane = lanes.length;
      lanes[lane] = b;
      return { usage: u, left: (a - start) / span, width: Math.max((b - a) / span, 0.02), lane };
    });
}

/** Uso confirmado de un elemento cada día de la semana (pico simultáneo dentro del día). */
export function dailyUsage(usages: Usage[], weekStart: string, tz: string): number[] {
  return Array.from({ length: 7 }, (_, i) => {
    const day = addDays(weekStart, i);
    const ds = zonedToMs(day, "00:00", tz) ?? 0;
    const de = zonedToMs(addDays(day, 1), "00:00", tz) ?? ds + DAY_MS;
    const events: [number, number][] = [];
    for (const u of usages) {
      if (u.status !== "confirmed") continue;
      const a = Math.max(Date.parse(u.setup_start), ds);
      const b = Math.min(Date.parse(u.pickup_end), de);
      if (a < b) events.push([a, u.quantity], [b, -u.quantity]);
    }
    events.sort((x, y) => x[0] - y[0] || x[1] - y[1]);
    let run = 0;
    let best = 0;
    for (const [, d] of events) {
      run += d;
      best = Math.max(best, run);
    }
    return best;
  });
}

// ------------------------------------------------------------------ logística

/** Separa las líneas de logística (van agrupadas bajo "Logística") del resto, sin cambiar su orden. */
export function groupLines<T extends { kind: string }>(lines: T[]): { manual: T[]; logistics: T[] } {
  return {
    manual: lines.filter((l) => !isLogistics(l.kind)),
    logistics: lines.filter((l) => isLogistics(l.kind)),
  };
}

// ------------------------------------------------------- vencimiento de la cotización

export type ExpiryLevel = "ok" | "soon" | "expired";

/**
 * Vencimiento de una cotizada, en el día del negocio: "soon" (ámbar) si vence hoy o mañana,
 * "expired" (rojo) si ya pasó.
 */
export function quoteExpiry(iso: string, tz: string, now: number = Date.now()): ExpiryLevel {
  const at = Date.parse(iso);
  if (now > at) return "expired";
  const today = todayIn(tz, now);
  const day = msToZoned(at, tz).date;
  return day === today || day === addDays(today, 1) ? "soon" : "ok";
}
