import { useQuery } from "@tanstack/react-query";
import { useParams } from "@tanstack/react-router";

import { tenantQuery } from "@/api/queries";
import { useTenantFormat } from "@/features/session/useFormat";
import { canManage } from "@/lib/permissions";

/** Lo que usan todas las pantallas del catálogo: negocio, moneda, formato y si puede editar. */
export function useCatalog() {
  const { slug } = useParams({ strict: false }) as { slug: string };
  const tenant = useQuery(tenantQuery(slug));
  const fmt = useTenantFormat(tenant.data);
  return {
    slug,
    tenant: tenant.data,
    currency: tenant.data?.currency ?? "USD",
    locale: fmt.locale,
    fmt,
    /** MANAGE: crear, editar, archivar. Seller y logistics ven todo en modo lectura. */
    canEdit: canManage(tenant.data?.role),
  };
}

/** Preferencia guardada en el navegador (si localStorage no está, queda en memoria). */
export function readPref<T extends string>(key: string, allowed: readonly T[], fallback: T): T {
  try {
    const v = window.localStorage.getItem(key);
    return v && (allowed as readonly string[]).includes(v) ? (v as T) : fallback;
  } catch {
    return fallback;
  }
}

export function writePref(key: string, value: string) {
  try {
    window.localStorage.setItem(key, value);
  } catch {
    // modo privado o sin espacio: la preferencia dura lo que la pestaña
  }
}
