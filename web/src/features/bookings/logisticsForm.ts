/**
 * Formularios de Configuración › Reservas › Zonas y Recargos por horario (lógica pura, sin React).
 *
 * Las reglas son las del backend (docs/modules/bookings.md, "Logística"); acá se validan antes de
 * mandar para avisar en el formulario, pero la API decide (409 `bookings.zone_name_taken`,
 * `bookings.surcharge_overlap`).
 */
import { toCents } from "@/lib/money";

import {
  CONCEPTS,
  type LogisticsConcept,
  type Surcharge,
  type SurchargeIn,
  type Zone,
  type ZoneIn,
} from "./api";
import { isTime } from "./time";

export type Amounts = Record<LogisticsConcept, string | null>;
type Valid = Record<LogisticsConcept, boolean>;

const amounts = (pick: (c: LogisticsConcept) => string | null): Amounts =>
  Object.fromEntries(CONCEPTS.map((c) => [c, pick(c)])) as Amounts;
const allValid = (): Valid => Object.fromEntries(CONCEPTS.map((c) => [c, true])) as Valid;
/** Vacío = 0 (como el default de la API). */
const amount = (v: string | null) => v ?? "0.00";
const normName = (v: string) => v.trim().split(/\s+/).join(" ");

// --------------------------------------------------------------------------- zonas

export interface ZoneForm {
  name: string;
  prices: Amounts;
  valid: Valid;
  active: boolean;
}

export interface ZoneErrors {
  name?: "required" | "taken";
  prices: Partial<Record<LogisticsConcept, true>>;
}

export const zoneForm = (z?: Zone): ZoneForm => ({
  name: z?.name ?? "",
  prices: amounts((c) => (z ? z[`${c}_price`] : null)),
  valid: allValid(),
  active: z?.active ?? true,
});

/** Nombre obligatorio y único en el negocio (sin distinguir mayúsculas); precios ≥ 0 válidos. */
export function validateZone(f: ZoneForm, zones: Pick<Zone, "id" | "name">[], id?: string): ZoneErrors {
  const name = normName(f.name);
  const errors: ZoneErrors = { prices: {} };
  if (!name) errors.name = "required";
  else if (zones.some((z) => z.id !== id && z.name.toLowerCase() === name.toLowerCase()))
    errors.name = "taken";
  for (const c of CONCEPTS) {
    if (!f.valid[c] || (f.prices[c] !== null && toCents(amount(f.prices[c])) < 0n)) errors.prices[c] = true;
  }
  return errors;
}

export const zoneHasErrors = (e: ZoneErrors) => !!e.name || Object.keys(e.prices).length > 0;

export const zoneBody = (f: ZoneForm): ZoneIn => ({
  name: normName(f.name),
  active: f.active,
  transport_out_price: amount(f.prices.transport_out),
  transport_back_price: amount(f.prices.transport_back),
  setup_price: amount(f.prices.setup),
  teardown_price: amount(f.prices.teardown),
});

// ------------------------------------------------------------------------- franjas

export interface SurchargeForm {
  name: string;
  start: string;
  end: string;
  extras: Amounts;
  valid: Valid;
  active: boolean;
}

export interface SurchargeErrors {
  name?: "required";
  start?: "required";
  end?: "required";
  /** Inicio = fin. */
  range?: "empty";
  /** Se superpone con otra franja activa (su nombre). */
  overlap?: string;
  extras: Partial<Record<LogisticsConcept, true>>;
}

export const surchargeForm = (s?: Surcharge): SurchargeForm => ({
  name: s?.name ?? "",
  start: s?.start_time ?? "",
  end: s?.end_time ?? "",
  extras: amounts((c) => (s ? s[`${c}_extra`] : null)),
  valid: allValid(),
  active: s?.active ?? true,
});

const minutes = (hhmm: string) => Number(hhmm.slice(0, 2)) * 60 + Number(hhmm.slice(3, 5));
const DAY = 24 * 60;

/** La franja `[start, end)` como intervalos de minutos en [0, 1440); si start > end, cruza la medianoche. */
function segments(start: string, end: string): [number, number][] {
  const s = minutes(start);
  const e = minutes(end);
  if (s < e) return [[s, e]];
  return (
    [
      [s, DAY],
      [0, e],
    ] as [number, number][]
  ).filter(([a, b]) => a < b);
}

/** Dos franjas se superponen (tocarse en un borde no cuenta: 19:00–00:00 y 00:00–06:00 no). */
export function bandsOverlap(a: [string, string], b: [string, string]): boolean {
  return segments(...a).some(([a0, a1]) => segments(...b).some(([b0, b1]) => a0 < b1 && b0 < a1));
}

export const crossesMidnight = (start: string, end: string) => minutes(start) > minutes(end);

/** Validación local. La superposición se chequea contra las otras franjas activas. */
export function validateSurcharge(f: SurchargeForm, others: Surcharge[], id?: string): SurchargeErrors {
  const errors: SurchargeErrors = { extras: {} };
  if (!normName(f.name)) errors.name = "required";
  if (!isTime(f.start)) errors.start = "required";
  if (!isTime(f.end)) errors.end = "required";
  if (!errors.start && !errors.end) {
    if (f.start === f.end) errors.range = "empty";
    else if (f.active) {
      const hit = others.find(
        (o) => o.id !== id && o.active && bandsOverlap([f.start, f.end], [o.start_time, o.end_time]),
      );
      if (hit) errors.overlap = hit.name;
    }
  }
  for (const c of CONCEPTS) if (!f.valid[c]) errors.extras[c] = true;
  return errors;
}

export const surchargeHasErrors = (e: SurchargeErrors) =>
  !!(e.name || e.start || e.end || e.range || e.overlap) || Object.keys(e.extras).length > 0;

export const surchargeBody = (f: SurchargeForm): SurchargeIn => ({
  name: normName(f.name),
  start_time: f.start,
  end_time: f.end,
  active: f.active,
  transport_out_extra: amount(f.extras.transport_out),
  transport_back_extra: amount(f.extras.transport_back),
  setup_extra: amount(f.extras.setup),
  teardown_extra: amount(f.extras.teardown),
});

// ------------------------------------------------------------------ vencimiento y tiempos

export interface TimingErrors {
  quote_validity_days?: true;
  setup_duration_minutes?: true;
  teardown_duration_minutes?: true;
}

const intIn = (v: string, min: number, max: number) => /^\d+$/.test(v.trim()) && +v >= min && +v <= max;

/** Vencimiento 1–60 días; montaje y desmontaje 0–1440 minutos (enteros). */
export function validateTiming(v: { validity: string; setup: string; teardown: string }): TimingErrors {
  const e: TimingErrors = {};
  if (!intIn(v.validity, 1, 60)) e.quote_validity_days = true;
  if (!intIn(v.setup, 0, 1440)) e.setup_duration_minutes = true;
  if (!intIn(v.teardown, 0, 1440)) e.teardown_duration_minutes = true;
  return e;
}
