/**
 * Formulario de elemento: el borrador es todo strings (lo que se ve en los inputs) y se convierte
 * a lo que espera la API al guardar. Montos con parseMoney (sin floats), medidas con parseDecimal.
 */
import { decimalToInput, parseDecimal } from "@/lib/money";

import type { ItemDetail, ItemIn, ItemPatch } from "./api";

export interface TagDraft {
  colors: string[];
  styles: string[];
  themes: string[];
  tags: string[];
}

export interface ItemDraft {
  name: string;
  code: string;
  description: string;
  category_id: string | null;
  rental_price: string | null; // canónico ("25.00")
  rental_price_valid: boolean;
  replacement_cost: string | null;
  replacement_cost_valid: boolean;
  stock_quantity: string;
  track_units: boolean;
  size_label: string;
  material: string;
  weight_kg: string;
  length_cm: string;
  width_cm: string;
  height_cm: string;
  setup_minutes: string;
  notes: string;
  tags: TagDraft;
}

export const emptyDraft = (): ItemDraft => ({
  name: "",
  code: "",
  description: "",
  category_id: null,
  rental_price: null,
  rental_price_valid: true,
  replacement_cost: null,
  replacement_cost_valid: true,
  stock_quantity: "0",
  track_units: false,
  size_label: "",
  material: "",
  weight_kg: "",
  length_cm: "",
  width_cm: "",
  height_cm: "",
  setup_minutes: "",
  notes: "",
  tags: { colors: [], styles: [], themes: [], tags: [] },
});

export function draftFromItem(item: ItemDetail, locale: string): ItemDraft {
  return {
    name: item.name,
    code: item.code ?? "",
    description: item.description ?? "",
    category_id: item.category?.id ?? null,
    rental_price: item.rental_price,
    rental_price_valid: true,
    replacement_cost: item.replacement_cost,
    replacement_cost_valid: true,
    stock_quantity: String(item.stock_quantity),
    track_units: item.track_units,
    size_label: item.size_label ?? "",
    material: item.material ?? "",
    weight_kg: decimalToInput(item.weight_kg, locale),
    length_cm: decimalToInput(item.length_cm, locale),
    width_cm: decimalToInput(item.width_cm, locale),
    height_cm: decimalToInput(item.height_cm, locale),
    setup_minutes: item.setup_minutes === null ? "" : String(item.setup_minutes),
    notes: item.notes ?? "",
    tags: {
      colors: item.tags.colors.map((t) => t.name),
      styles: item.tags.styles.map((t) => t.name),
      themes: item.tags.themes.map((t) => t.name),
      tags: item.tags.tags.map((t) => t.name),
    },
  };
}

export type DraftErrors = Partial<Record<keyof ItemDraft, string>>;

const MEASURES = {
  weight_kg: { decimals: 2, int: 6 },
  length_cm: { decimals: 1, int: 7 },
  width_cm: { decimals: 1, int: 7 },
  height_cm: { decimals: 1, int: 7 },
} as const;

const text = (v: string) => (v.trim() ? v.trim() : null);
const int = (v: string) => (/^\d+$/.test(v.trim()) ? Number(v.trim()) : null);

/** Errores por campo (claves i18n). Vacío = se puede guardar. */
export function validateDraft(d: ItemDraft, locale: string): DraftErrors {
  const e: DraftErrors = {};
  if (!d.name.trim()) e.name = "validation.required";
  if (!d.rental_price_valid) e.rental_price = "validation.money";
  else if (!d.rental_price) e.rental_price = "validation.required";
  if (!d.replacement_cost_valid) e.replacement_cost = "validation.money";
  if (!d.track_units && (int(d.stock_quantity) === null || Number(d.stock_quantity) > 1_000_000)) {
    e.stock_quantity = "validation.whole_number";
  }
  if (d.setup_minutes.trim() && int(d.setup_minutes) === null) e.setup_minutes = "validation.whole_number";
  for (const [f, spec] of Object.entries(MEASURES) as [
    keyof typeof MEASURES,
    { decimals: number; int: number },
  ][]) {
    if (d[f].trim() && parseDecimal(d[f], locale, spec.decimals, spec.int) === null) {
      e[f] = spec.decimals === 1 ? "validation.one_decimal" : "validation.two_decimals";
    }
  }
  return e;
}

/** Borrador válido → cuerpo del POST. */
export function draftToCreate(d: ItemDraft, locale: string): ItemIn {
  const body: ItemIn = {
    name: d.name.trim(),
    code: text(d.code),
    description: text(d.description),
    category_id: d.category_id,
    rental_price: d.rental_price ?? "0.00",
    replacement_cost: d.replacement_cost,
    track_units: d.track_units,
    size_label: text(d.size_label),
    material: text(d.material),
    weight_kg: measure(d, "weight_kg", locale),
    length_cm: measure(d, "length_cm", locale),
    width_cm: measure(d, "width_cm", locale),
    height_cm: measure(d, "height_cm", locale),
    setup_minutes: d.setup_minutes.trim() ? int(d.setup_minutes) : null,
    notes: text(d.notes),
    tags: d.tags,
  };
  if (!d.track_units) body.stock_quantity = int(d.stock_quantity) ?? 0;
  return body;
}

function measure(d: ItemDraft, f: keyof typeof MEASURES, locale: string): string | null {
  const v = d[f].trim();
  return v ? parseDecimal(v, locale, MEASURES[f].decimals, MEASURES[f].int) : null;
}

/** Solo lo que cambió respecto de `base` (PATCH). */
export function draftToPatch(d: ItemDraft, base: ItemDraft, locale: string): ItemPatch {
  const next = draftToCreate(d, locale);
  const prev = draftToCreate(base, locale);
  const patch: Record<string, unknown> = {};
  for (const k of Object.keys(next) as (keyof ItemIn)[]) {
    if (k === "tags" || k === "stock_quantity") continue;
    if (JSON.stringify(next[k]) !== JSON.stringify(prev[k])) patch[k] = next[k];
  }
  const tags: Record<string, string[]> = {};
  for (const g of ["colors", "styles", "themes", "tags"] as const) {
    if (JSON.stringify(d.tags[g]) !== JSON.stringify(base.tags[g])) tags[g] = d.tags[g];
  }
  if (Object.keys(tags).length) patch.tags = tags;
  // Stock a mano: solo sin unidades (con unidades lo calcula el servidor).
  if (!d.track_units && (d.stock_quantity !== base.stock_quantity || base.track_units)) {
    patch.stock_quantity = int(d.stock_quantity) ?? 0;
  }
  return patch as ItemPatch;
}

export const sameDraft = (a: ItemDraft, b: ItemDraft) => JSON.stringify(a) === JSON.stringify(b);
