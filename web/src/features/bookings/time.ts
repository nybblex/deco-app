/**
 * Fechas y horas de las reservas **en la zona horaria del negocio**, nunca en la del navegador.
 *
 * Lo que el usuario carga es fecha + hora "de pared" del negocio ("2026-12-19" y "16:00" en El
 * Salvador); acá se convierte a un instante (ms) y a ISO 8601 con el offset del negocio
 * ("2026-12-19T16:00:00-06:00"), que es lo que recibe la API. Sin librerías: Intl con `timeZone`.
 */

/**
 * Tiempos del negocio (Configuración › Reservas): el montaje empieza `setupMinutes` antes del
 * evento y el retiro termina `teardownMinutes` después. Estos son los defaults del backend.
 */
export interface Durations {
  setupMinutes: number;
  teardownMinutes: number;
}
export const DEFAULT_DURATIONS: Durations = { setupMinutes: 120, teardownMinutes: 30 };

const MINUTE = 60_000;
const HOUR = 3_600_000;
const DAY = 24 * HOUR;

export interface LocalDateTime {
  /** "2026-12-19" */
  date: string;
  /** "16:00" */
  time: string;
}

const DATE_RE = /^(\d{4})-(\d{2})-(\d{2})$/;
const TIME_RE = /^([01]\d|2[0-3]):([0-5]\d)$/;

export const isDate = (v: string) => DATE_RE.test(v) && !Number.isNaN(Date.parse(`${v}T00:00:00Z`));
export const isTime = (v: string) => TIME_RE.test(v);

const pad = (n: number, len = 2) => String(Math.abs(n)).padStart(len, "0");

const partsFormatter = new Map<string, Intl.DateTimeFormat>();
function formatter(tz: string) {
  let f = partsFormatter.get(tz);
  if (!f) {
    f = new Intl.DateTimeFormat("en-US", {
      timeZone: tz,
      hourCycle: "h23",
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
    });
    partsFormatter.set(tz, f);
  }
  return f;
}

function wallParts(ms: number, tz: string) {
  const parts = formatter(tz).formatToParts(new Date(ms));
  const get = (type: Intl.DateTimeFormatPartTypes) => Number(parts.find((p) => p.type === type)?.value ?? 0);
  return {
    year: get("year"),
    month: get("month"),
    day: get("day"),
    hour: get("hour") % 24,
    minute: get("minute"),
    second: get("second"),
  };
}

/** Offset de `tz` en el instante `ms`, en minutos (El Salvador: -360). */
export function tzOffset(ms: number, tz: string): number {
  const p = wallParts(ms, tz);
  const asUtc = Date.UTC(p.year, p.month - 1, p.day, p.hour, p.minute, p.second);
  return Math.round((asUtc - Math.floor(ms / 1000) * 1000) / 60_000);
}

/** Fecha y hora de pared del negocio → instante. null si no son válidas. */
export function zonedToMs(date: string, time: string, tz: string): number | null {
  const d = DATE_RE.exec(date);
  const t = TIME_RE.exec(time);
  if (!d || !t || !isDate(date)) return null;
  const guess = Date.UTC(Number(d[1]), Number(d[2]) - 1, Number(d[3]), Number(t[1]), Number(t[2]));
  // Dos pasadas: el offset del instante buscado puede no ser el del "guess" (cambio de horario).
  const first = guess - tzOffset(guess, tz) * 60_000;
  const second = guess - tzOffset(first, tz) * 60_000;
  return second;
}

/** Instante → fecha y hora de pared del negocio. */
export function msToZoned(ms: number, tz: string): LocalDateTime {
  const p = wallParts(ms, tz);
  return { date: `${p.year}-${pad(p.month)}-${pad(p.day)}`, time: `${pad(p.hour)}:${pad(p.minute)}` };
}

export function isoToZoned(iso: string, tz: string): LocalDateTime {
  return msToZoned(Date.parse(iso), tz);
}

/** Instante → ISO 8601 con el offset del negocio ("2026-12-19T16:00:00-06:00"). */
export function msToIso(ms: number, tz: string): string {
  const { date, time } = msToZoned(ms, tz);
  const off = tzOffset(ms, tz);
  const sign = off < 0 ? "-" : "+";
  return `${date}T${time}:00${sign}${pad(Math.floor(Math.abs(off) / 60))}:${pad(Math.abs(off) % 60)}`;
}

