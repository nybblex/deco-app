/**
 * Catálogo: tipos, queries y mutaciones sobre el cliente tipado (`/api/tenants/{slug}/catalog`).
 *
 * Query keys (todas bajo ["tenant", slug, "catalog", ...]), de lo general a lo particular:
 *   catalog → items → list(filtros) | detail(id) → images
 *           → packs → list(filtros) | detail(id) → images
 *           → categories
 *           → tags → (kind, q)
 * Invalidaciones (`invalidateCatalog`): al editar un elemento se refrescan su ficha, los listados
 * y los packs (muestran nombre, precio y estado de sus elementos); categorías y etiquetas cuando
 * cambian sus conteos.
 */
import { queryOptions, type QueryClient } from "@tanstack/react-query";

import { api, unwrap, type Schemas } from "@/api/client";

export type Item = Schemas["ItemOut"];
export type ItemDetail = Schemas["ItemDetail"];
export type ItemIn = Schemas["ItemIn"];
export type ItemPatch = Schemas["ItemPatchIn"];
export type Pack = Schemas["PackOut"];
export type PackDetail = Schemas["PackDetail"];
export type PackIn = Schemas["PackIn"];
export type PackPatch = Schemas["PackPatchIn"];
export type CategoryNode = Schemas["CategoryNode"];
export type Tag = Schemas["TagOut"];
export type TagKind = Tag["kind"];
export type TagsIn = Schemas["TagsIn"];
export type TagGroups = Schemas["TagGroups"];
export type Image = Schemas["ImageOut"];
export type Unit = Schemas["UnitOut"];
export type UnitStatus = Unit["status"];
export type RelationKind = Schemas["RelationOut"]["kind"];
export type Warning = Schemas["WarningOut"];
export type Cover = Schemas["CoverOut"];
export type BulkSet = Schemas["BulkSetIn"];
export type ItemSort = NonNullable<ItemFilters["sort"]>;
export type OwnerKind = "items" | "packs";

export const TAG_KINDS = ["color", "style", "theme", "tag"] as const satisfies readonly TagKind[];
/** kind de la base → grupo de la API (`{colors, styles, themes, tags}`). */
export const TAG_GROUP = { color: "colors", style: "styles", theme: "themes", tag: "tags" } as const;
export const RELATION_KINDS = [
  "goes_with",
  "requires",
  "substitutes",
] as const satisfies readonly RelationKind[];
export const UNIT_STATUSES = ["available", "maintenance", "retired"] as const satisfies readonly UnitStatus[];

export interface ItemFilters {
  q?: string;
  category_id?: string;
  tags?: string[];
  tags_mode?: "any" | "all";
  status?: "active" | "archived" | "all";
  track_units?: boolean;
  sort?:
    | "name"
    | "-name"
    | "updated_at"
    | "-updated_at"
    | "rental_price"
    | "-rental_price"
    | "stock_quantity"
    | "-stock_quantity";
}

export interface PackFilters {
  q?: string;
  tags?: string[];
  tags_mode?: "any" | "all";
  status?: "active" | "archived" | "all";
}

// ---------------------------------------------------------------------------- keys

export const catalogKeys = {
  all: (slug: string) => ["tenant", slug, "catalog"] as const,
  items: (slug: string) => [...catalogKeys.all(slug), "items"] as const,
  itemList: (slug: string, f: ItemFilters) => [...catalogKeys.items(slug), "list", f] as const,
  item: (slug: string, id: string) => [...catalogKeys.items(slug), "detail", id] as const,
  packs: (slug: string) => [...catalogKeys.all(slug), "packs"] as const,
  packList: (slug: string, f: PackFilters) => [...catalogKeys.packs(slug), "list", f] as const,
  pack: (slug: string, id: string) => [...catalogKeys.packs(slug), "detail", id] as const,
  images: (slug: string, kind: OwnerKind, id: string) =>
    [...(kind === "items" ? catalogKeys.item(slug, id) : catalogKeys.pack(slug, id)), "images"] as const,
  categories: (slug: string) => [...catalogKeys.all(slug), "categories"] as const,
  tags: (slug: string) => [...catalogKeys.all(slug), "tags"] as const,
  tagSearch: (slug: string, kind: TagKind, q: string, limit: number) =>
    [...catalogKeys.tags(slug), kind, q, limit] as const,
};

