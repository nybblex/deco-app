import type { Me } from "@/api/client";

/** Base de la app (Vite `base` y `basepath` del router). */
export const BASEPATH = "/console";

/** Ruta interna segura para volver después del login (nunca a otro origen). */
export function safeRedirect(value: unknown): string | undefined {
  if (typeof value !== "string" || !value.startsWith("/") || value.startsWith("//") || value.includes("\\")) {
    return undefined;
  }
  const path =
    value.startsWith(`${BASEPATH}/`) || value === BASEPATH ? value.slice(BASEPATH.length) || "/" : value;
  if (path.startsWith("/login")) return undefined;
  return path;
}

/** Ruta de la app (sin /console) a partir de un pathname que puede o no traer la base. */
export function appPath(pathname: string, search = ""): string {
  const path =
    pathname === BASEPATH || pathname.startsWith(`${BASEPATH}/`)
      ? pathname.slice(BASEPATH.length) || "/"
      : pathname;
  return `${path}${search}`;
}

/**
 * A dónde ir después de entrar:
 * 1. `redirect` (ruta interna a la que se quería ir);
 * 2. `tenant` (login?tenant=<slug>) si el usuario tiene acceso a ese negocio;
 * 3. `/` (inicio: va directo al negocio si tiene uno solo, o muestra el selector).
 */
export function destinationAfterLogin(me: Me, opts: { redirect?: string; tenant?: string }): string {
  const redirect = safeRedirect(opts.redirect);
  if (redirect) return redirect;
  const slug = opts.tenant?.trim().toLowerCase();
  if (slug && me.tenants.some((t) => t.slug === slug)) return `/${slug}`;
  return "/";
}
