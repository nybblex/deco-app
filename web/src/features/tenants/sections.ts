import { canManage } from "@/lib/permissions";

/**
 * Secciones del negocio (/console/{slug}/{sección}). `visible(role)`: quién la ve en el menú
 * (el backend igual valida cada endpoint).
 */
export const SECTIONS = [
  { id: "home", path: "", enabled: true, visible: () => true },
  { id: "bookings", path: "bookings", enabled: true, visible: () => true },
  { id: "catalog", path: "catalog", enabled: true, visible: () => true },
  { id: "team", path: "team", enabled: true, visible: (role?: string) => canManage(role) },
  { id: "settings", path: "settings", enabled: true, visible: (role?: string) => canManage(role) },
] as const;

export type SectionId = (typeof SECTIONS)[number]["id"];

/** Pantallas de reservas fuera de /bookings (mismo grupo del menú). */
const EXTRA_PATHS = ["calendar", "customers"];

export function isSectionPath(value: string | undefined): boolean {
  return SECTIONS.some((s) => s.path !== "" && s.path === value) || EXTRA_PATHS.includes(value ?? "");
}

/** Ruta al cambiar de negocio: el mismo segmento de sección, si existe. */
export function tenantPath(slug: string, section?: string): string {
  return isSectionPath(section) ? `/${slug}/${section}` : `/${slug}`;
}