type Part = "items" | "packs" | "categories" | "tags";

/** Refresca partes del catálogo (por defecto items y packs, que se muestran unos a otros). */
export function invalidateCatalog(qc: QueryClient, slug: string, parts: Part[] = ["items", "packs"]) {
  return Promise.all(parts.map((p) => qc.invalidateQueries({ queryKey: [...catalogKeys.all(slug), p] })));
}

// ------------------------------------------------------------------------- queries

export const PAGE_SIZE = 40;

const path = (slug: string) => ({ slug });

export async function fetchItems(slug: string, f: ItemFilters, limit: number, offset: number) {
  return unwrap(
    api.GET("/api/tenants/{slug}/catalog/items", {
      params: {
        path: path(slug),
        query: {
          q: f.q || undefined,
          category_id: f.category_id,
          tags: f.tags?.length ? f.tags : undefined,
          tags_mode: f.tags?.length ? f.tags_mode : undefined,
          status: f.status,
          track_units: f.track_units,
          sort: f.sort,
          limit,
          offset,
        },
      },
    }),
  );
}

export const itemQuery = (slug: string, id: string) =>
  queryOptions({
    queryKey: catalogKeys.item(slug, id),
    queryFn: () =>
      unwrap(
        api.GET("/api/tenants/{slug}/catalog/items/{item_id}", { params: { path: { slug, item_id: id } } }),
      ),
  });

export async function fetchPacks(slug: string, f: PackFilters, limit: number, offset: number) {
  return unwrap(
    api.GET("/api/tenants/{slug}/catalog/packs", {
      params: {
        path: path(slug),
        query: {
          q: f.q || undefined,
          tags: f.tags?.length ? f.tags : undefined,
          tags_mode: f.tags?.length ? f.tags_mode : undefined,
          status: f.status,
          limit,
          offset,
        },
      },
    }),
  );
}

export const packQuery = (slug: string, id: string) =>
  queryOptions({
    queryKey: catalogKeys.pack(slug, id),
    queryFn: () =>
      unwrap(
        api.GET("/api/tenants/{slug}/catalog/packs/{pack_id}", { params: { path: { slug, pack_id: id } } }),
      ),
  });

export const categoriesQuery = (slug: string) =>
  queryOptions({
    queryKey: catalogKeys.categories(slug),
    queryFn: () =>
      unwrap(api.GET("/api/tenants/{slug}/catalog/categories", { params: { path: path(slug) } })),
    staleTime: 30_000,
  });

export const tagsQuery = (slug: string, kind: TagKind, q = "", limit = 20) =>
  queryOptions({
    queryKey: catalogKeys.tagSearch(slug, kind, q, limit),
    queryFn: () =>
      unwrap(
        api.GET("/api/tenants/{slug}/catalog/tags", {
          params: { path: path(slug), query: { kind, q: q || undefined, limit } },
        }),
      ),
    staleTime: 15_000,
    placeholderData: (prev) => prev,
  });

export const imagesQuery = (slug: string, kind: OwnerKind, id: string) =>
  queryOptions({
    queryKey: catalogKeys.images(slug, kind, id),
    queryFn: () =>
      kind === "items"
        ? unwrap(
            api.GET("/api/tenants/{slug}/catalog/items/{owner_id}/images", {
              params: { path: { slug, owner_id: id } },
            }),
          )
        : unwrap(
            api.GET("/api/tenants/{slug}/catalog/packs/{owner_id}/images", {
              params: { path: { slug, owner_id: id } },
            }),
          ),
  });

// ----------------------------------------------------------------------- items

export const createItem = (slug: string, body: ItemIn) =>
  unwrap(api.POST("/api/tenants/{slug}/catalog/items", { params: { path: path(slug) }, body }));
export const updateItem = (slug: string, id: string, body: ItemPatch) =>
  unwrap(
    api.PATCH("/api/tenants/{slug}/catalog/items/{item_id}", {
      params: { path: { slug, item_id: id } },
      body,
    }),
  );
export const setItemArchived = (slug: string, id: string, archived: boolean) =>
  archived
    ? unwrap(
        api.POST("/api/tenants/{slug}/catalog/items/{item_id}/archive", {
          params: { path: { slug, item_id: id } },
        }),
      )
    : unwrap(
        api.POST("/api/tenants/{slug}/catalog/items/{item_id}/unarchive", {
          params: { path: { slug, item_id: id } },
        }),
      );