/** "2026-12-19" + n días (calendario, sin zona). */
export function addDays(date: string, n: number): string {
  const d = new Date(`${date}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() + n);
  return d.toISOString().slice(0, 10);
}

/** Hoy en el negocio. */
export function todayIn(tz: string, now: number = Date.now()): string {
  return msToZoned(now, tz).date;
}

/** Lunes de la semana de `date`. */
export function weekStart(date: string): string {
  const dow = new Date(`${date}T00:00:00Z`).getUTCDay(); // 0 = domingo
  return addDays(date, -((dow + 6) % 7));
}

export function browserTimeZone(): string {
  return Intl.DateTimeFormat().resolvedOptions().timeZone;
}

/** ¿El navegador está en otra hora que el negocio? (Mariano en Argentina, el negocio en SV). */
export function zoneDiffers(
  tz: string,
  now: number = Date.now(),
  browserTz: string = browserTimeZone(),
): boolean {
  return tzOffset(now, tz) !== tzOffset(now, browserTz);
}

// ------------------------------------------------------------- ventana de la reserva

/** Lo que se carga en la ficha: fecha del evento, horas de inicio y fin, montaje y retiro. */
export interface WhenDraft {
  date: string;
  start: string;
  end: string;
  setup: LocalDateTime;
  pickup: LocalDateTime;
  /** true mientras el usuario no tocó el montaje (o el retiro): siguen al evento. */
  setupAuto: boolean;
  pickupAuto: boolean;
}

export const emptyWhen = (): WhenDraft => ({
  date: "",
  start: "",
  end: "",
  setup: { date: "", time: "" },
  pickup: { date: "", time: "" },
  setupAuto: true,
  pickupAuto: true,
});

/** Inicio y fin del evento. Si el fin es igual o anterior al inicio, termina al día siguiente. */
export function eventRange(date: string, start: string, end: string, tz: string) {
  const s = zonedToMs(date, start, tz);
  if (s === null) return null;
  let e = zonedToMs(date, end, tz);
  if (e === null) return null;
  if (e <= s) e = zonedToMs(addDays(date, 1), end, tz) ?? e + DAY;
  return { start: s, end: e };
}

/** Montaje y retiro por defecto, con los tiempos del negocio. */
export function defaultSetupPickup(
  eventStart: number,
  eventEnd: number,
  tz: string,
  d: Durations = DEFAULT_DURATIONS,
) {
  return {
    setup: msToZoned(eventStart - d.setupMinutes * MINUTE, tz),
    pickup: msToZoned(eventEnd + d.teardownMinutes * MINUTE, tz),
  };
}

/** Aplica un cambio y recalcula montaje y retiro si siguen en automático. */
export function updateWhen(
  prev: WhenDraft,
  patch: Partial<WhenDraft>,
  tz: string,
  durations: Durations = DEFAULT_DURATIONS,
): WhenDraft {
  const next = { ...prev, ...patch };
  if (patch.setup) next.setupAuto = false;
  if (patch.pickup) next.pickupAuto = false;
  const range = eventRange(next.date, next.start, next.end, tz);
  if (range && (next.setupAuto || next.pickupAuto)) {
    const d = defaultSetupPickup(range.start, range.end, tz, durations);
    if (next.setupAuto) next.setup = d.setup;
    if (next.pickupAuto) next.pickup = d.pickup;
  }
  return next;
}

export interface BookingWindow {
  setup_start: number;
  event_start: number;
  event_end: number;
  pickup_end: number;
}

export type WhenError = "incomplete" | "setup_after_start" | "pickup_before_end";

/** La ventana en instantes, o qué falta / qué está mal. */
export function resolveWindow(w: WhenDraft, tz: string): { window: BookingWindow } | { error: WhenError } {
  const range = eventRange(w.date, w.start, w.end, tz);
  const setup = zonedToMs(w.setup.date, w.setup.time, tz);
  const pickup = zonedToMs(w.pickup.date, w.pickup.time, tz);
  if (!range || setup === null || pickup === null) return { error: "incomplete" };
  if (setup > range.start) return { error: "setup_after_start" };
  if (pickup < range.end) return { error: "pickup_before_end" };
  return {
    window: { setup_start: setup, event_start: range.start, event_end: range.end, pickup_end: pickup },
  };
}

/** De la API (ISO) al borrador de la ficha. */
export function whenFromBooking(
  b: { setup_start: string; event_start: string; event_end: string; pickup_end: string },
  tz: string,
  d: Durations = DEFAULT_DURATIONS,
): WhenDraft {
  const start = isoToZoned(b.event_start, tz);
  const end = isoToZoned(b.event_end, tz);
  return {
    date: start.date,
    start: start.time,
    end: end.time,
    setup: isoToZoned(b.setup_start, tz),
    pickup: isoToZoned(b.pickup_end, tz),
    // Si coinciden con los defaults, siguen en automático al mover el evento.
    setupAuto: Date.parse(b.setup_start) === Date.parse(b.event_start) - d.setupMinutes * MINUTE,
    pickupAuto: Date.parse(b.pickup_end) === Date.parse(b.event_end) + d.teardownMinutes * MINUTE,
  };
}

export const HOUR_MS = HOUR;
export const DAY_MS = DAY;

/** 120 → { hours: 2, minutes: 0 } (para "2 h", "1 h 30 min", "45 min"). */
export function splitMinutes(total: number) {
  return { hours: Math.floor(total / 60), minutes: total % 60 };
}
