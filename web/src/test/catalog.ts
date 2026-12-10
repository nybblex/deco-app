/**
 * Catálogo falso para los tests (msw): items, etiquetas, categorías y fotos en memoria, con la
 * misma forma de respuestas que la API. Se instala con `installCatalogApi()` dentro del test.
 */
import { http, HttpResponse } from "msw";

import type { Image, Item, ItemDetail, Tag } from "@/features/catalog/api";

import { db, server } from "./server";

const iso = "2026-12-01T10:00:00Z";

export const cat = {
  items: [] as Item[],
  tags: [] as Tag[],
  images: new Map<string, Image[]>(),
};

export function resetCatalog() {
  cat.items = [];
  cat.tags = [];
  cat.images.clear();
  server.events.removeAllListeners("request:start");
}

/** Los handlers del catálogo (y los que agregue cada test) responden antes que el registro de
 * server.ts: las llamadas al catálogo se anotan acá, al empezar cada request. */
function recordCatalogCalls() {
  server.events.on("request:start", async ({ request }) => {
    const path = new URL(request.url).pathname;
    if (!path.includes("/catalog/")) return;
    let body: unknown;
    if (request.method !== "GET" && request.headers.get("content-type")?.includes("json")) {
      body = await request.clone().json();
    }
    db.calls.push({ method: request.method, path, body });
  });
}

let seq = 0;
export const uid = (prefix: string) => `${prefix}-0000-4000-8000-${String(++seq).padStart(12, "0")}`;

export function makeItem(name: string, extra: Partial<Item> = {}): Item {
  const item: Item = {
    id: uid("aaaaaaaa"),
    code: null,
    name,
    description: null,
    category: null,
    size_label: null,
    material: null,
    weight_kg: null,
    length_cm: null,
    width_cm: null,
    height_cm: null,
    stock_quantity: 3,
    track_units: false,
    rental_price: "10.00",
    replacement_cost: null,
    currency: "USD",
    setup_minutes: null,
    notes: null,
    status: "active",
    tags: { colors: [], styles: [], themes: [], tags: [] },
    cover: null,
    created_at: iso,
    updated_at: iso,
    ...extra,
  };
  cat.items.push(item);
  return item;
}

export function makeTag(kind: Tag["kind"], name: string, usage = 1): Tag {
  const tag: Tag = { id: uid("bbbbbbbb"), kind, name, item_count: usage, pack_count: 0, usage_count: usage };
  cat.tags.push(tag);
  return tag;
}

export function makeImage(status: Image["status"], extra: Partial<Image> = {}): Image {
  const variant = (w: number) => ({ url: `https://media.test/${w}.webp`, width: w, height: w, bytes: 100 });
  return {
    id: uid("cccccccc"),
    status,
    error_code: null,
    position: 0,
    is_cover: false,
    alt_text: null,
    original_filename: "foto.jpg",
    content_type: "image/jpeg",
    size_bytes: 1000,
    width: status === "ready" ? 2000 : null,
    height: status === "ready" ? 2000 : null,
    variants:
      status === "ready" ? { thumb: variant(320), medium: variant(1024), large: variant(2048) } : null,
    urls_expire_at: null,
    created_at: iso,
    // Recién cambiada: la pantalla consulta su estado mientras no pase el máximo de polling.
    updated_at: new Date().toISOString(),
    ...extra,
  };
}

const detail = (item: Item): ItemDetail => ({
  ...item,
  units: [],
  relations: { outgoing: [], incoming: [] },
  packs: [],
  images: (cat.images.get(item.id) ?? []).filter((i) => i.status === "ready"),
  warnings: [],
});

const noAccess = () =>
  HttpResponse.json(
    { error: { code: "auth.forbidden", message: "No tienes permiso.", params: {} } },
    { status: 403 },
  );

const canManage = () => {
  const role = db.session?.tenants[0]?.access;
  return !!role && ["owner", "manager", "broker", "admin", "superadmin"].includes(role);
};

export function installCatalogApi() {
  recordCatalogCalls();
  server.use(
    http.get("*/api/tenants/:slug/catalog/items", ({ request }) => {
      const u = new URL(request.url);
      const q = (u.searchParams.get("q") ?? "").toLowerCase();
      const tags = u.searchParams.getAll("tags");
      const status = u.searchParams.get("status") ?? "active";
      const limit = Number(u.searchParams.get("limit") ?? 50);
      const offset = Number(u.searchParams.get("offset") ?? 0);
      const all = cat.items.filter(
        (i) =>
          (!q || i.name.toLowerCase().includes(q)) &&
          (status === "all" || i.status === status) &&
          (!tags.length ||
            tags.some((t) => Object.values(i.tags).some((g) => g.some((x: { id: string }) => x.id === t)))),
      );
      return HttpResponse.json({
        items: all.slice(offset, offset + limit),
        total: all.length,
        limit,
        offset,
      });
    }),
    http.patch("*/api/tenants/:slug/catalog/items/bulk", async ({ request }) => {
      if (!canManage()) return noAccess();
      const body = (await request.json()) as { item_ids: string[] };
      return HttpResponse.json({ updated: body.item_ids.length, warnings: [] });
    }),
    http.get("*/api/tenants/:slug/catalog/items/:id", ({ params }) => {
      const item = cat.items.find((i) => i.id === params.id);
      return item
        ? HttpResponse.json(detail(item))
        : HttpResponse.json(
            { error: { code: "catalog.item_not_found", message: "No encontramos el elemento.", params: {} } },
            { status: 404 },
          );
    }),
    http.post("*/api/tenants/:slug/catalog/items", async ({ request }) => {
      if (!canManage()) return noAccess();
      const body = (await request.json()) as {
        name: string;
        rental_price: string;
        tags?: Record<string, string[]>;
      };
      const toRefs = (names: string[] = []) => names.map((n) => ({ id: uid("dddddddd"), name: n }));
      const item = makeItem(body.name, {
        rental_price: body.rental_price,
        tags: {
          colors: toRefs(body.tags?.colors),
          styles: toRefs(body.tags?.styles),
          themes: toRefs(body.tags?.themes),
          tags: toRefs(body.tags?.tags),
        },
      });
      return HttpResponse.json(detail(item), { status: 201 });
    }),
    http.get("*/api/tenants/:slug/catalog/categories", () => HttpResponse.json([])),
    http.get("*/api/tenants/:slug/catalog/tags", ({ request }) => {
      const u = new URL(request.url);
      const kind = u.searchParams.get("kind");
      const q = (u.searchParams.get("q") ?? "").toLowerCase().normalize("NFKD").replace(/\p{M}/gu, "");
      const out = cat.tags
        .filter(
          (t) =>
            (!kind || t.kind === kind) &&
            t.name.toLowerCase().normalize("NFKD").replace(/\p{M}/gu, "").includes(q),
        )
        .sort((a, b) => b.usage_count - a.usage_count);
      return HttpResponse.json(out);
    }),
    http.get("*/api/tenants/:slug/catalog/:kind/:id/images", ({ params }) =>
      HttpResponse.json(cat.images.get(String(params.id)) ?? []),
    ),
    http.get("*/api/tenants/:slug/catalog/packs", () =>
      HttpResponse.json({ items: [], total: 0, limit: 40, offset: 0 }),
    ),
  );
}
