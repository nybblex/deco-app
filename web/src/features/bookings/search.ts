/**
 * Filtros de los listados y del calendario en la URL (search params): links compartibles y el
 * botón atrás vuelve al filtro anterior. Solo van los valores distintos del default.
 *
 *   /bookings?tab=confirmed&range=month&q=sofía&conflict=1&awaiting=1&sort=-number
 *   /bookings?range=custom&from=2026-12-01&to=2026-12-31
 *   /calendar?week=2026-12-14&cat=<id>&q=arco&quoted=1
 *   /customers?q=sofía
 */
import type { BookingFilters, BookingSort, BookingStatus } from "./api";
import { addDays, isDate, weekStart } from "./time";

export const TABS = ["active", "quoted", "confirmed", "draft", "completed", "cancelled"] as const;
export type Tab = (typeof TABS)[number];
export const TAB_STATUSES: Record<Tab, BookingStatus[]> = {
  active: ["quoted", "confirmed"],
  quoted: ["quoted"],
  confirmed: ["confirmed"],
  draft: ["draft"],
  completed: ["completed"],
  cancelled: ["cancelled"],
};

export const RANGES = ["week", "month", "next", "custom"] as const;
export type Range = (typeof RANGES)[number];

export const SORTS = ["event_start", "-number"] as const satisfies readonly BookingSort[];

export interface BookingSearch {
  tab?: Exclude<Tab, "active">;
  q?: string;
  range?: Range;
  from?: string;
  to?: string;
  conflict?: true;
  /** Cotizadas aceptadas por el cliente que esperan la seña. */
  awaiting?: true;
  sort?: "-number";
}

const str = (v: unknown) => (typeof v === "string" && v.trim() ? v.trim() : undefined);
const date = (v: unknown) => (typeof v === "string" && isDate(v) ? v : undefined);
const flag = (v: unknown) => (v === true || v === "1" || v === 1 ? (true as const) : undefined);

export function parseBookingSearch(s: Record<string, unknown>): BookingSearch {
  const tab = TABS.find((t) => t === s.tab && t !== "active") as BookingSearch["tab"];
  const range = RANGES.find((r) => r === s.range);
  return {
    tab,
    q: str(s.q),
    range,
    from: range === "custom" ? date(s.from) : undefined,
    to: range === "custom" ? date(s.to) : undefined,
    conflict: flag(s.conflict),
    awaiting: flag(s.awaiting),
    sort: s.sort === "-number" ? "-number" : undefined,
  };
}

/** Rango de fechas del filtro (días del negocio, `to` incluido) a partir de hoy. */
export function rangeDates(s: BookingSearch, today: string): { start?: string; end?: string } {
  switch (s.range) {
    case "week": {
      const mon = weekStart(today);
      return { start: mon, end: addDays(mon, 6) };
    }
    case "month": {
      const first = `${today.slice(0, 8)}01`;
      const next = new Date(`${first}T00:00:00Z`);
      next.setUTCMonth(next.getUTCMonth() + 1);
      return { start: first, end: addDays(next.toISOString().slice(0, 10), -1) };
    }
    case "next":
      return { start: today, end: addDays(today, 30) };
    case "custom":
      return { start: s.from, end: s.to };
    default:
      return {};
  }
}

/** URL → filtros de la API. Las fechas van como días: el backend las toma en la zona del negocio. */
export function bookingFilters(s: BookingSearch, today: string): BookingFilters {
  const { start, end } = rangeDates(s, today);
  return {
    status: TAB_STATUSES[s.tab ?? "active"],
    start,
    end,
    q: s.q,
    conflict: s.conflict,
    awaiting_deposit: s.awaiting,
    sort: s.sort ?? "event_start",
  };
}

export const hasBookingFilters = (s: BookingSearch) => Boolean(s.q || s.range || s.conflict || s.awaiting);

export function compact<T extends object>(s: T): T {
  return Object.fromEntries(Object.entries(s).filter(([, v]) => v !== undefined)) as T;
}

// ------------------------------------------------------------------------ calendario

export interface CalendarSearch {
  week?: string;
  cat?: string;
  q?: string;
  quoted?: true;
}

export function parseCalendarSearch(s: Record<string, unknown>): CalendarSearch {
  const week = date(s.week);
  return {
    week: week ? weekStart(week) : undefined,
    cat: typeof s.cat === "string" && /^[0-9a-f-]{36}$/i.test(s.cat) ? s.cat : undefined,
    q: str(s.q),
    quoted: flag(s.quoted),
  };
}

// --------------------------------------------------------------------------- nueva

export interface NewBookingSearch {
  /** Duplicar: id de la reserva de origen. */
  from?: string;
  /** Nueva cotización para un cliente. */
  customer?: string;
}

const uuid = (v: unknown) => (typeof v === "string" && /^[0-9a-f-]{36}$/i.test(v) ? v : undefined);

export function parseNewBookingSearch(s: Record<string, unknown>): NewBookingSearch {
  return { from: uuid(s.from), customer: uuid(s.customer) };
}

export interface CustomerSearch {
  q?: string;
}

export const parseCustomerSearch = (s: Record<string, unknown>): CustomerSearch => ({ q: str(s.q) });