export const bulkUpdateItems = (slug: string, item_ids: string[], set: BulkSet) =>
  unwrap(
    api.PATCH("/api/tenants/{slug}/catalog/items/bulk", {
      params: { path: path(slug) },
      body: { item_ids, set },
    }),
  );

export const createUnit = (
  slug: string,
  itemId: string,
  body: { code: string; status: UnitStatus; notes?: string | null },
) =>
  unwrap(
    api.POST("/api/tenants/{slug}/catalog/items/{item_id}/units", {
      params: { path: { slug, item_id: itemId } },
      body,
    }),
  );
export const updateUnit = (
  slug: string,
  itemId: string,
  unitId: string,
  body: { code?: string; status?: UnitStatus; notes?: string | null },
) =>
  unwrap(
    api.PATCH("/api/tenants/{slug}/catalog/items/{item_id}/units/{unit_id}", {
      params: { path: { slug, item_id: itemId, unit_id: unitId } },
      body,
    }),
  );
export const deleteUnit = (slug: string, itemId: string, unitId: string) =>
  unwrap(
    api.DELETE("/api/tenants/{slug}/catalog/items/{item_id}/units/{unit_id}", {
      params: { path: { slug, item_id: itemId, unit_id: unitId } },
    }),
  );

export const addRelation = (slug: string, itemId: string, related_item_id: string, kind: RelationKind) =>
  unwrap(
    api.POST("/api/tenants/{slug}/catalog/items/{item_id}/relations", {
      params: { path: { slug, item_id: itemId } },
      body: { related_item_id, kind },
    }),
  );
export const removeRelation = (slug: string, itemId: string, relatedId: string, kind: RelationKind) =>
  unwrap(
    api.DELETE("/api/tenants/{slug}/catalog/items/{item_id}/relations/{related_item_id}/{kind}", {
      params: { path: { slug, item_id: itemId, related_item_id: relatedId, kind } },
    }),
  );

// ----------------------------------------------------------------------- packs

export const createPack = (slug: string, body: PackIn) =>
  unwrap(api.POST("/api/tenants/{slug}/catalog/packs", { params: { path: path(slug) }, body }));
export const updatePack = (slug: string, id: string, body: PackPatch) =>
  unwrap(
    api.PATCH("/api/tenants/{slug}/catalog/packs/{pack_id}", {
      params: { path: { slug, pack_id: id } },
      body,
    }),
  );
export const setPackArchived = (slug: string, id: string, archived: boolean) =>
  archived
    ? unwrap(
        api.POST("/api/tenants/{slug}/catalog/packs/{pack_id}/archive", {
          params: { path: { slug, pack_id: id } },
        }),
      )
    : unwrap(
        api.POST("/api/tenants/{slug}/catalog/packs/{pack_id}/unarchive", {
          params: { path: { slug, pack_id: id } },
        }),
      );

// ------------------------------------------------------------------ categorías

export const createCategory = (slug: string, name: string, parent_id: string | null = null) =>
  unwrap(
    api.POST("/api/tenants/{slug}/catalog/categories", {
      params: { path: path(slug) },
      body: { name, parent_id },
    }),
  );
export const updateCategory = (
  slug: string,
  id: string,
  body: { name?: string; parent_id?: string | null; position?: number; archived?: boolean },
) =>
  unwrap(
    api.PATCH("/api/tenants/{slug}/catalog/categories/{category_id}", {
      params: { path: { slug, category_id: id } },
      body,
    }),
  );
export const deleteCategory = (slug: string, id: string) =>
  unwrap(
    api.DELETE("/api/tenants/{slug}/catalog/categories/{category_id}", {
      params: { path: { slug, category_id: id } },
    }),
  );

// ------------------------------------------------------------------- etiquetas

export const renameTag = (slug: string, id: string, name: string) =>
  unwrap(
    api.PATCH("/api/tenants/{slug}/catalog/tags/{tag_id}", {
      params: { path: { slug, tag_id: id } },
      body: { name },
    }),
  );
export const mergeTag = (slug: string, id: string, into_tag_id: string) =>
  unwrap(
    api.POST("/api/tenants/{slug}/catalog/tags/{tag_id}/merge", {
      params: { path: { slug, tag_id: id } },
      body: { into_tag_id },
    }),
  );
