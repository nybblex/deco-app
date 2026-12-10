import { useQueries } from "@tanstack/react-query";

import { TAG_KINDS, tagsQuery, type Tag } from "./api";

/** Etiquetas por id (las 100 más usadas de cada tipo; alcanza para mostrar los filtros). */
export function useTagLookup(slug: string): Map<string, Tag> {
  const results = useQueries({ queries: TAG_KINDS.map((k) => tagsQuery(slug, k, "", 100)) });
  const map = new Map<string, Tag>();
  for (const r of results) for (const tag of r.data ?? []) map.set(tag.id, tag);
  return map;
}
