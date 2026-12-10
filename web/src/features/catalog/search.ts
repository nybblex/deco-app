/**
 * Filtros, búsqueda, orden y página de los listados en la URL (search params de TanStack Router):
 * así un link se puede compartir y el botón atrás vuelve al filtro anterior.
 *
 *   /catalog?q=esfera&cat=<id>&tags=<id>&tags=<id>&mode=all&status=archived&units=1&sort=-rental_price&page=2
 *
 * Solo van a la URL los valores distintos del default (la URL limpia es el listado completo).
 * `page` = cuántas páginas de "Cargar más" hay abiertas.
 */
import type { ItemFilters, PackFilters } from "./api";

export const ITEM_SORTS = [
  "name",
  "-updated_at",
  "rental_price",
  "-rental_price",
  "stock_quantity",
  "-stock_quantity",
] as const satisfies readonly NonNullable<ItemFilters["sort"]>[];
const ALL_SORTS: readonly string[] = [
  "name",
  "-name",
  "updated_at",
  "-updated_at",
  "rental_price",
  "-rental_price",
  "stock_quantity",
  "-stock_quantity",
];
const STATUSES = ["active", "archived", "all"] as const;

export interface ItemSearch {
  q?: string;
  cat?: string;
  tags?: string[];
  mode?: "all";
  status?: "archived" | "all";
  units?: true;
  sort?: NonNullable<ItemFilters["sort"]>;
  page?: number;
}

export type PackSearch = Pick<ItemSearch, "q" | "tags" | "mode" | "status" | "page">;

const str = (v: unknown) => (typeof v === "string" && v.trim() ? v.trim() : undefined);
const uuidish = (v: unknown) => (typeof v === "string" && /^[0-9a-f-]{36}$/i.test(v) ? v : undefined);

function list(v: unknown): string[] | undefined {
  const arr = (Array.isArray(v) ? v : v === undefined ? [] : [v])
    .map(uuidish)
    .filter((x): x is string => !!x);
  return arr.length ? [...new Set(arr)].slice(0, 50) : undefined;
}

function page(v: unknown): number | undefined {
  const n = typeof v === "number" ? v : typeof v === "string" ? Number(v) : NaN;
  return Number.isInteger(n) && n > 1 ? Math.min(n, 50) : undefined;
}

function status(v: unknown): ItemSearch["status"] {
  return v === "archived" || v === "all" ? v : undefined;
}

/** search params crudos → filtros válidos (lo que no se entiende se descarta). */
export function parseItemSearch(search: Record<string, unknown>): ItemSearch {
  const sort = typeof search.sort === "string" && ALL_SORTS.includes(search.sort) ? search.sort : undefined;
  return {
    q: str(search.q),
    cat: uuidish(search.cat),
    tags: list(search.tags),
    mode: search.mode === "all" ? "all" : undefined,
    status: status(search.status),
    units: search.units === true || search.units === "1" || search.units === 1 ? true : undefined,
    sort: sort && sort !== "name" ? (sort as ItemSearch["sort"]) : undefined,
    page: page(search.page),
  };
}

export function parsePackSearch(search: Record<string, unknown>): PackSearch {
  const s = parseItemSearch(search);
  return { q: s.q, tags: s.tags, mode: s.mode, status: s.status, page: s.page };
}

/** URL → filtros de la API (sin la página). */
export function itemFilters(s: ItemSearch): ItemFilters {
  return {
    q: s.q,
    category_id: s.cat,
    tags: s.tags,
    tags_mode: s.mode ?? "any",
    status: s.status ?? "active",
    track_units: s.units,
    sort: s.sort ?? "name",
  };
}

export function packFilters(s: PackSearch): PackFilters {
  return { q: s.q, tags: s.tags, tags_mode: s.mode ?? "any", status: s.status ?? "active" };
}

/** ¿Hay algún filtro aplicado (además del orden)? */
export function hasFilters(s: ItemSearch | PackSearch): boolean {
  const x = s as ItemSearch;
  return Boolean(x.q || x.cat || x.tags?.length || x.status || x.units);
}

/** Limpia los undefined (para comparar y armar links). */
export function compact<T extends object>(s: T): T {
  return Object.fromEntries(Object.entries(s).filter(([, v]) => v !== undefined)) as T;
}

export { STATUSES };
