/**
 * Borrador de la ficha de reserva (estado local del formulario) y su traducción a la API.
 *
 * - Las líneas de elemento o pack que ya existen viajan con su `id`: conservan el precio
 *   congelado y la copia de los componentes del pack (ver docs/modules/bookings.md).
 * - Las líneas nuevas toman el precio del catálogo al guardar (el que se ve es de referencia).
 * - El descuento se carga en positivo y se manda negativo (línea libre con `discount`).
 */
import { toCents } from "@/lib/money";

import type { BookingDetail, BookingIn, BookingPatch, LineIn } from "./api";
import { emptyWhen, msToIso, type BookingWindow, type WhenDraft, whenFromBooking } from "./time";

export type CustomKind = "freight" | "setup" | "discount" | "other";

export interface LineDraft {
  /** Clave estable en la lista (el id de la línea, o uno local para las nuevas). */
  key: string;
  /** Línea existente en el servidor. */
  id?: string;
  kind: "item" | "pack" | "custom";
  /** Elemento o pack. */
  ref?: {
    id: string;
    name: string;
    code: string | null;
    status: "active" | "archived";
    cover?: string | null;
  };
  description: string;
  quantity: string;
  /** Precio unitario canónico, siempre positivo en el formulario ("25.00"). */
  price: string | null;
  priceValid: boolean;
  /** Línea libre de descuento: se manda negativa. */
  discount: boolean;
  /** Precio de hoy en el catálogo (para "hoy vale $X"). */
  catalogPrice?: string | null;
  /** Pack: la copia de sus componentes (existente) o null si es nueva (se usan los actuales). */
  components?: { item_id: string; name: string; quantity: number }[] | null;
}

export interface CustomerPick {
  id: string;
  name: string;
  phone: string | null;
}

export interface BookingDraft {
  customer: CustomerPick | null;
  title: string;
  when: WhenDraft;
  venue_address: string;
  venue_notes: string;
  notes: string;
  lines: LineDraft[];
  depositMode: "percent" | "amount";
  depositPercent: string;
  depositAmount: string | null;
  depositValid: boolean;
}

let seq = 0;
export const newKey = () => `new-${++seq}`;

export function emptyDraft(depositPercent = "50.00"): BookingDraft {
  return {
    customer: null,
    title: "",
    when: emptyWhen(),
    venue_address: "",
    venue_notes: "",
    notes: "",
    lines: [],
    depositMode: "percent",
    depositPercent,
    depositAmount: null,
    depositValid: true,
  };
}

const abs = (v: string) => (v.startsWith("-") ? v.slice(1) : v);

export function draftFromBooking(b: BookingDetail, tz: string): BookingDraft {
  return {
    customer: { id: b.customer.id, name: b.customer.name, phone: b.customer.phone },
    title: b.title,
    when: whenFromBooking(b, tz),
    venue_address: b.venue_address ?? "",
    venue_notes: b.venue_notes ?? "",
    notes: b.notes ?? "",
    lines: b.lines.map((l) => {
      const ref = l.item ?? l.pack;
      return {
        key: l.id,
        id: l.id,
        kind: l.kind,
        ref: ref ? { id: ref.id, name: ref.name, code: ref.code, status: ref.status } : undefined,
        description: l.description,
        quantity: String(l.quantity),
        price: abs(l.unit_price),
        priceValid: true,
        discount: l.kind === "custom" && l.unit_price.startsWith("-"),
        catalogPrice: l.catalog_price,
        components:
          l.kind === "pack"
            ? l.components.map((c) => ({ item_id: c.item.id, name: c.item.name, quantity: c.quantity }))
            : null,
      };
    }),
    depositMode: b.deposit_manual ? "amount" : "percent",
    depositPercent: b.deposit_percent,
    depositAmount: b.deposit_manual ? b.deposit_amount : null,
    depositValid: true,
  };
}

/**
 * Duplicar: mismo cliente, título, lugar y elementos (como líneas nuevas: a precios de hoy), sin
 * fechas ni pagos. Lo archivado no se copia (no se puede agregar a una reserva).
 */
export function draftFromDuplicate(
  b: BookingDetail,
  depositPercent: string,
): { draft: BookingDraft; skipped: string[] } {
  const skipped: string[] = [];
  const lines: LineDraft[] = [];
  for (const l of b.lines) {
    const ref = l.item ?? l.pack;
    if (ref && ref.status !== "active") {
      skipped.push(ref.name);
      continue;
    }
    lines.push({
      key: newKey(),
      kind: l.kind,
      ref: ref ? { id: ref.id, name: ref.name, code: ref.code, status: ref.status } : undefined,
      description: l.description,
      quantity: String(l.quantity),
      price: ref ? (l.catalog_price ?? abs(l.unit_price)) : abs(l.unit_price),
      priceValid: true,
      discount: l.kind === "custom" && l.unit_price.startsWith("-"),
      catalogPrice: l.catalog_price,
      components: null,
    });
  }
  return {
    draft: {
      ...emptyDraft(depositPercent),
      customer: { id: b.customer.id, name: b.customer.name, phone: b.customer.phone },
      title: b.title,
      venue_address: b.venue_address ?? "",
      venue_notes: b.venue_notes ?? "",
      notes: b.notes ?? "",
      lines,
    },
    skipped,
  };
}

