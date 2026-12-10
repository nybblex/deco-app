/** Secciones del negocio (/console/{slug}/{sección}). En esta entrega solo Inicio está habilitada. */
export const SECTIONS = [
  { id: "home", path: "", enabled: true },
  { id: "catalog", path: "catalog", enabled: false },
  { id: "quotes", path: "quotes", enabled: false },
  { id: "bookings", path: "bookings", enabled: false },
  { id: "team", path: "team", enabled: false },
  { id: "settings", path: "settings", enabled: false },
] as const;

export type SectionId = (typeof SECTIONS)[number]["id"];

export function isSectionPath(value: string | undefined): boolean {
  return SECTIONS.some((s) => s.path !== "" && s.path === value);
}

/** Ruta al cambiar de negocio: el mismo segmento de sección, si existe. */
export function tenantPath(slug: string, section?: string): string {
  return isSectionPath(section) ? `/${slug}/${section}` : `/${slug}`;
}
