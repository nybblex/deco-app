/** Slugs de negocio: mismas reglas que el backend (service.validate_slug). */
export const SLUG_RE = /^[a-z0-9][a-z0-9-]{1,38}[a-z0-9]$/;
export const RESERVED_SLUGS = new Set([
  "test",
  "www",
  "api",
  "admin",
  "app",
  "console",
  "panel",
  "login",
  "auth",
  "status",
  "hatchet",
  "mail",
  "static",
  "assets",
  "docs",
]);

/** "Decoraciones Peña & Hijos" → "decoraciones-pena-hijos" (máx. 40). */
export function suggestSlug(name: string): string {
  return name
    .normalize("NFD")
    .replace(/[̀-ͯ]/g, "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 40)
    .replace(/-+$/g, "");
}

/** Clave i18n del error del slug, o null. */
export function slugError(slug: string): string | null {
  if (!SLUG_RE.test(slug)) return "slug.invalid";
  if (RESERVED_SLUGS.has(slug)) return "slug.reserved";
  return null;
}
