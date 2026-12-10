/**
 * Etiquetas en la console: la misma normalización que el backend (catalog/tags.py), para saber
 * antes de guardar si lo que escribió el usuario ya existe ("rósa" → "Rosa") o es nueva.
 */
import type { Tag } from "./api";

export const TAG_NAME_MAX = 60;

/** Espacios colapsados (como `clean_name` del backend). */
export const cleanTagName = (name: string) => name.split(/\s+/).filter(Boolean).join(" ");

/** Minúsculas, sin acentos y con los espacios colapsados (= `normalize` del backend). */
export function normalizeTag(name: string): string {
  return cleanTagName(name).toLowerCase().normalize("NFKD").replace(/\p{M}/gu, "");
}

export type TagChoice =
  | { kind: "existing"; name: string; tag: Tag }
  | { kind: "create"; name: string }
  | { kind: "selected"; name: string }
  | { kind: "invalid" };

/**
 * Qué hacer con lo escrito: usar una existente (si coincide normalizada), avisar que ya está
 * elegida, o crearla. `selected`: las que ya tiene el campo.
 */
export function resolveTagInput(input: string, existing: Tag[], selected: string[]): TagChoice {
  const name = cleanTagName(input);
  const norm = normalizeTag(name);
  if (!norm || name.length > TAG_NAME_MAX) return { kind: "invalid" };
  const already = selected.find((s) => normalizeTag(s) === norm);
  if (already) return { kind: "selected", name: already };
  const match = existing.find((t) => normalizeTag(t.name) === norm);
  if (match) return { kind: "existing", name: match.name, tag: match };
  return { kind: "create", name };
}