export const qty = (v: string) =>
  /^\d+$/.test(v) && Number(v) >= 1 && Number(v) <= 100_000 ? Number(v) : null;

/** Precio con signo de una línea ("-10.00" para un descuento). */
export const signedPrice = (l: LineDraft) => {
  const p = l.price ?? "0.00";
  return l.discount && toCents(p) !== 0n ? `-${p}` : p;
};

export function lineToApi(l: LineDraft): LineIn {
  const quantity = qty(l.quantity) ?? 1;
  const description = l.description.trim() || null;
  if (l.id) {
    return l.kind === "custom"
      ? { id: l.id, quantity, description, unit_price: signedPrice(l) }
      : { id: l.id, quantity, description };
  }
  if (l.kind === "item") return { kind: "item", item_id: l.ref?.id, quantity, description };
  if (l.kind === "pack") return { kind: "pack", pack_id: l.ref?.id, quantity, description };
  return { kind: "custom", description, quantity, unit_price: signedPrice(l) };
}

function windowIso(w: BookingWindow, tz: string) {
  return {
    setup_start: msToIso(w.setup_start, tz),
    event_start: msToIso(w.event_start, tz),
    event_end: msToIso(w.event_end, tz),
    pickup_end: msToIso(w.pickup_end, tz),
  };
}

const opt = (v: string) => v.trim() || null;

export function createBody(d: BookingDraft, w: BookingWindow, tz: string): BookingIn {
  return {
    customer_id: d.customer?.id,
    title: d.title.trim(),
    ...windowIso(w, tz),
    venue_address: opt(d.venue_address),
    venue_notes: opt(d.venue_notes),
    notes: opt(d.notes),
    deposit_percent: d.depositPercent,
    deposit_amount: d.depositMode === "amount" ? d.depositAmount : null,
    lines: d.lines.map(lineToApi),
  };
}

/** Lo que cambió entre `base` y `d` (PATCH). Solo `force` = nada (ver `patchChanged`). */
export function patchBody(base: BookingDraft, d: BookingDraft, w: BookingWindow, tz: string): BookingPatch {
  const out: BookingPatch = { force: false };
  if (d.customer && d.customer.id !== base.customer?.id) out.customer_id = d.customer.id;
  if (d.title.trim() !== base.title) out.title = d.title.trim();
  if (JSON.stringify(d.when) !== JSON.stringify(base.when)) Object.assign(out, windowIso(w, tz));
  for (const k of ["venue_address", "venue_notes", "notes"] as const) {
    if (d[k] !== base[k]) out[k] = opt(d[k]);
  }
  if (d.depositPercent !== base.depositPercent) out.deposit_percent = d.depositPercent;
  if (
    d.depositMode === "amount" &&
    (base.depositMode !== "amount" || d.depositAmount !== base.depositAmount)
  ) {
    out.deposit_amount = d.depositAmount;
  }
  if (d.depositMode === "percent" && base.depositMode === "amount") out.deposit_amount = null;
  return out;
}

export const linesChanged = (base: BookingDraft, d: BookingDraft) =>
  JSON.stringify(d.lines.map(lineToApi)) !== JSON.stringify(base.lines.map(lineToApi));

/**
 * Cuánto necesita la reserva de cada elemento (todas las líneas): las de elemento directo y los
 * componentes de los packs (la copia, o los actuales que trae `/availability` si es nueva).
 */
export function neededByItem(
  lines: LineDraft[],
  currentPacks: Map<string, { item_id: string; quantity: number }[]>,
): Map<string, number> {
  const out = new Map<string, number>();
  const add = (id: string, n: number) => out.set(id, (out.get(id) ?? 0) + n);
  for (const l of lines) {
    const q = qty(l.quantity) ?? 0;
    if (l.kind === "item" && l.ref) add(l.ref.id, q);
    if (l.kind === "pack" && l.ref) {
      for (const c of l.components ?? currentPacks.get(l.ref.id) ?? []) add(c.item_id, q * c.quantity);
    }
  }
  return out;
}

export const patchChanged = (p: BookingPatch) => Object.keys(p).some((k) => k !== "force");