export const deleteTag = (slug: string, id: string, force: boolean) =>
  unwrap(
    api.DELETE("/api/tenants/{slug}/catalog/tags/{tag_id}", {
      params: { path: { slug, tag_id: id }, query: { force } },
    }),
  );

// ------------------------------------------------------------------------ fotos

export const requestImageUpload = (
  slug: string,
  kind: OwnerKind,
  ownerId: string,
  body: { filename: string; content_type: string; size_bytes: number },
) =>
  kind === "items"
    ? unwrap(
        api.POST("/api/tenants/{slug}/catalog/items/{owner_id}/images", {
          params: { path: { slug, owner_id: ownerId } },
          body,
        }),
      )
    : unwrap(
        api.POST("/api/tenants/{slug}/catalog/packs/{owner_id}/images", {
          params: { path: { slug, owner_id: ownerId } },
          body,
        }),
      );

export const completeImageUpload = (slug: string, kind: OwnerKind, ownerId: string, imageId: string) => {
  const params = { path: { slug, owner_id: ownerId, image_id: imageId } };
  return kind === "items"
    ? unwrap(api.POST("/api/tenants/{slug}/catalog/items/{owner_id}/images/{image_id}/complete", { params }))
    : unwrap(api.POST("/api/tenants/{slug}/catalog/packs/{owner_id}/images/{image_id}/complete", { params }));
};

export const updateImage = (
  slug: string,
  kind: OwnerKind,
  ownerId: string,
  imageId: string,
  body: { alt_text?: string | null; position?: number },
) => {
  const params = { path: { slug, owner_id: ownerId, image_id: imageId } };
  return kind === "items"
    ? unwrap(api.PATCH("/api/tenants/{slug}/catalog/items/{owner_id}/images/{image_id}", { params, body }))
    : unwrap(api.PATCH("/api/tenants/{slug}/catalog/packs/{owner_id}/images/{image_id}", { params, body }));
};

export const reorderImages = (slug: string, kind: OwnerKind, ownerId: string, image_ids: string[]) => {
  const params = { path: { slug, owner_id: ownerId } };
  return kind === "items"
    ? unwrap(
        api.PUT("/api/tenants/{slug}/catalog/items/{owner_id}/images/order", { params, body: { image_ids } }),
      )
    : unwrap(
        api.PUT("/api/tenants/{slug}/catalog/packs/{owner_id}/images/order", { params, body: { image_ids } }),
      );
};

export const deleteImage = (slug: string, kind: OwnerKind, ownerId: string, imageId: string) => {
  const params = { path: { slug, owner_id: ownerId, image_id: imageId } };
  return kind === "items"
    ? unwrap(api.DELETE("/api/tenants/{slug}/catalog/items/{owner_id}/images/{image_id}", { params }))
    : unwrap(api.DELETE("/api/tenants/{slug}/catalog/packs/{owner_id}/images/{image_id}", { params }));
};

// --------------------------------------------------------------------- helpers

/** Árbol de categorías aplanado en orden, con la profundidad (para selectores con sangría). */
export interface FlatCategory {
  id: string;
  name: string;
  depth: number;
  path: string; // "Esferas › Metálicas"
  archived: boolean;
  node: CategoryNode;
  parentId: string | null;
}

export function flattenCategories(nodes: CategoryNode[], depth = 0, prefix = ""): FlatCategory[] {
  return nodes.flatMap((n) => {
    const p = prefix ? `${prefix} › ${n.name}` : n.name;
    return [
      { id: n.id, name: n.name, depth, path: p, archived: n.archived, node: n, parentId: n.parent_id },
      ...flattenCategories(n.children, depth + 1, p),
    ];
  });
}

/** Ids de la categoría y todas sus descendientes. */
export function descendantIds(node: CategoryNode): Set<string> {
  const out = new Set<string>([node.id]);
  for (const c of node.children) for (const id of descendantIds(c)) out.add(id);
  return out;
}

/** Nombres de etiquetas por grupo (lo que reciben POST/PATCH). */
export function tagNames(groups: TagGroups): Required<{ [K in keyof TagsIn]: string[] }> {
  return {
    colors: groups.colors.map((t) => t.name),
    styles: groups.styles.map((t) => t.name),
    themes: groups.themes.map((t) => t.name),
    tags: groups.tags.map((t) => t.name),
  };
}
